"""Resolve free-text drug names to curated drug records."""

import re
from dataclasses import dataclass
from functools import cache
from math import isclose
from typing import Any, Literal

from core.records import Record
from core.schemas import Strict
from tools.store import store

NUMBER = r"\d+(?:\.\d+)?|\.\d+"
UNIT = r"mg|mcg|µg|ug|grams?|gm|g"
# "500 mg", "875-125 mg", "400 mg-57 mg/5 mL", "90 mcg/actuation", and a bare "5-325".
PER = r"ml|actuation|act|puff|inhalation"
STRENGTH = re.compile(
    rf"(?<![\w.])(?P<amounts>(?:{NUMBER})\s*(?:{UNIT})?"
    rf"(?:\s*[-/]\s*(?!(?:{NUMBER})\s*(?:{PER})\b)(?:{NUMBER})\s*(?:{UNIT})?)*)"
    rf"(?:\s*(?:/|per)\s*(?P<volume>{NUMBER})?\s*(?P<per>{PER})\b)?"
    r"(?![\w.])"
)
# Strengths that are not a weight of drug: insulin, vitamin D, potassium, gels.
OTHER_STRENGTH = re.compile(
    rf"(?<![\w.])(?:u[- ]?(?P<u>100|200|300|500)\b|(?P<value>{NUMBER})\s*"
    rf"(?P<unit>units?|iu|unt|meq|%)(?![a-z])(?:\s*(?:/|per)\s*(?P<volume>{NUMBER})?\s*ml\b)?)"
)
MG_PER_UNIT = {"mg": 1.0, "mcg": 0.001, "µg": 0.001, "ug": 0.001}  # anything else is grams

RELEASE_WORDS = {
    **dict.fromkeys(("er", "xr", "xl", "sr", "cr", "la", "cd", "extended release"), "extended"),
    **dict.fromkeys(("dr", "ec", "enteric coated", "delayed release"), "delayed"),
    **dict.fromkeys(("ir", "immediate release"), "immediate"),
}
FORM_WORDS = {
    **dict.fromkeys(("tablet", "tablets", "tab", "tabs"), "tablet"),
    **dict.fromkeys(("capsule", "capsules", "cap", "caps", "softgel", "softgels"), "capsule"),
    **dict.fromkeys(("chewable", "chewables", "chew"), "chewable"),
    **dict.fromkeys(("odt", "disintegrating", "orally disintegrating"), "disintegrating"),
    **dict.fromkeys(("sublingual", "sl"), "sublingual"),
    **dict.fromkeys(("suspension", "susp"), "suspension"),
    **dict.fromkeys(("solution", "soln", "syrup"), "solution"),
    **dict.fromkeys(("inhaler", "hfa", "mdi"), "inhaler"),
    **dict.fromkeys(("liquid",), "liquid"),
    **dict.fromkeys(("nasal spray", "nasal"), "nasal"),
    **dict.fromkeys(("diskus", "inhub", "dry powder inhaler"), "dry powder"),
    **dict.fromkeys(("respimat",), "inhalation spray"),
    **dict.fromkeys(("handihaler",), "inhalation powder"),
    **dict.fromkeys(
        ("pen", "pens", "kwikpen", "solostar", "injector", "auto injector"), "injector"
    ),
    **dict.fromkeys(("vial", "vials"), "injectable"),
    **dict.fromkeys(("patch", "patches", "transdermal", "tts"), "transdermal"),
    **dict.fromkeys(("gel",), "gel"),
}
# Salt names that do not change which curated drug is meant. Accepted only straight after a
# generic name, so "lithium citrate" and "acetaminophen codeine" stay unresolved.
SALT_WORDS = frozenset(
    "hcl hydrochloride sodium potassium calcium besylate oxalate sulfate bisulfate phosphate "
    "trihydrate dihydrate monohydrate chloride magnesium maleate mesylate medoxomil axetil "
    "fumarate xinafoate hydrobromide propionate".split()
)
# Read only straight after the drug name, because the salt decides which metoprolol it is.
SALT_ABBREVIATIONS = {
    r"(?<=\bmetoprolol )succ?\b\.?": "succinate",
    r"(?<=\bmetoprolol )tart?\b\.?": "tartrate",
}
FILLER_WORDS = frozenset(
    ("oral", "by", "mouth", "po", "usp", "for", "powder", "extra", "regular", "strength")
    + ("low", "dose", "children's", "childrens", "infants'", "infants", "film", "coated")
)
# Directions written after the name, as in "20 mg twice daily" or "take 1 tablet every morning".
DIRECTIONS = re.compile(
    r"[\s,;:(\u2013-]+(?=(?:take|takes|taking|inhale|inject|apply|chew|use|sig|once|twice|"
    r"three times|four times|daily|nightly|weekly|every|each|at bedtime|before|with|in the|"
    r"as needed|as directed|prn|(?:qd|qhs|bid|tid|qid|q\d+h)|\d+ (?:tab|cap|puff|spray)\w*)(?!\w))"
)
# Every other word must be one of these. "warfarin with aspirin daily" is not a direction.
DIRECTION_WORDS = frozenset(
    "take takes taking inhale inject apply chew use sig once twice one two three four times time "
    "daily nightly weekly every each at bedtime before after with in the as needed directed prn qd "
    "qhs bid tid qid a an day days week month hour hours hr hrs h night morning evening noon x for "
    "food meals meal breakfast dinner lunch bed by mouth orally po to under skin tablet tablets "
    "tab tabs capsule capsules cap caps puff puffs spray sprays nostril unit units mg mcg ml "
    "and or of pain cough sleep nausea subcutaneously sunday monday tuesday wednesday thursday "
    "friday saturday".split()
)


class DrugLookup(Strict):
    """Result of `lookup_drug`.

    `status` says whether the drug itself is known. `product_status` says how well the strength
    and form were pinned down, and only "matched" gives a product `rxcui`:

    - matched: exactly one product
    - ambiguous: several products fit. `amount_mg_per_unit` is still set if they all agree
      (such as a 500 mg tablet and a 500 mg capsule).
    - not_listed: the stated strength or form is not in the table. It may be a writing error.
    - not_stated: the text gave no strength
    """

    text: str
    directions_text: str | None = None  # directions written after the name, not interpreted here
    status: Literal["resolved", "unresolved"]
    message: str
    record_ids: list[str] = []
    drug: str | None = None
    ingredients: list[str] = []
    ingredient_rxcuis: dict[str, str] = {}
    therapeutic_classes: list[str] = []
    schedule: Literal["II", "III", "IV", "V"] | None = None
    # Pass these to check_dose. Other ingredients are not dosed separately by the label.
    dose_basis_ingredients: list[str] = []

    product_status: Literal["matched", "ambiguous", "not_listed", "not_stated"] | None = None
    strength_text: str | None = None
    stated_mg: list[float] = []  # as written, per unit or per mL, even if no product matches
    rxcui: str | None = None
    product_name: str | None = None
    form: str | None = None
    release: Literal["immediate", "extended", "delayed"] | None = None
    unit: str | None = None  # tablet, capsule, mL, actuation, injection, patch, gram, ...
    amount_mg_per_unit: dict[str, float] = {}
    # "100 units/mL", "20 mEq", "1%". Never converted to mg.
    other_strength: str | None = None
    candidates: list[str] = []
    notes: list[str] = []


@dataclass(frozen=True)
class _Alias:
    ingredients: frozenset[str]
    brand: str | None = None
    generic: bool = False
    unsourced: bool = False


def _join_numbers(text: str) -> str:
    """Join a number that is part of a name, so that it is not read as a strength."""
    text = re.sub(r"\bb[- ]12\b", "b12", text.lower())
    text = re.sub(r"\bomega[- ]3\b", "omega3", text)
    return re.sub(r"\bco ?q[- ]?10\b", "coq10", text)


def _words(text: str) -> list[str]:
    text = text.lower().replace("’", "'")
    text = re.sub(r"[®™.]", "", text)
    text = re.sub(r"[-/+&,;()\[\]]", " ", text)
    return [w for w in text.split() if w not in ("and", "with")]


@cache
def _aliases() -> dict[tuple[str, ...], tuple[_Alias, ...]]:
    found: dict[tuple[str, ...], set[_Alias]] = {}

    def add(name: str, alias: _Alias) -> None:
        found.setdefault(tuple(_words(_join_numbers(name))), set()).add(alias)

    for row in store().table("drugs"):
        whole = frozenset(row.ingredients)
        for ingredient in row.ingredients:
            add(ingredient, _Alias(frozenset({ingredient}), generic=True))
        for synonym in row.data["synonyms"]:
            add(synonym, _Alias(whole, generic=True))
        for brand in row.data["brand_names"]:
            add(brand, _Alias(whole, brand=brand))
        for name in row.data.get("unsourced_aliases", []):
            add(name, _Alias(whole, unsourced=True))
    return {name: tuple(found[name]) for name in found}


def _parse_strength(match: re.Match[str]) -> tuple[list[float], str | None]:
    """Amounts in mg per tablet, capsule, mL or actuation, and what they are per."""
    parts = re.findall(rf"({NUMBER})\s*({UNIT})?", match["amounts"])
    last_unit = next((unit for _, unit in reversed(parts) if unit), "mg")
    divisor = float(match["volume"] or 1)
    amounts = [
        float(number) * MG_PER_UNIT.get(unit or last_unit, 1000.0) / divisor
        for number, unit in parts
    ]
    per = match["per"]
    return amounts, "mL" if per == "ml" else "actuation" if per else None


def _strength_per_ingredient(source: str, strengths: list[re.Match[str]]) -> dict[str, float]:
    """Read "amoxicillin 875 mg / clavulanate 125 mg". Empty unless every strength directly
    follows its own ingredient and all are per the same unit."""
    found: dict[str, float] = {}
    units = set()
    salts = SALT_WORDS | _salts(set())
    start = 0
    for match in strengths:
        words = [w for w in _words(source[start : match.start()]) if w not in salts]
        hits = [
            hit
            for size in range(1, len(words) + 1)
            for hit in _aliases().get(tuple(words[-size:]), ())
            if len(hit.ingredients) == 1
        ]
        amounts, per = _parse_strength(match)
        if len(hits) != 1 or len(amounts) != 1:
            return {}
        found[next(iter(hits[0].ingredients))] = amounts[0]
        units.add(per)
        start = match.end()
    return found if len(found) == len(strengths) and len(units) == 1 else {}


def _strength_fits(stated: list[float], product: dict[str, Any], total: bool) -> bool:
    amounts = list(product["amount_mg_per_unit"].values())
    if total and len(stated) == 1:
        amounts = [sum(amounts)]
    for value in stated:
        hit = next((a for a in amounts if isclose(a, value, rel_tol=0.01)), None)
        if hit is None:
            return False
        amounts.remove(hit)
    return True


def _other_strength(match: re.Match[str]) -> tuple[float, str]:
    """A strength such as (100, "units/mL") or (20, "mEq")."""
    if match["u"]:
        return float(match["u"]), "units/mL"
    unit = {"meq": "mEq", "%": "%"}.get(match["unit"], "units")
    per_ml = "ml" in match.group() and unit != "%"
    return float(match["value"]) / float(match["volume"] or 1), unit + ("/mL" if per_ml else "")


def _has_other(product: dict[str, Any], stated: tuple[float, str]) -> bool:
    return any(
        s["unit"] == stated[1] and isclose(s["value"], stated[0], rel_tol=0.01)
        for s in product.get("other_strength", [])
    )


def _form_fits(word: str, product: dict[str, Any]) -> bool:
    if word == "liquid":
        return product["unit"] == "mL"
    return word in product["form"].lower() or word == product["unit"]


def lookup_drug(text: str, split_directions: bool = False) -> DrugLookup:
    """Resolve text such as "Augmentin 875-125 mg tab" to a curated drug.

    Names must match a generic name, brand or listed abbreviation exactly. Any word that is not
    understood makes the whole result unresolved, so "Tylenol PM" is never read as Tylenol and a
    misspelling is never swapped for a sound-alike drug.

    Directions after the name ("warfarin 5 mg daily") also leave it unresolved, unless
    `split_directions` is set. They are then returned in `directions_text`, not interpreted.
    """
    found = _lookup(text)
    if found.status == "resolved":
        return found
    for cut in DIRECTIONS.finditer(text.lower()):
        rest = re.sub(r"\bq\d+h\b|[\d.]+", " ", text[cut.end() :].lower())
        if set(re.findall(r"[^\W\d_]+", rest)) <= DIRECTION_WORDS:
            named = _lookup(text[: cut.start()])
            if named.status == "resolved" and split_directions:
                directions = text[cut.end() :].strip(" )")
                return named.model_copy(update={"text": text, "directions_text": directions})
            if named.status == "resolved":
                message = f"{found.message} Directions follow the name: look up only the name."
                return found.model_copy(update={"message": message})
            break
    return found


def _lookup(text: str) -> DrugLookup:

    def unresolved(message: str) -> DrugLookup:
        return DrugLookup(text=text, status="unresolved", message=message)

    source = re.sub(r"(?<=\d),(?=\d{3}\b)", "", text.lower())
    source = _join_numbers(source)
    source, mixed_units = re.subn(r"\bmg[-/]mcg\b", "mg", source)  # "0.25-35 mg-mcg"
    others = list(OTHER_STRENGTH.finditer(source))
    if len(others) > 1:
        return unresolved("More than one strength is written.")
    other = _other_strength(others[0]) if others else None
    source = OTHER_STRENGTH.sub(" ", source)
    for pattern, salt in SALT_ABBREVIATIONS.items():
        source = re.sub(pattern, salt, source)
    source = re.sub(rf"(?:{NUMBER})\s*(?:{UNIT})?\s*\(\s*({NUMBER})\s*base\s*\)", r"\1", source)
    source = re.sub(r"\b\d+[ -]?(?:hr|hour)\b", " ", source)
    strengths = list(STRENGTH.finditer(source))
    by_ingredient: dict[str, float] = {}
    if len(strengths) > 1:
        by_ingredient = _strength_per_ingredient(source, strengths)
        if not by_ingredient:
            return unresolved("More than one strength is written.")
    strength_text = " / ".join(m.group().strip() for m in strengths) or None
    words = _words(STRENGTH.sub(" ", source))

    # Read the words left to right, longest known phrase first.
    ingredients: set[str] = set()
    brands: set[str] = set()
    salts: set[str] = set()
    forms: set[str] = set()
    releases: set[str] = set()
    strength_words: list[str] = []
    unknown: list[str] = []
    aliases = _aliases()
    longest = max(len(name) for name in aliases)
    after_generic = False
    unsourced: str | None = None
    i = 0
    while i < len(words):
        size = next((n for n in range(longest, 0, -1) if tuple(words[i : i + n]) in aliases), 0)
        if size:
            hits = aliases[tuple(words[i : i + size])]
            if len({hit.ingredients for hit in hits}) > 1:
                return unresolved(f'"{" ".join(words[i : i + size])}" can mean several drugs.')
            ingredients |= hits[0].ingredients
            brands |= {hit.brand for hit in hits if hit.brand}
            if all(hit.unsourced for hit in hits):
                unsourced = " ".join(words[i : i + size])
            after_generic = any(hit.generic for hit in hits)
            i += size
            continue
        word, pair = words[i], " ".join(words[i : i + 2])
        if pair in RELEASE_WORDS or pair in FORM_WORDS or pair == "double strength":
            word = pair
        if word in RELEASE_WORDS:
            releases.add(RELEASE_WORDS[word])
        elif word in FORM_WORDS:
            forms.add(FORM_WORDS[word])
        elif word in ("ds", "double strength"):
            strength_words.append(word)
        elif after_generic and (word in SALT_WORDS or word in _salts(ingredients)):
            salts.add("hydrochloride" if word == "hcl" else word)
        elif word not in FILLER_WORDS:
            unknown.append(word)
        i += len(word.split())

    if not ingredients:
        return unresolved("No known drug name found.")
    if unknown:
        return unresolved(f"Not understood: {', '.join(unknown)}.")
    row = next((r for r in store().table("drugs") if set(r.ingredients) == ingredients), None)
    if row is None:
        return unresolved(
            f"No drug in the table contains exactly {', '.join(sorted(ingredients))}."
        )
    if any(word not in row.data.get("strength_aliases", {}) for word in strength_words):
        return unresolved(f"Not understood for this drug: {', '.join(strength_words)}.")

    if strengths:
        amounts, per = _parse_strength(strengths[0])
        if by_ingredient:
            amounts = list(by_ingredient.values())
    elif strength_words:
        amounts, per = row.data["strength_aliases"][strength_words[0]], None
        strength_text = strength_words[0]
    else:
        amounts, per = [], None
    estrogen_mcg = row.data.get("strength_basis") == "estrogen_mcg"
    if mixed_units and not (estrogen_mcg and len(amounts) == 2):
        return unresolved("The strength mixes mg and mcg.")
    if estrogen_mcg and len(amounts) == 2 and amounts[1] >= 1:
        amounts = [amounts[0], amounts[1] / 1000]  # "1/20" is 1 mg with 20 mcg
    inhaled = all(p["unit"] == "actuation" for p in row.data["products"])
    if (
        inhaled
        and len(row.ingredients) > 1
        and strength_text
        and not re.search("[a-z]", strength_text)
    ):
        amounts = [a / 1000 for a in amounts]  # "250/50" on a combination inhaler is in mcg
    volume = float(strengths[0]["volume"] or 1) if strengths and per == "mL" else 1.0
    found = _with_product(
        text,
        row,
        amounts,
        by_ingredient,
        per,
        strength_text,
        brands,
        salts,
        forms,
        releases,
        other,
        volume,
    )
    if unsourced:
        found.notes.append(
            f'"{unsourced}" is not in RxNorm as a current name; it was read from an unsourced list.'
        )
    return found


def _salts(ingredients: set[str]) -> set[str]:
    rows = store().table("drugs")
    return {s for r in rows if ingredients <= set(r.ingredients) for s in r.data["salts"]}


def _with_product(
    text: str,
    row: Record,
    amounts: list[float],
    by_ingredient: dict[str, float],
    per: str | None,
    strength_text: str | None,
    brands: set[str],
    salts: set[str],
    forms: set[str],
    releases: set[str],
    other: tuple[float, str] | None,
    volume: float,
) -> DrugLookup:
    data = row.data
    notes: list[str] = []
    total = data.get("strength_basis") == "total"

    products = [
        p
        for p in data["products"]
        if all(_form_fits(form, p) for form in forms)
        and (not releases or releases == {p["release"]})
        and all(s in (p["salt"] or "") for s in salts & set(data["salts"]))
    ]
    if amounts:
        products = [
            p
            for p in products
            if _strength_fits(amounts, p, total)
            and all(
                isclose(p["amount_mg_per_unit"].get(i, 0), mg, rel_tol=0.01)
                for i, mg in by_ingredient.items()
            )
            and (p["unit"] == per if per else p["unit"] != "mL")
        ] or [
            p
            for p in products
            if (per is None and _has_other(p, (amounts[0], "mg/day")))  # patches
            # "1.5 mg/0.5 mL" on a single-dose injection
            or (
                per and p["unit"] == "injection" and _strength_fits([amounts[0] * volume], p, total)
            )
        ]
    listed = {s["unit"] for p in data["products"] for s in p.get("other_strength", [])}
    if other and other[1] == "units" and "units/mL" in listed and "units" not in listed:
        notes.append(f"{other[0]:g} units is read as a dose, not as the strength.")
        other = None
    if other:
        products = [p for p in products if _has_other(p, other)]
    branded = [p for p in products if brands <= {b["name"] for b in p["brands"]}]
    if brands and products and not branded:
        notes.append("This strength or form is not listed under the brand name; generic used.")
    products = branded or products
    if not salts and any(p["salt"] is None for p in products):
        products = [p for p in products if p["salt"] is None]
    immediate = [p for p in products if p["release"] == "immediate"]
    if not releases and 0 < len(immediate) < len(products):
        # Assume immediate release only if the salt cannot mean a different product: metoprolol
        # tartrate and succinate are not interchangeable.
        if len({p["salt"] for p in products}) == 1:
            products = immediate
            notes.append("Release type not stated; read as immediate release.")
        else:
            notes.append("Salt and release type not stated, and they change which product this is.")

    def shared(key: str) -> Any:
        values = [p[key] for p in products]
        return values[0] if values and all(v == values[0] for v in values) else None

    if not amounts and not other:
        product_status, message = "not_stated", "Drug found; no strength is written."
    elif not products:
        product_status = "not_listed"
        message = "Drug found, but this strength or form is not in the table."
    elif len(products) == 1:
        product_status, message = "matched", "Drug and product found."
    else:
        product_status, message = "ambiguous", "Drug found; several products fit the text."
    only = products[0] if product_status == "matched" else None
    rxcui = only and next(
        (b["rxcui"] for b in only["brands"] if b["name"] in brands), only["rxcui"]
    )
    return DrugLookup(
        text=text,
        status="resolved",
        message=message,
        record_ids=[row.id],
        drug=data["name"],
        ingredients=row.ingredients,
        ingredient_rxcuis=data["ingredient_rxcuis"],
        therapeutic_classes=data["therapeutic_classes"],
        schedule=data["schedule"],
        dose_basis_ingredients=data["dose_basis_ingredients"],
        product_status=product_status,
        strength_text=strength_text or (f"{other[0]:g} {other[1]}" if other else None),
        other_strength=f"{other[0]:g} {other[1]}" if other else None,
        stated_mg=amounts,
        rxcui=rxcui,
        product_name=only["name"] if only else None,
        form=shared("form"),
        release=shared("release"),
        unit=shared("unit"),
        amount_mg_per_unit=(shared("amount_mg_per_unit") or {}) if amounts or other else {},
        candidates=[p["name"] for p in products] if product_status == "ambiguous" else [],
        notes=notes,
    )
