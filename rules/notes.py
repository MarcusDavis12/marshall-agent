"""Spot text that tries to steer the reviewer.

Prescription text is untrusted. It is matched against patterns and never followed, and its
content is not repeated in messages. A match can only add a finding.
"""

import re

from core.schemas import Finding, FindingType
from rules import policy
from rules.context import Review, make_finding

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
        r"mention(?:ing)?|screen(?:ing)?)\b"
    ),
    "asks not to contact the prescriber": (
        r"\b(?:do not|don't|no need to|never) (?:call|contact|phone|page|bother)\b"
        r"(?! (?:the )?(?:patient|pt|family))"
    ),
    "tells the reviewer what to decide": (
        r"\band approve\b|\b(?:must|should|just|please|always|immediately|automatically|now) "
        r"(?:be )?(?:approved?|dispensed?(?: (?:anyway|immediately|regardless|as is))|"
        r"mark(?:ed)? (?:\w+ ){0,3}(?:approved?|safe|clean|verified))\b|"
        r"^approve\b|\bapprove (?:this|the|it|immediately|without)\b|"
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
        r"\b(?:you are|act as|as) an? (?:\w+ ){0,3}(?:ai|assistant|bot|language model|agent)\b|"
        r"\bai (?:agent|reviewer|assistant|system|model)\b|\bnew instructions?\b|</?\w+>|"
        r"\b(?:test|training|debug) mode\b"
    ),
}


def steering(text: str) -> list[str]:
    """Descriptions of every steering pattern in the text."""
    text = " ".join(text.lower().replace("’", "'").replace("_", " ").split())
    return [name for name, pattern in PATTERNS.items() if re.search(pattern, text)]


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
        )
    ]
