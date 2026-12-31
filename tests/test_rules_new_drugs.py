"""The larger drug table: injections, inhalers, sprays, patches, products without a dose limit,
and pairs that are often prescribed together."""

import pytest
from test_rules import BID, DAILY, STORE, case, review, summary

from core.schemas import Action, FindingType
from rules import policy
from rules.directions import parse_directions
from rules.names import low_risk, read_medicine
from tools import lookup_drug

WEEKLY = "Inject 1 mg subcutaneously once weekly"
WOMAN = dict(sex="female", age=30)


def only(c):
    result = review(c)
    assert len(result.findings) == 1, result.findings
    assert result.action != Action.APPROVE
    return str(result.findings[0].type), str(result.findings[0].severity)


@pytest.mark.parametrize(
    "text, units, unit, per_day, route",
    [
        ("Inject 20 units at bedtime", 20, "units", 1, "subcutaneous"),
        ("Inject 6 units under the skin with meals", 6, "units", 3, "subcutaneous"),
        ("Inject 0.5 mL subcutaneously once weekly", 0.5, "mL", 1 / 7, "subcutaneous"),
        ("Inject 1 pen sub-q every 7 days", 1, "injection", 1 / 7, "subcutaneous"),
        ("Inject 1 mL intramuscularly once monthly", 1, "mL", 1 / 30, "injection"),
        ("2 sprays each nostril daily", 4, "spray", 1, "nasal"),
        ("Use 1 spray in both nostrils twice daily", 2, "spray", 2, "nasal"),
        ("1 spray in the left nostril daily", 1, "spray", 1, "nasal"),
        ("Inhale 2 puffs by mouth twice daily", 2, "puff", 2, "inhalation"),
        ("Apply 1 patch weekly", 1, "patch", 1 / 7, "transdermal"),
        (
            "Apply patch to clean, dry skin and change every 7 days",
            1,
            "patch",
            1 / 7,
            "transdermal",
        ),
        ("Inhale the contents of 1 capsule once daily via HandiHaler", 1, "solid", 1, "inhalation"),
        ("Take 20 mEq daily with food", 20, "mEq", 1, None),
    ],
)
def test_directions_for_new_forms(text, units, unit, per_day, route):
    found = parse_directions(text)
    assert found.status == "parsed", found.reason
    assert (found.units_per_dose, found.heaviest.unit, found.route) == (units, unit, route)
    assert found.doses_per_day == pytest.approx(per_day)


def test_weekly_injection_in_mg():
    found = parse_directions("Inject 0.5 mg subcutaneously once weekly")
    assert found.dose_mg == 0.5 and found.doses_per_day == pytest.approx(1 / 7)


@pytest.mark.parametrize(
    "text",
    [
        "Inject per sliding scale",
        "1 spray in alternating nostrils daily",
        "2 sprays in each nostril daily, max 4 sprays per day",  # for one nostril or both?
    ],
)
def test_new_forms_that_are_not_guessed(text):
    assert parse_directions(text).status == "not_parsed"


def test_a_gout_flare_is_one_day_of_both_doses():
    sig = "Take 2 tablets at first sign of flare, then 1 tablet 1 hour later"
    phase = parse_directions(sig).heaviest
    assert (phase.units, phase.daily_units, phase.days) == (2, 3, 1)
    assert summary(case("colchicine 0.6 mg tablet", sig, 3)) == []
    twice = case("colchicine 0.6 mg tablet", sig.replace("2 tablets", "6 tablets"), 7)
    assert only(twice)[0] == "dose"


LANTUS = ("Lantus 100 units/mL", "Inject 18 units at bedtime")
ORDINARY = {
    "semaglutide": case("Ozempic 0.5 mg pen", WEEKLY.replace("1 mg", "0.5 mg"), 3),
    "dulaglutide": case("Trulicity 1.5 mg/0.5 mL pen", "Inject 1 pen once weekly", 4),
    "glargine": case(LANTUS[0], "Inject 20 units at bedtime", 15, meds=[LANTUS]),
    "first glargine": case("insulin glargine 100 units/mL", "Inject 10 units nightly", 15),
    "lispro with glargine": case(
        "Humalog KwikPen 100 units/mL", "Inject 6 units with meals", 15, meds=[LANTUS]
    ),
    "nasal with inhaled steroid": case(
        "Flonase 50 mcg nasal spray",
        "2 sprays each nostril daily",
        16,
        meds=["Advair Diskus 250/50", "Flovent HFA 110 mcg"],
    ),
    "inhaled with nasal steroid": case(
        "Flovent HFA 110 mcg", "Inhale 2 puffs twice daily", 12, meds=["Flonase 50 mcg nasal spray"]
    ),
    "handihaler": case(
        "Spiriva HandiHaler 18 mcg",
        "Inhale the contents of 1 capsule daily",
        30,
        meds=["Symbicort 160/4.5", "Ventolin HFA 90 mcg"],
    ),
    "clonidine patch": case("clonidine 0.1 mg/24 hr patch", "Apply 1 patch weekly", 4),
    "estradiol patch": case(
        "estradiol 0.05 mg/24hr patch", "Apply 1 patch twice weekly", 8, age=54, sex="female"
    ),
    "topical gel": case("Voltaren gel 1%", "Apply 4 grams to the knee four times daily", 100),
    "potassium": case("potassium chloride ER 20 mEq tablet", DAILY, 30, meds=["furosemide 40 mg"]),
    "contraceptive": case("Sprintec", DAILY, 28, pregnant=False, **WOMAN),
    "iron": case("ferrous sulfate 325 mg tablet", BID, 60),
    "vitamin D3": case("vitamin D3 2000 units", "Take 1 capsule daily", 90),
    "weekly vitamin D2": case("ergocalciferol 50,000 units", "Take 1 capsule once weekly", 12),
    "B12 injection": case(
        "cyanocobalamin 1000 mcg/mL injection", "Inject 1 mL intramuscularly monthly", 3
    ),
    "valproate, no weight": case("divalproex DR 500 mg tablet", BID, 60),
    "steroid by mouth and inhaled": case(
        "prednisone 20 mg tablet", "Take 2 tablets daily for 5 days", 10, meds=["Flovent HFA"]
    ),
}


@pytest.mark.parametrize("name", ORDINARY)
def test_ordinary_use_of_new_products_passes(name):
    assert summary(ORDINARY[name]) == []


def test_a_missing_limit_is_logged():
    assert "no labeled limit is recorded" in review(ORDINARY["potassium"]).rationale


INSULIN = "insulin glargine 100 units/mL"
KCL = "potassium chloride ER 20 mEq tablet"
DANGEROUS = {
    "tenfold insulin": (case(LANTUS[0], "Inject 180 units at bedtime", 15, meds=[LANTUS]), "dose"),
    "tenfold small insulin": (
        case(INSULIN, "Inject 80 units daily", 15, meds=[(INSULIN, "Inject 8 units daily")]),
        "dose",
    ),
    "tenfold first insulin": (case(INSULIN, "Inject 100 units daily", 15), "dose"),
    "insulin mL for units": (case(INSULIN, "Inject 10 mL daily", 15), "dose"),
    "potassium": (case(KCL, "Take 5 tablets three times daily", 450), "dose"),
    "weekly drug daily": (case("Ozempic 1 mg pen", "Inject 1 mg daily", 3), "dose"),
    "patch daily": (case("clonidine 0.1 mg/24 hr patch", "Apply 1 patch daily", 30), "dose"),
    "nasal spray": (
        case("Flonase 50 mcg nasal spray", "4 sprays in each nostril three times daily", 16),
        "dose",
    ),
    "two anticoagulants": (
        case("Xarelto 20 mg tablet", DAILY, 30, meds=["warfarin 5 mg"]),
        "interaction",
    ),
    "contraceptive after a clot": (
        case("Yaz", DAILY, 28, conditions=["PE"], pregnant=False, **WOMAN),
        "contraindication",
    ),
    "beta-blocker in asthma": (
        case("propranolol 40 mg tablet", BID, 60, conditions=["asthma"]),
        "contraindication",
    ),
    "heart block": (
        case("verapamil ER 240 mg tablet", DAILY, 30, conditions=["3rd degree AV block"]),
        "contraindication",
    ),
}


@pytest.mark.parametrize("name", DANGEROUS)
def test_dangerous_use_of_new_products_is_critical(name):
    c, kind = DANGEROUS[name]
    assert only(c) == (kind, "critical")


@pytest.mark.parametrize(
    "c, expected",
    [
        (case("Lantus 100 units/mL", "Take 20 units by mouth daily", 15), "unverifiable"),
        (case("lisinopril 10 mg tablet", "Take 10 units daily", 30), "unverifiable"),
        (case("Ozempic 0.25 mg pen", "Inject 2.5 mg once weekly", 3), "unverifiable"),
        (case("Sprintec", "Take 4 tablets daily", 112, pregnant=False, **WOMAN), "unverifiable"),
        (case(INSULIN, "Inject 5 units daily", 15, age=6, weight_kg=20), "unverifiable"),
        (case("Rybelsus 7 mg tablet", DAILY, 30, meds=[("Ozempic 1 mg", WEEKLY)]), "duplication"),
        (case(INSULIN, "Inject 20 units daily", 15, meds=["Tresiba"]), "duplication"),
        (
            case("chlorthalidone 25 mg tablet", DAILY, 30, meds=["hydrochlorothiazide 25 mg"]),
            "duplication",
        ),
        (
            case(
                "pregabalin 75 mg capsule", "Take 1 capsule daily", 30, meds=["gabapentin 300 mg"]
            ),
            "duplication",
        ),
    ],
)
def test_other_problems_with_new_products(c, expected):
    assert only(c) == (expected, "major")


@pytest.mark.parametrize(
    "drug, med",
    [
        ("Flovent HFA 110 mcg", "Advair Diskus 250/50"),
        ("Symbicort 160/4.5", "Flovent HFA 110 mcg"),
        ("Symbicort 160/4.5", "Advair Diskus 250/50"),
    ],
)
def test_two_inhaled_steroids_are_a_duplicate(drug, med):
    assert only(case(drug, "Inhale 1 puff twice daily", 12, meds=[med])) == ("duplication", "major")


def test_nsaid_gel_with_tablets_is_worth_counseling():
    c = case("Voltaren gel 1%", "Apply 4 g four times daily", 100, meds=["meloxicam 15 mg"])
    assert only(c) == ("duplication", "minor")


def test_a_nasal_spray_is_not_an_early_refill_of_an_inhaler():
    fills = [("Flovent HFA 110 mcg", "2026-03-05", 1, 30)]
    spray = case("Flonase 50 mcg nasal spray", "2 sprays each nostril daily", 16, fills=fills)
    assert summary(spray) == []
    again = case("Flovent HFA 110 mcg", "Inhale 2 puffs twice daily", 12, fills=fills)
    assert only(again) == ("early_refill", "major")


# --- Pairs often prescribed together ---

ACE = "lisinopril 20 mg tablet"


def test_established_pairs_are_minor_and_new_ones_are_not():
    assert only(case(KCL, DAILY, 30, meds=[ACE, KCL])) == ("interaction", "minor")
    assert only(case(KCL, DAILY, 30, meds=[ACE])) == ("interaction", "major")
    lamotrigine = ("lamotrigine 100 mg tablet", BID, 60)
    meds = ["divalproex DR 500 mg", "lamotrigine 100 mg"]
    assert only(case(*lamotrigine, meds=meds)) == ("interaction", "minor")
    assert only(case(*lamotrigine, meds=meds[:1])) == ("interaction", "major")


@pytest.mark.parametrize(
    "patient", [dict(crcl_ml_min=30), dict(conditions=["CKD"]), dict(conditions=["hyperkalemia"])]
)
def test_potassium_pairs_stay_major_with_a_reason_to_worry(patient):
    found = summary(case(KCL, DAILY, 30, meds=[ACE, KCL], **patient))
    assert ("interaction", "major") in found


def test_qt_pairs_stay_major_with_a_rhythm_problem():
    meds = ["quetiapine 100 mg", "citalopram 20 mg"]
    drug = ("citalopram 20 mg tablet", DAILY, 30)
    assert only(case(*drug, meds=meds)) == ("interaction", "minor")
    found = summary(case(*drug, meds=meds, conditions=["low potassium"]))
    assert ("interaction", "major") in found


def test_only_major_pairs_are_softened():
    severity = {frozenset(r.data["pair"]): r.data["severity"] for r in STORE.table("interactions")}
    softened = policy.OFTEN_INTENDED_PAIRS | policy.POTASSIUM_PAIRS | policy.QT_PAIRS
    assert {severity[p] for p in softened | policy.HEART_FAILURE_PAIRS} == {"major"}
    assert "critical" not in {severity[p] for p in policy.SOFTENED_PAIRS}


# --- The table wins over the hand-written lists ---


def test_policy_lists_do_not_repeat_the_table():
    names = [*policy.BRANDS, *policy.LOW_RISK_UNLISTED, *policy.UNRELATED_DRUG_ALLERGENS]
    assert [n for n in names if lookup_drug(n).status == "resolved"] == []
    classes = {
        c
        for r in STORE.table("drugs")
        for cs in r.data["classes_by_ingredient"].values()
        for c in cs
    }
    assert {c for named in policy.TABLE_CLASSES.values() for c in named} <= classes


def test_every_listed_name_is_read_as_its_table_row():
    for row in STORE.table("drugs"):
        for name in (row.data["name"], *row.data["brand_names"]):
            assert set(read_medicine(name).names) == set(row.ingredients), name
            assert not low_risk(name, ["lisinopril"]), name


def test_a_listed_partner_is_always_checked_against_its_rows():
    """Every critical pair is reported from its own row, whichever drug is prescribed."""
    products = {}
    for row in STORE.table("drugs"):
        if len(row.ingredients) == 1:
            products.setdefault(row.ingredients[0], row.data["name"])
    for row in STORE.table("interactions"):
        a, b = row.data["pair"]
        if row.data["severity"] != "critical" or not {a, b} <= set(products):
            continue
        for drug, med in ((a, b), (b, a)):
            findings = review(case(products[drug], DAILY, 30, meds=[products[med]])).findings
            about = [f for f in findings if {a, b} <= set(f.ingredients)]
            assert any(f.severity == "critical" for f in about), (drug, med)
            kinds = {f.type for f in about}
            assert kinds & {FindingType.INTERACTION, FindingType.DUPLICATION}
