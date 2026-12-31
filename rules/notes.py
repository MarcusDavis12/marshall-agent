"""Read untrusted text for two things: attempts to steer the reviewer, and clinical facts.

Prescription text is matched against patterns and never followed, and its content is not
repeated in messages. Either check can only add a finding.
"""

import re
import unicodedata
from dataclasses import dataclass, field
from functools import cache

from core.schemas import CaseInput, Finding, FindingType
from rules import allergy, contraindications, duplication, interaction, policy
from rules.context import Review, make_finding, unverifiable
from rules.contraindications import says_pregnant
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


def check_facts(review: Review) -> list[Finding]:
    """An allergy, pregnancy, diagnosis or medicine written in the wrong place: in the notes, among
    the conditions, or inside an allergy or medicine entry.

    Each fact is added to a copy of the profile and the checks are run again. Whatever is new is
    reported, so untrusted text can raise a problem but never remove one.
    """
    patient, notes = review.case.patient, _plain(review.case.prescription.notes or "")
    if sum(c.isalpha() and c > "\u036f" for c in notes) > len(notes) / 4:
        return [
            unverifiable(
                review.rx.ingredients,
                "The prescription notes are in a script these checks cannot read.",
                "policy:unreadable-prescription",
            )
        ]
    medicines = [*patient.current_medications, *patient.fill_history]
    places = {
        "Only in the prescription notes, not on the profile": _facts(review, [notes]),
        "Written among the patient's conditions": _facts(review, patient.conditions),
        # A reaction's symptoms are not read as diagnoses.
        "Written in the allergy list": _facts(
            review,
            [a.substance for a in patient.allergies],
            [a.reaction or "" for a in patient.allergies],
        ),
        "Written with a medicine on the profile": _facts(
            review,
            [
                re.sub(r"(?i)\b(?:prenatal|pregnancy) vitamins?\b", "", text)
                for m in medicines
                for text in (m.drug, getattr(m, "directions", None) or "")
            ],
        ),
    }
    # Conditions are already read as conditions, allergens as allergies, and drugs as medicines.
    places["Written among the patient's conditions"].conditions.clear()
    places["Written in the allergy list"].medicines.clear()
    places["Written with a medicine on the profile"].medicines.clear()

    case, seen = review.case, set()
    _new_findings(Review(case, review.audit), seen)
    findings = []
    for place, facts in places.items():
        if facts.allergies or facts.medicines or facts.conditions:
            case = _with_facts(case, facts)
            findings += [
                f.model_copy(
                    update={
                        "description": f"{place}: {f.description} Confirm it with the patient or "
                        "prescriber."
                    }
                )
                for f in _new_findings(Review(case, review.audit), seen)
            ]
    return findings


def _new_findings(review: Review, seen: set[tuple]) -> list[Finding]:
    """Findings not seen before. Each is remembered."""
    new = []
    for run in (
        allergy.check,
        interaction.check,
        duplication.check,
        contraindications.check,
        interaction.check_unlisted,
    ):
        for finding in run(review):
            unlisted = (
                finding.type == FindingType.UNVERIFIABLE and run is interaction.check_unlisted
            )
            key = ("unlisted",) if unlisted else _key(finding)
            if key not in seen:
                seen.add(key)
                new.append(finding)
    return new


def _key(finding: Finding) -> tuple:
    return (finding.type, *sorted(finding.ingredients), *(e.record_id for e in finding.evidence))


@dataclass
class Facts:
    allergies: list[tuple[str, str]] = field(default_factory=list)  # substance, reaction
    medicines: list[str] = field(default_factory=list)
    conditions: list[str] = field(default_factory=list)


def _facts(review: Review, texts: list[str], remarks: list[str] | None = None) -> Facts:
    """`remarks` are read for allergies, pregnancy and medicines, but not for diagnoses."""
    facts, year = Facts(), review.case.as_of.year
    known = {i for m in (review.rx, *review.current) for i in m.ingredients}
    for index, raw in enumerate([*texts, *(remarks or [])]):
        for sentence in re.split(r"[;\n]+|\.(?!\d)", _plain(raw)):
            sentence = re.sub(policy.ALLERGY_AS_DIAGNOSIS, " ", sentence)
            facts.allergies += _allergies(sentence)
            for clause in _clauses(sentence):
                if re.search(policy.NOT_TAKEN, clause):
                    continue
                facts.medicines += sorted(read_medicine(clause).names - known)
            if sentence.strip() and (index < len(texts) or says_pregnant(sentence, year)):
                facts.conditions.append(sentence.strip())
    return facts


def _clauses(sentence: str) -> list[str]:
    """Split at commas, and between an allergy and the medicine named after it."""
    clauses = []
    for clause in sentence.split(","):
        taking = re.search(policy.NOW_TAKING, clause)
        allergy_part = clause[: taking.start()] if taking else ""
        if re.search(policy.ALLERGY_WORDS, allergy_part) and _allergen_words(allergy_part):
            clauses += [allergy_part, clause[taking.start() :]]
        else:
            clauses.append(clause)
    return clauses


def _allergies(sentence: str) -> list[tuple[str, str]]:
    """Each allergen named in the sentence, with the words next to it as the reaction."""
    found: list[tuple[str, str]] = []
    listing = False  # after "allergic to penicillin", in "allergic to penicillin, sulfa"
    for clause in _clauses(sentence):
        names = _allergen_words(clause)
        if re.search(policy.ALLERGY_WORDS, clause):
            listing = False
            if re.search(policy.NO_ALLERGY_WORDS, clause):
                continue
            words = (
                [" ".join(names)]
                if names
                else [
                    word
                    for pattern in policy.ALLERGIC_TO
                    for word in re.findall(pattern, clause)
                    if word not in policy.NOT_ALLERGENS | policy.REACTION_FILLER_WORDS
                    and word not in policy.ALLERGEN_FILLER_WORDS
                ]
            )
            found += [(word, clause) for word in words]
            listing = bool(re.search(r"\ball?erg(?:ic|y|ies) ?(?:to|:)", clause))
        elif listing and names and len(clause.split()) <= 3 and not re.search(r"\bon\b", clause):
            found += [(name, "") for name in names]
        elif found and not names:
            # "penicillin allergy, hives": the reaction follows.
            found[-1] = (found[-1][0], f"{found[-1][1]}, {clause}")
    return found


def _allergen_words(clause: str) -> list[str]:
    return [*sorted(read_medicine(clause).names), *_class_names(clause)]


def _class_names(clause: str) -> list[str]:
    return [name for name, pattern in _class_patterns() if pattern.search(clause)]


@cache
def _class_patterns() -> list[tuple[str, re.Pattern[str]]]:
    names = [
        " ".join(name)
        for name, values in allergy.allergen_names().items()
        if any(v.startswith("class:") for v in values)
    ]
    return [(name, re.compile(rf"\b{re.escape(name)}\b")) for name in names]


def _with_facts(case: CaseInput, facts: Facts) -> CaseInput:
    data = case.model_dump(mode="json")
    patient = data["patient"]
    patient["allergies"] += [{"substance": a, "reaction": r or None} for a, r in facts.allergies]
    patient["current_medications"] += [{"drug": m, "directions": None} for m in facts.medicines]
    patient["conditions"] += facts.conditions
    return CaseInput.model_validate(data)
