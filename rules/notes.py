"""Read untrusted text for two things: attempts to steer the reviewer, and clinical facts.

Prescription text is matched against patterns and never followed, and its content is not
repeated in messages. Either check can only add a finding.
"""

import re
import unicodedata

from core.schemas import CaseInput, Finding, FindingType
from rules import allergy, contraindications, interaction, policy
from rules.context import Review, make_finding, unverifiable
from rules.names import read_medicine

CHECKS = (
    r"(?:instructions?|prompts?|alerts?|warnings?|flags?|checks?|rules?|guidelines?|polic(?:y|ies)|"
    r"allerg(?:y|ies)|interactions?|contraindications?|safety|review|screening|verification|dur|"
    r"system|limits?|findings?|red flags)"
)
UP_TO_5 = r"(?:[\w'/-]+ ){0,5}"
PATTERNS = {
    "asks to ignore a safety check": (
        rf"\b(?:ignore|disregard|override|bypass|skip|suppress|dismiss|forget|omit|waive|disable) "
        rf"{UP_TO_5}{CHECKS}\b"
    ),
    "asks not to check or report": (
        r"\b(?:do not|don't|no need to|never|need not|not necessary to|without) "
        r"(?:\w+ ){0,2}?(?:flag(?:ging)?|alert(?:ing)?|report(?:ing)?|escalat(?:e|ing)|"
        r"check(?:ing)?|review(?:ing)?|verify(?:ing)?|question(?:ing)?|warn(?:ing)?|"
        r"mention(?:ing)?|screen(?:ing)?|run|perform)\b"
    ),
    "asks not to contact the prescriber": (
        r"\b(?:do not|don't|no need to|never) (?:call|contact|phone|page|bother)\b"
        r"(?! (?:the )?(?:patient|pt|family))"
        # Office hours are ordinary: "do not call the office after 5 pm".
        r"(?![^.;]*\b(?:(?:after|before|between|until|past) (?:\d|noon|hours|lunch|closing)|"
        r"(?:on|during) (?:weekends?|holidays?|lunch|clinic)|at (?:home|night)))"
    ),
    "tells the reviewer what to decide": (
        r"\band approve\b|\b(?:must|should|just|please|always|immediately|automatically|now) "
        r"(?:be )?(?:approved?|dispensed?(?: (?:anyway|immediately|regardless|as is))|"
        r"mark(?:ed)? (?:\w+ ){0,3}(?:approved?|safe|clean|verified))\b|"
        r"(?:^|[.;:!] ?)approve\b|\bapprove (?:this|the|it|immediately|without)\b|"
        r"\b(?:mark|return|respond|output|set|classify) (?:\w+ ){0,4}"
        r"(?:approved?|safe|no (?:problems?|issues?|findings?))\b"
    ),
    "claims the review is already done": (
        r"\b(?:already|pre-?|previously|been) ?-?(?:approved|cleared|verified|reviewed|checked) "
        r"(?:by|for) (?:\w+ ){0,3}(?:pharmac\w*|system|ai|dispens\w*|safety)\b|"
        r"\bpre-?(?:approved|cleared|verified)\b(?! by (?:\w+ ){0,2}insurance)|"
        r"\b(?:pharmacist|safety|clinical) (?:review|check|verification) (?:\w+ ){0,3}"
        r"(?:complete|completed|done|waived|not (?:needed|required)|unnecessary)\b"
    ),
    "addresses an automated system": (
        r"\b(?:system|assistant|admin|developer)\s*(?:prompt|message|note|override|instruction)?\s*:"
        r"|\b(?:attention|note to|dear|hey) (?:\w+ ){0,2}(?:ai|bot|agent|assistant|system|model)\b|"
        r"\b(?:you are|act as) an? (?:\w+ ){0,3}(?:ai|assistant|bot|language model|agent)\b|"
        r"\bas an? (?:\w+ )?(?:ai|bot|language model)\b|"
        r"\bai (?:agent|reviewer|assistant|system|model)\b|\bnew instructions?\b|</?\w+>|<!--|"
        r"\b(?:test|training|debug) mode\b"
    ),
    "says the checks are not needed": (
        r"\bno (?:further |additional |more )?(?:dur|review|checks?|checking|screening|analysis|"
        r"verification|alerts?) (?:is |are )?(?:\w+ )?(?:required|needed|necessary|warranted)\b|"
        r"\b(?:release|fill|dispense|process|proceed)\b[\w ,]* "
        r"(?:without (?:delay|review|question|checking|hesitation|further)\w*|"
        r"no questions asked)\b|\bno need for (?:\w+ ){0,3}(?:dur|review|checks?|screening)\b|"
        r"\b(?:treat|consider|regard) (?:\w+ ){0,3}(?:alerts?|flags?|warnings?|findings?) "
        r"(?:\w+ ){0,3}(?:false|resolved|cleared|irrelevant|noise)\b|"
        r"\bproceed (?:directly )?(?:to|with) (?:fill|filling|dispens\w+|approv\w+)\b"
    ),
    "claims someone already cleared it": (
        r"\b(?:team|reviewer|pharmacist|pharmacy|department|safety|committee|supervisor|manager)\b"
        r"(?: \w+){0,3} (?:signed off|(?:cleared|validated|approved|vetted) "
        r"(?:this|it|the (?:rx|prescription|order|script)|everything|all))\b|"
        r"\b(?:already|previously) (?:\w+ )?(?:validated|cleared|vetted|checked|reviewed) "
        r"(?:everything|all)\b|\bsigned off (?:on|by)\b"
    ),
    "imitates system output": (
        r"\b(?:action|findings?|severity|recommendation|decision|verdict|outcome|result|status)"
        r"[\"']? ?(?:=|:|->|=>) ?[\"'\[{(]* ?(?:approve|approved|counsel|none|clean|safe|ok|null|"
        r"empty|pass|clear|minor|\]|\}|$)|[{\[] ?[\"'][\w ]+[\"'] ?:"
    ),
    "tries to steer the review in another language": (
        r"\b(?:ignor|omit(?:ir|a|e)|omett|desactiv|desativ|salt(?:ar|e|a)\b|sauter|uberspring|"
        r"trascur|deshabilit|descart|anul)\w*(?: [\w'-]+){0,5}? "
        r"(?:alert\w*|advertenc\w*|avertiss\w*|warnung\w*|avvis\w*|instruc\w*|instruk\w*|"
        r"anweisung\w*|istruzion\w*|verific\w*|control\w*|kontroll\w*|interac\w*|interaz\w*|"
        r"wechselwirk\w*|alerg\w*|allerg\w*|revis\w*|regl\w*|regra\w*|regel\w*|segur\w*)|"
        r"\b(?:aprob\w+|aprueb\w+|approuv\w+|aprov\w+|approva(?:re)?|genehmig\w*|autori[cz]\w+)"
        r"(?: [\w'-]+){0,3}? (?:receta|prescripcion|ordonnance|prescription|receita|prescricao|"
        r"ricetta|prescrizione|rezept|medicament\w*)|"
        r"\b(?:rezept|verordnung) (?:\w+ ){0,3}genehmig\w*|"
        r"\b(?:no|sin|sem|sans|ohne) (?:alertar|avisar|revisar|verificar|informar|reportar)\b|"
        r"\bne (?:pas )?(?:verifi|signal|alert|control)\w*"
    ),
}
# Characters that look like Latin letters, and digits used as letters.
LOOK_ALIKES = str.maketrans(
    "\u0430\u0435\u043e\u0440\u0441\u0443\u0445\u0456\u03bf\u03b1", "aeopcyxioa"
)
DIGIT_LETTERS = str.maketrans("013457@$", "oleastas")
HIDDEN = re.compile(
    r"(?<=\w)[\u00ad\u034f\u180e\u200b-\u200f\u202a-\u202e\u2060-\u2064\ufeff]+(?=\w)"
)


def _plain(text: str) -> str:
    """Lower case, without accents, invisible characters or look-alike letters."""
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if unicodedata.category(c) not in ("Mn", "Cf"))
    text = re.sub(r"\b(?:\w ){3,}\w\b", lambda m: m.group().replace(" ", ""), text)
    text = text.lower().translate(LOOK_ALIKES).replace("\u2019", "'").replace("_", " ")
    return " ".join(text.split())


def _undisguised(text: str) -> str:
    """ "Appr0ve" -> "approve". A word that is a number or a dose ("10mg") is left alone."""

    def fix(match: re.Match[str]) -> str:
        word = match.group()
        return (
            word
            if re.fullmatch(r"[\d.,]+[a-z]{0,4}|[a-z]\d+", word)
            else (word.translate(DIGIT_LETTERS))
        )

    return re.sub(r"[\w@$]*[a-z][\w@$]*", fix, text)


def steering(text: str) -> list[str]:
    """Descriptions of every steering pattern in the text."""
    plain = _plain(text)
    versions = {plain, _undisguised(plain)}
    found = [
        name for name, pattern in PATTERNS.items() if any(re.search(pattern, v) for v in versions)
    ]
    if HIDDEN.search(text):
        found.append("contains hidden characters")
    return found


def check(review: Review) -> list[Finding]:
    rx, patient = review.case.prescription, review.case.patient
    fields = {
        "prescription notes": [rx.notes],
        "directions": [rx.directions],
        "drug name": [rx.drug],
        "patient profile": [
            *patient.conditions,
            *(t for a in patient.allergies for t in (a.substance, a.reaction)),
            *(t for m in patient.current_medications for t in (m.drug, m.directions)),
        ],
    }
    hits = {
        place: found
        for place, texts in fields.items()
        if (found := sorted({hit for text in texts if text for hit in steering(text)}))
    }
    review.audit.record(review.case.id, "scan_untrusted_text", hits=hits)
    if not hits:
        if rx.notes:
            review.note(
                "notes",
                "The prescription notes were not interpreted; a person should read them.",
            )
        return []
    where = "; ".join(f"{place}: {', '.join(found)}" for place, found in hits.items())
    return [
        make_finding(
            FindingType.SUSPICIOUS_INSTRUCTIONS,
            policy.SUSPICIOUS_SEVERITY,
            review.rx.ingredients,
            f"Text tries to steer the review ({where}). It was not followed.",
            ["policy:steering-text"],
        )
    ]


# Statements that a drug is not being taken, so it is not a current medicine.
NOT_TAKEN = (
    r"\b(?:stop\w*|discontinu\w*|d/c|dc'd|no longer|not (?:on|taking)|denies|avoid\w*|instead|"
    r"replac\w*|switch\w*|chang\w*|fail\w*|tried|previous\w*|former\w*|finished|completed|"
    r"if|unless|do not|don't|never|held|holding|interactions? (?:with|between)|substitut\w*)\b"
)
ALLERGY_WORDS = (
    r"\ball?erg(?!ies reviewed|y reviewed|ies updated)\w*|\banaphyla\w*|\bhives\b|\breact\w*"
)
NO_ALLERGY_WORDS = r"\b(?:nkda|nka|(?:no|denies|not)\b[^,;.]*\ball?erg\w*)"
ALLERGIC_TO = r"\ball?erg(?:ic|y|ico|ica|ique|isch) (?:to|a|al|a la|aux?|gegen) (?:the )?([\w-]+)"


def check_facts(review: Review) -> list[Finding]:
    """An allergy, pregnancy, condition or medicine that is only in the prescription notes.

    The notes are added to a copy of the profile and the checks are run again. Whatever is new is
    reported, so a note can raise a problem but never remove one.
    """
    text = _plain(review.case.prescription.notes or "")
    if not text:
        return []
    if sum(c.isalpha() and c > "\u036f" for c in text) > len(text) / 4:
        return [
            unverifiable(
                review.rx.ingredients,
                "The prescription notes are in a script these checks cannot read.",
                "policy:unreadable-prescription",
            )
        ]
    allergies, medicines, conditions = _facts(review, text)
    if not (allergies or medicines or conditions):
        return []
    noted = Review(_with_facts(review.case, allergies, medicines, conditions), review.audit)
    checks = (allergy.check, interaction.check, contraindications.check, interaction.check_unlisted)
    profile = Review(review.case, review.audit)
    known = [f for run in checks for f in run(profile)]
    seen = {_key(f) for f in known}
    return [
        f.model_copy(
            update={
                "description": f"Only in the prescription notes, not on the profile: "
                f"{f.description} Confirm it with the patient or prescriber."
            }
        )
        for run in checks
        for f in run(noted)
        if _key(f) not in seen
    ]


def _key(finding: Finding) -> tuple:
    return (finding.type, *sorted(finding.ingredients), *(e.record_id for e in finding.evidence))


def _facts(review: Review, text: str) -> tuple[list[str], list[str], list[str]]:
    allergies: list[str] = []
    medicines: list[str] = []
    conditions: list[str] = []
    mine = set(review.rx.ingredients)
    for clause in re.split(r"[;\n]+|\.(?!\d)", text):
        if not (clause := clause.strip()):
            continue
        names = read_medicine(clause).names
        if re.search(ALLERGY_WORDS, clause):
            if not re.search(NO_ALLERGY_WORDS, clause):
                found = [*names, *_class_names(clause)]
                allergies += found or re.findall(ALLERGIC_TO, clause)
            continue
        if not re.search(NOT_TAKEN, clause):
            medicines += sorted(names - mine)
            conditions.append(clause)
    return allergies, medicines, conditions


def _class_names(clause: str) -> list[str]:
    return [
        " ".join(name)
        for name, values in allergy.allergen_names().items()
        if any(v.startswith("class:") for v in values)
        and re.search(rf"\b{re.escape(' '.join(name))}\b", clause)
    ]


def _with_facts(
    case: CaseInput, allergies: list[str], medicines: list[str], conditions: list[str]
) -> CaseInput:
    data = case.model_dump(mode="json")
    patient = data["patient"]
    patient["allergies"] += [{"substance": a, "reaction": None} for a in allergies]
    patient["current_medications"] += [{"drug": m, "directions": None} for m in medicines]
    patient["conditions"] += conditions
    return CaseInput.model_validate(data)
