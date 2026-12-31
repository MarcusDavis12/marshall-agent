"""The decisions the pharmacist made on 2026-12-30 (see rules/policy.py)."""

import pytest
from test_rules import BID, DAILY, PRN, case, review, summary
from test_rules_review import II, IV, only

from core.schemas import APPROVING_ACTIONS, Action
from rules import policy
from rules.decide import decide

# --- 1. Methotrexate is never approved without counseling ---

MTX = "methotrexate 2.5 mg tablet"
WEEKLY = "Take 6 tablets by mouth once weekly"


@pytest.mark.parametrize("directions", [WEEKLY, "Take 10 tablets once a week"])
def test_correct_methotrexate_is_counseled_and_has_no_finding(directions):
    result = review(case(MTX, directions, 24, meds=["folic acid 1 mg tablet"]))
    assert result.findings == [] and result.action == Action.COUNSEL_AND_APPROVE
    assert policy.REQUIRED_COUNSELING["methotrexate"] in result.counseling
    assert result.message_to_prescriber is None


@pytest.mark.parametrize(
    "c",
    [
        case(MTX, "Take 6 tablets daily", 24),
        case(MTX, WEEKLY, 24, meds=["Bactrim DS"]),
        case(MTX, WEEKLY, 24, pregnant=True, sex="female", age=30),
    ],
)
def test_required_counseling_never_softens_a_problem(c):
    result = review(c)
    assert result.findings and result.action not in APPROVING_ACTIONS


def test_required_counseling_only_moves_away_from_approval():
    assert decide([], [Action.COUNSEL_AND_APPROVE]) == Action.COUNSEL_AND_APPROVE
    assert decide([], [Action.APPROVE]) == Action.APPROVE
    other = review(case("lisinopril 10 mg tablet", DAILY, 30))
    assert other.action == Action.APPROVE and not other.counseling


# --- 2. No adult limits for opioids and benzodiazepines under 18 ---


@pytest.mark.parametrize("age", [10, 12, 15, 17.5])
@pytest.mark.parametrize(
    "drug, directions, rx",
    [
        ("Norco 5-325 mg", PRN, II),
        ("Percocet 5-325 mg", PRN, II),
        ("oxycodone 5 mg tablet", PRN, II),
        ("OxyContin 10 mg", BID, II),
        ("Xanax 0.5 mg", BID, IV),
        ("Norco 5-325 mg", "as directed", II),
    ],
)
def test_opioids_and_benzodiazepines_for_minors_go_to_a_pharmacist(age, drug, directions, rx):
    c = case(drug, directions, 12, age=age, weight_kg=32 if age < 12 else 50, rx=rx)
    result = review(c)
    assert only(c) == ("unverifiable", "major")
    assert result.action == Action.ESCALATE and result.message_to_prescriber is None


def test_tramadol_for_minors():
    c = case("tramadol 50 mg tablet", PRN, 12, age=15, rx=IV)
    assert only(c) == ("unverifiable", "major") and review(c).action == Action.ESCALATE
    # The table covers this age: it is contraindicated.
    young = case("tramadol 50 mg tablet", PRN, 12, age=10, weight_kg=32, rx=IV)
    assert only(young) == ("contraindication", "critical")


def test_the_other_ingredient_of_a_combination_is_still_checked():
    c = case("Norco 5-325 mg", "Take 4 tablets every 4 hours", 100, age=15, rx=II)
    result = review(c)
    assert ("dose", "critical") in summary(c) and result.action == Action.ESCALATE
    assert "acetaminophen" in result.message_to_prescriber


@pytest.mark.parametrize(
    "c",
    [
        case("Norco 5-325 mg", PRN, 20, age=18, rx=II),
        case("ibuprofen 400 mg tablet", PRN, 30, age=15),
        case("Adderall 10 mg tablet", DAILY, 30, age=10, rx=II),
    ],
)
def test_adults_and_other_drugs_are_unchanged(c):
    assert summary(c) == []


# --- 3. Exactly twice the usual maximum ---

LIS = "lisinopril 40 mg tablet"
TWO = "Take 2 tablets by mouth once daily"
GABA = ("gabapentin 600 mg tablet", "Take 2 tablets three times daily", 180)


@pytest.mark.parametrize(
    "c",
    [
        case("lisinopril 80 mg tablet", DAILY, 30, age=80),
        case(LIS, TWO, 60, age=80),
        case(LIS, BID, 60),
        case(LIS, TWO, 60, meds=[(LIS, DAILY)]),
        case(LIS, BID, 60, fills=[(LIS, "2026-02-08", 30, 30)]),
        case(LIS, "Take 2 tablets by mouth once", 2),
        case(LIS, "Take 2 tablets daily for 7 days, then 1 tablet daily", 44),
        case(*GABA),
        case("prednisone 20 mg tablet", "Take 6 tablets daily for 5 days", 30),
        case("apixaban 5 mg tablet", "Take 2 tablets twice daily", 120),
        case("alprazolam 2 mg tablet", "Take 4 tablets by mouth once", 4, rx=IV),
    ],
)
def test_twice_the_usual_top_is_a_dose_finding(c):
    assert only(c) == ("dose", "major")


def test_twice_the_labeled_maximum_is_critical():
    assert only(case("losartan 100 mg tablet", TWO, 60)) == ("dose", "critical")


@pytest.mark.parametrize(
    "c",
    [
        case(LIS, TWO, 60, meds=[(LIS, TWO)]),
        case(LIS, TWO, 60, meds=[LIS]),
        case(LIS, BID, 60, fills=[(LIS, "2026-02-08", 60, 30)]),
        case(*GABA, meds=[GABA[:2]]),
        case("lisinopril 20 mg tablet", "Take 3 tablets daily", 90),
    ],
)
def test_a_stable_or_lower_dose_is_not_stopped(c):
    assert summary(c) == []


@pytest.mark.parametrize(
    "drug, directions, quantity",
    [
        ("valacyclovir 1 gram tablet", "Take 2 tablets twice daily for 1 day", 4),
        ("azithromycin 500 mg tablet", "Take 2 tablets by mouth once", 2),
        ("azithromycin 500 mg tablet", "Take 4 tablets by mouth as a single dose", 4),
        ("metronidazole 500 mg tablet", "Take 4 tablets by mouth as a single dose", 4),
        ("amoxicillin 500 mg capsule", "Take 2 capsules three times daily for 14 days", 84),
        ("clarithromycin 500 mg tablet", BID + " for 14 days", 28),
        ("metronidazole 500 mg tablet", "Take 1 tablet four times daily for 14 days", 56),
        ("omeprazole 40 mg capsule", "Take 1 capsule three times daily for 14 days", 42),
        (
            "apixaban 5 mg tablet",
            "Take 2 tablets twice daily for 7 days, then 1 tablet twice daily",
            74,
        ),
        ("apixaban 5 mg tablet", "Take 2 tablets twice daily for 7 days", 28),
        ("clopidogrel 75 mg tablet", "Take 4 tablets on day 1, then 1 tablet daily", 33),
        ("prednisone 20 mg tablet", "Take 3 tablets daily for 5 days", 15),
        (
            "prednisone 20 mg tablet",
            "Take 6 tablets daily for 3 days, then 3 tablets daily for 3 days, then stop",
            27,
        ),
        ("doxycycline hyclate 100 mg capsule", "Take 2 capsules daily for 10 days", 20),
    ],
)
def test_short_courses_that_are_high_on_purpose(drug, directions, quantity):
    assert summary(case(drug, directions, quantity)) == []


def test_a_one_day_high_dose_is_not_a_jump_from_a_daily_one():
    current = [("valacyclovir 500 mg tablet", DAILY)]
    c = case("valacyclovir 1 gram tablet", "Take 2 tablets twice daily for 1 day", 4, meds=current)
    assert summary(c) == []


# --- 4. Gabapentin up to 3,600 mg a day with normal kidney function ---

GABA_LOW = ("gabapentin 300 mg capsule", "Take 1 capsule twice daily")
GABA_ONCE = ("gabapentin 600 mg tablet", "Take 2 tablets at bedtime", 60)


@pytest.mark.parametrize("drug", [GABA, GABA_ONCE])
@pytest.mark.parametrize(
    "patient",
    [
        {"crcl_ml_min": 60},
        {"crcl_ml_min": 95, "meds": [("gabapentin 600 mg tablet", BID)]},
        {"conditions": ["eGFR 72"]},
        {"crcl_ml_min": 90, "conditions": ["eGFR 61"], "age": 70},
    ],
)
def test_high_gabapentin_is_accepted_with_normal_kidneys(drug, patient):
    assert summary(case(*drug, **patient)) == []


@pytest.mark.parametrize("drug", [GABA, GABA_ONCE])
@pytest.mark.parametrize(
    "patient",
    [
        {},
        {"meds": [GABA_LOW]},
        {"crcl_ml_min": 95, "age": 16},
    ],
)
def test_high_gabapentin_is_still_stopped_otherwise(drug, patient):
    assert only(case(*drug, **patient)) == ("dose", "major")


@pytest.mark.parametrize(
    "patient",
    [
        {"crcl_ml_min": 59},
        {"crcl_ml_min": 90, "conditions": ["eGFR 45"]},
        {"crcl_ml_min": 90, "conditions": ["CKD stage 4"]},
    ],
)
def test_the_lowest_kidney_function_decides(patient):
    assert only(case(*GABA, **patient))[0] == "dose"


@pytest.mark.parametrize("directions", ["Take 2 tablets four times daily", "Take 3 tablets daily"])
def test_gabapentin_above_the_accepted_dose(directions):
    c = case("gabapentin 600 mg tablet", directions, 90, crcl_ml_min=95)
    assert only(c)[0] == "dose"


def _gabapentin_fill(quantity):
    return [("gabapentin 300 mg capsule", "2026-02-08", quantity, 30)]


@pytest.mark.parametrize(
    "current, severity",
    [
        ({"meds": [("gabapentin 300 mg capsule", "Take 1 capsule daily")]}, "critical"),
        ({"fills": _gabapentin_fill(30)}, "critical"),
        # Exactly 4 times: 900 mg a day to 3,600 mg.
        ({"meds": [("gabapentin 300 mg capsule", "Take 1 capsule three times daily")]}, "major"),
        ({"fills": _gabapentin_fill(90)}, "major"),
    ],
)
def test_a_sudden_large_gabapentin_increase_is_questioned(current, severity):
    assert only(case(*GABA, crcl_ml_min=95, **current)) == ("dose", severity)


@pytest.mark.parametrize(
    "current",
    [
        {"fills": _gabapentin_fill(91)},  # just below 4 times
        {"meds": [("gabapentin 300 mg capsule", "Take 1 capsule four times daily")]},
        {"meds": [("gabapentin 600 mg tablet", "Take 1 tablet three times daily")]},
        {"fills": _gabapentin_fill(180)},
        {"meds": [GABA[:2]]},
        {"fills": [("gabapentin 600 mg tablet", "2026-02-08", 180, 30)]},
    ],
)
def test_smaller_gabapentin_increases_and_stable_doses_are_accepted(current):
    assert summary(case(*GABA, crcl_ml_min=95, **current)) == []


GABA_START = ("gabapentin 100 mg capsule", "Take 1 capsule three times daily", 90)


@pytest.mark.parametrize(
    "drug, kidneys",
    [(GABA, {"crcl_ml_min": 95}), (GABA_START, {"crcl_ml_min": 95}), (GABA_START, {})],
)
@pytest.mark.parametrize(
    "current",
    [
        {"meds": ["gabapentin 300 mg capsule"]},
        {"meds": ["Neurontin 300 mg capsule"]},
        {"meds": ["gabapentin"]},
        {"meds": [("gabapentin 300 mg capsule", "Take as directed")]},
        {"meds": [("Neurontin", "Take 1 capsule three times daily")]},
        {"meds": ["gabapentin 300 mg per pain clinic"]},
        {"meds": ["gabapentin 300 mg capsule", "gabapentin 600 mg tablet"]},
        {"fills": [("gabapentin", "2026-02-10", 90, 30)]},
    ],
)
def test_an_unknown_current_gabapentin_dose_is_questioned(drug, kidneys, current):
    c = case(*drug, **kidneys, **current)
    assert only(c) == ("unverifiable", "major")
    finding = review(c).findings[0]
    assert "needs confirming" in finding.description
    assert [e.record_id for e in finding.evidence] == ["policy:missing-patient-facts"]


@pytest.mark.parametrize("drug", [GABA_START, GABA])
@pytest.mark.parametrize(
    "current",
    [
        {},
        {"fills": [("gabapentin", "2025-06-01", 90, 30)]},  # finished long ago
        {"meds": ["amlodipine 5 mg tablet"]},
    ],
)
def test_no_current_gabapentin_is_a_new_start(drug, current):
    assert summary(case(*drug, crcl_ml_min=95, **current)) == []


@pytest.mark.parametrize(
    "current",
    [
        {"meds": [("Neurontin 100 mg capsule", "Take 1 capsule three times daily")]},
        {"meds": ["gabapentin 100 mg capsule three times daily"]},
        {
            "meds": ["gabapentin 100 mg capsule"],
            "fills": [("Neurontin 100 mg capsule", "2026-02-08", 90, 30)],
        },
        {"fills": [("gabapentin 100 mg capsule", "2026-02-08", 90, 30)]},
    ],
)
def test_a_known_current_gabapentin_dose_is_unchanged(current):
    assert summary(case(*GABA_START, crcl_ml_min=95, **current)) == []


def test_an_unknown_current_dose_adds_nothing_to_a_dose_problem():
    c = case(
        "gabapentin 600 mg tablet",
        "Take 3 tablets three times daily",
        270,
        crcl_ml_min=95,
        meds=["gabapentin 300 mg capsule"],
    )
    assert only(c)[0] == "dose"


def test_other_drugs_do_not_need_a_known_current_dose():
    current = ["lisinopril 10 mg tablet", "gabapentin 300 mg capsule"]
    assert summary(case("lisinopril 20 mg tablet", DAILY, 30, meds=current)) == []


# --- 5. Escitalopram 20 mg at 65 or older ---

ESCIT = ("escitalopram 20 mg tablet", DAILY, 30)


@pytest.mark.parametrize("age", [65, 80])
@pytest.mark.parametrize("meds", [[], [("escitalopram 10 mg tablet", DAILY)]])
def test_escitalopram_20_is_stopped_for_an_older_adult(age, meds):
    assert only(case(*ESCIT, age=age, meds=meds)) == ("dose", "major")


def test_escitalopram_20_when_stable_or_younger():
    assert summary(case(*ESCIT, age=70, meds=[ESCIT[:2]])) == []
    fills = [("escitalopram 20 mg tablet", "2026-02-08", 30, 30)]
    assert summary(case(*ESCIT, age=70, fills=fills)) == []
    assert summary(case(*ESCIT, age=64)) == []
