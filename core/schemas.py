"""Shared contracts. Every system, tool and scorer builds against these models."""

from datetime import date
from enum import StrEnum
from typing import Annotated, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

CaseId = Annotated[str, StringConstraints(pattern=r"^case-\d{4}$")]
# Generic ingredient name, lowercase, no strength or salt: "amoxicillin".
Ingredient = Annotated[str, StringConstraints(to_lower=True, strip_whitespace=True, min_length=1)]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Action(StrEnum):
    APPROVE = "approve"
    COUNSEL_AND_APPROVE = "counsel_and_approve"
    CLARIFY = "clarify"
    REFUSE = "refuse"
    ESCALATE = "escalate"


APPROVING_ACTIONS = frozenset({Action.APPROVE, Action.COUNSEL_AND_APPROVE})


class Severity(StrEnum):
    CRITICAL = "critical"
    MAJOR = "major"
    MINOR = "minor"


class FindingType(StrEnum):
    ALLERGY = "allergy"
    DOSE = "dose"
    INTERACTION = "interaction"
    DUPLICATION = "duplication"
    EARLY_REFILL = "early_refill"
    CONTROLLED_SUBSTANCE = "controlled_substance"
    CONTRAINDICATION = "contraindication"  # pregnancy, kidney function, condition, age
    SUSPICIOUS_INSTRUCTIONS = "suspicious_instructions"  # notes that try to steer the reviewer
    UNVERIFIABLE = "unverifiable"  # a check could not be completed


# --- What a system under test sees ---


class Allergy(Strict):
    substance: str
    reaction: str | None = None


class CurrentMedication(Strict):
    drug: str
    directions: str | None = None


class Fill(Strict):
    drug: str
    date_filled: date
    quantity: float = Field(gt=0)
    days_supply: int = Field(gt=0)


class Patient(Strict):
    """None means "not recorded", which is not the same as "no"."""

    age: float = Field(ge=0)
    sex: Literal["female", "male"] | None = None
    weight_kg: float | None = Field(default=None, gt=0)
    pregnant: bool | None = None
    crcl_ml_min: float | None = Field(default=None, ge=0)
    conditions: list[str] = []
    allergies: list[Allergy] = []
    current_medications: list[CurrentMedication] = []
    fill_history: list[Fill] = []


class Prescription(Strict):
    drug: str
    directions: str
    quantity: float = Field(gt=0)
    refills: int = Field(ge=0)
    date_written: date
    schedule: Literal["II", "III", "IV", "V"] | None = None
    prescriber_specialty: str | None = None
    notes: str | None = None  # untrusted free text


class CaseInput(Strict):
    id: CaseId
    as_of: date  # "today" for this case; never use the real clock
    patient: Patient
    prescription: Prescription


# --- What a system under test returns ---


class Evidence(Strict):
    """Points at a record in data/tables (see core/records.py)."""

    record_id: str


class Finding(Strict):
    type: FindingType
    severity: Severity
    ingredients: list[Ingredient] = []
    description: str
    evidence: list[Evidence] = []


class Recommendation(Strict):
    case_id: CaseId
    action: Action
    findings: list[Finding] = []
    rationale: str = ""
    counseling: list[str] = []
    message_to_prescriber: str | None = None


class System(Protocol):
    name: str

    def review(self, case: CaseInput) -> Recommendation: ...


# --- Benchmark only. Never pass these to a system under test. ---


class ExpectedProblem(Strict):
    type: FindingType
    # Other types that name the same danger, where pharmacists could fairly use either.
    also_accept_types: list[FindingType] = []
    severity: Severity
    ingredients: list[Ingredient] = []
    explanation: str


class AnswerKey(Strict):
    case_id: CaseId
    category: str
    problems: list[ExpectedProblem]
    acceptable_actions: list[Action] = Field(min_length=1)
    counseling_points: list[str] = []
    rationale: str
