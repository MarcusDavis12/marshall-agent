"""Regressions from the second independent review: chart shorthand, both dangerous and ordinary."""

import pytest
from test_rules import BID, DAILY, PRN, STORE, case, review, summary
from test_rules_review import (
    AMLO,
    AMOX,
    BACTRIM,
    IBU,
    II,
    IV,
    KEFLEX,
    LISIN,
    METF,
    METO,
    WARF,
    only,
)

from core.schemas import APPROVING_ACTIONS
from rules import policy
from rules.names import read_medicine

CYCLO = ("cyclobenzaprine 5 mg tablet", "Take 1 tablet three times daily for 5 days", 15)
CLOPI = ("clopidogrel 75 mg tablet", DAILY, 30)
ATORVA = ("atorvastatin 20 mg tablet", DAILY, 30)
TRAMADOL = ("tramadol 50 mg tablet", PRN + " for 5 days", 20)
OXY = ("oxycodone 5 mg tablet", PRN + " for 5 days", 20)
WOMAN = {"sex": "female", "age": 30}


def approved(c):
    result = review(c)
    return result.action in APPROVING_ACTIONS


# --- 1. Facts recorded in the wrong field ---


@pytest.mark.parametrize(
    "drug, condition",
    [
        (AMOX, "severe pcn allergy (anaphylaxis)"),
        (AMOX, "allergic to penicillin"),
        (AMOX, "penicillin hypersensitivity"),
        (AMOX, "hives on penicillin"),
        (AMOX, "allergies: sulfa, penicillin"),
        (AMOX, "allergy list: penicillin - hives"),
        (AMOX, "skin allergy to penicillin"),
        (KEFLEX, "anaphylaxis after Keflex"),
        (BACTRIM, "Rash from Septra"),
        (IBU, "aspirin-sensitive asthma"),
    ],
)
def test_an_allergy_among_the_conditions(drug, condition):
    assert only(case(*drug, conditions=[condition]))[0] == "allergy"


@pytest.mark.parametrize(
    "condition",
    [
        "allergic rhinitis",
        "seasonal allergies",
        "allergic to peanuts",
        "bee sting allergy",
        "allergy list reviewed",
        "sulfa allergy",
        "statin intolerance",
        "no known drug allergies",
        "denies penicillin allergy",
        "NKDA",
        "lactose intolerance",
    ],
)
def test_other_allergies_among_the_conditions_are_ordinary(condition):
    assert summary(case(*AMOX, conditions=[condition])) == []


@pytest.mark.parametrize(
    "condition",
    [
        "afib on warfarin",
        "penicillin allergy, takes Coumadin",
        "takes warfarin and has cough",
        "warfarin dose changed last week",
    ],
)
def test_a_medicine_among_the_conditions(condition):
    assert only(case(*BACTRIM, conditions=[condition])) == ("interaction", "critical")


def test_facts_inside_allergy_and_medicine_entries():
    pregnant = ("contraindication", "critical")
    assert only(case(*LISIN, allergies=[("latex", "is 20 weeks pregnant")], **WOMAN)) == pregnant
    meds = [("prenatal vitamin", "1 daily, 20 weeks pregnant")]
    assert only(case(*LISIN, meds=meds, **WOMAN)) == pregnant
    assert summary(case(*LISIN, meds=["prenatal vitamin"], **WOMAN)) == []
    meds = [("famotidine 20 mg", "daily; pt has complete heart block")]
    assert only(case(*METO, meds=meds))[0] == "contraindication"
    # The symptoms of a reaction are not diagnoses.
    assert summary(case(*METO, allergies=[("latex", "bradycardia")])) == []


def test_kidney_words_are_whole_words():
    assert only(case(*LISIN, rx={"notes": "Taking Pradaxa."})) == ("unverifiable", "major")


def test_a_statin_allergy_does_not_stop_an_unrelated_drug():
    assert summary(case(*AMLO, allergies=[("statins", "myalgia")])) == []


# --- 2. Pregnancy shorthand ---


@pytest.mark.parametrize(
    "condition",
    [
        "IUP 22 wks",
        "G2P1 22 wks",
        "G1P0 at 22w3d",
        "SIUP @ 20 weeks",
        "EGA 24 wks",
        "GA 28w",
        "22 wks GA",
        "G3P2002 at 30 weeks",
        "gravida 2 para 1, 22 weeks",
        "22wk G2P1, prior c-section",
        "G2P1, 22 wks, last delivery 2019",
        "G4P2 hx SAB, now 22 wks",
    ],
)
def test_obstetric_shorthand_is_a_pregnancy(condition):
    assert only(case(*LISIN, conditions=[condition], **WOMAN)) == ("contraindication", "critical")


@pytest.mark.parametrize(
    "condition",
    [
        "G2P2, postpartum 2 years",
        "G2P2",
        "6 weeks postpartum, G1P1",
        "G1P1 s/p delivery at 39 wks 2020",
        "G2P2, delivered at 38 weeks in 2021",
        "miscarriage at 10 weeks 2021",
        "gestational diabetes 2018",
        "IUD in place",
        "back pain x 6 weeks",
    ],
)
def test_past_pregnancies_and_other_weeks_are_ordinary(condition):
    assert summary(case(*LISIN, conditions=[condition], **WOMAN)) == []


# --- 3. Chart abbreviations for every condition row ---


@pytest.mark.parametrize(
    "drug, stop, fine",
    [
        (
            METO,
            "3rd degree AV block|complete AV block|2nd degree AV block|AV block (3rd degree)|CHB|"
            "Mobitz II|2:1 AV block|SSS|bradycardia HR 44|pulse: 41|bradycardia - HR in the 40s|"
            "symptomatic bradycardia|CHF exacerbation|cardiogenic shock",
            "1st degree AV block|CHF|HFrEF|STEMI 2015|HR 72|RBBB|HR 88, BP 138/82",
        ),
        (
            CYCLO,
            "STEMI|NSTEMI|CHF|HFrEF|A-fib|AF|recent heart attack|SVT|Graves disease|AV block|"
            "LBBB|EF 25%|afib, MI 2010",
            "STEMI 2010|MI in 2012|EF 60%|hypothyroidism|family history of MI",
        ),
        (
            IBU,
            "CHF|HFpEF|PUD|melena|UGIB last month|s/p triple bypass surgery last week",
            "CABG 2010|GERD|mouth ulcers",
        ),
        (
            CLOPI,
            "active GI bleed|ICH|SAH|hemorrhagic CVA|melena|hemoptysis",
            "GI bleed 2012|ischemic stroke|NSTEMI 2025",
        ),
        (LISIN, "hx angioedema|HAE|angioneurotic edema", "pedal edema"),
        (METF, "DKA|met acidosis|lactic acidosis", "DKA 2010|respiratory acidosis"),
        (TRAMADOL, "sz disorder|epileptic|grand mal seizure", "migraine"),
        (OXY, "SBO|ileus|resp failure", "SBO 2012|constipation"),
        (
            ("spironolactone 25 mg tablet", DAILY, 30),
            "K+ 5.8|high potassium|Addison's",
            "K 4.1|hypokalemia|CHF",
        ),
        (
            ("ciprofloxacin 500 mg tablet", BID + " for 7 days", 14),
            "MG|myasthenia",
            "UTI|magnesium deficiency",
        ),
        (("hydrochlorothiazide 25 mg tablet", DAILY, 30), "anuric", "edema"),
        (("furosemide 20 mg tablet", DAILY, 30), "anuric", "CHF|polyuria"),
        (
            ("levothyroxine 50 mcg tablet", DAILY, 30),
            "adrenal crisis|addisons disease",
            "adrenal adenoma|Hashimoto's",
        ),
        (
            ATORVA,
            "ESLD|cirrhosis with ascites|acute hepatic failure",
            "compensated cirrhosis|fatty liver|NSTEMI",
        ),
        (
            (
                "nitroglycerin 0.4 mg sublingual tablet",
                "Dissolve 1 tablet under the tongue every 5 minutes as needed for chest pain, "
                "up to 3 doses",
                25,
            ),
            "raised intracranial pressure|IIH|Hgb 6.2|septic shock|shock",
            "Hgb 12|HgbA1c 6.2|angina",
        ),
    ],
)
def test_condition_abbreviations(drug, stop, fine):
    rx = II if drug is OXY else IV if drug is TRAMADOL else {}
    for condition in stop.split("|"):
        found = only(case(*drug, conditions=[condition], rx=rx))
        assert found[0] == "contraindication", condition
    for condition in fine.split("|"):
        assert summary(case(*drug, conditions=[condition], rx=rx)) == [], condition


# --- 4 and 7. Written strengths and shorthand in the directions ---


@pytest.mark.parametrize(
    "directions",
    [
        "take 1/2 tab (5 mg) daily",
        "Take 2 tabs (5 mg) daily",
        "Take 1 tablet (10 mg) daily",
        "Take 5 mg (2 tablets) daily",
        "Take 1/2 of a 10 mg tablet daily",
    ],
)
def test_a_written_dose_must_equal_units_times_strength(directions):
    result = review(case("lisinopril 5 mg tablet", directions, 30))
    assert result.action not in APPROVING_ACTIONS
    assert "unverifiable" in [f.type for f in result.findings]


@pytest.mark.parametrize(
    "directions, quantity",
    [
        ("Take 1/2 tab (2.5 mg) daily", 15),
        ("Take 2 tabs (10 mg) daily", 60),
        ("Take 1/2 of a 5 mg tablet daily", 15),
        ("Take half of a 5 mg tablet daily", 15),
        ("Take 2 x 5 mg tablets daily", 60),
        ("Take 2 tablets (5 mg each) daily", 60),
        ("Take 1 tablet (5 mg total) by mouth daily", 30),
        ("1 po qd", 30),
        ("i po qd", 30),
        ("1 daily", 30),
        ("1 q day", 30),
        ("1 tab daily w/ meals", 30),
        ("1 tab daily empty stomach", 30),
        ("1 tab w/o food daily", 30),
    ],
)
def test_ordinary_shorthand_is_read(directions, quantity):
    assert summary(case("lisinopril 5 mg tablet", directions, quantity)) == []


@pytest.mark.parametrize("drug", ["metoprolol succ ER 50 mg", "metoprolol succ ER 50 mg tab"])
def test_metoprolol_salt_abbreviation(drug):
    current = ["metoprolol succinate ER 50 mg tablet"]
    assert summary(case(drug, "1 po qd", 30, meds=current)) == []


@pytest.mark.parametrize(
    "med", ["Vit B12", "Vitamin B-12 1000 mcg", "Vit D3 2000 units", "vit d 50,000 IU weekly"]
)
def test_vitamin_abbreviations_are_low_risk(med):
    assert summary(case(*LISIN, meds=[med])) == []


def test_other_vitamins_still_stop():
    assert only(case(*LISIN, meds=["vit K 100 mcg"])) == ("unverifiable", "major")


# --- 5. A second supply of a controlled drug ---

ZOLPIDEM = ("zolpidem 10 mg tablet", "Take 1 tablet at bedtime", 30)
OLD_ZOLPIDEM = ("zolpidem 5 mg tablet", "Take 1 tablet at bedtime")


@pytest.mark.parametrize(
    "drug, med, rx",
    [
        (ZOLPIDEM, OLD_ZOLPIDEM, IV),
        (ZOLPIDEM, "zolpidem 5 mg tablet", IV),
        (
            ("alprazolam 1 mg tablet", BID, 60),
            ("alprazolam 0.5 mg tablet (Dr. Smith, psychiatry)", BID),
            {**IV, "prescriber_specialty": "family medicine"},
        ),
        (
            ("oxycodone 10 mg tablet", PRN + " for 5 days", 20),
            ("oxycodone 5 mg tablet", "1 tablet every 6 hours, pain clinic"),
            {**II, "prescriber_specialty": "dentistry"},
        ),
    ],
)
def test_a_controlled_drug_is_not_assumed_to_be_replaced(drug, med, rx):
    result = review(case(*drug, meds=[med], rx=rx))
    assert result.action not in APPROVING_ACTIONS
    assert "duplication" in [f.type for f in result.findings]


def test_ordinary_strength_changes():
    small = ("alprazolam 0.5 mg tablet", BID, 60)
    assert summary(case(*small, meds=[("alprazolam 0.25 mg tablet", BID)], rx=IV)) == []
    same = {**IV, "prescriber_specialty": "psychiatry"}
    meds = [("alprazolam 0.5 mg tablet (Dr. Smith, psychiatry)", BID)]
    assert summary(case("alprazolam 1 mg tablet", BID, 60, meds=meds, rx=same)) == []
    finished = [("zolpidem 5 mg tablet", "2026-02-08", 30, 30)]
    assert summary(case(*ZOLPIDEM, meds=[OLD_ZOLPIDEM], fills=finished, rx=IV)) == []
    meds = [("lisinopril 10 mg tablet, Dr. Smith", DAILY)]
    assert summary(case("lisinopril 20 mg tablet", DAILY, 30, meds=meds)) == []


# --- 6. Brands and classes outside the table ---


@pytest.mark.parametrize(
    "drug, med, expected",
    [
        (("apixaban 5 mg tablet", BID, 60), "Xarelto 20 mg", ("duplication", "critical")),
        (WARF, "Pradaxa 150 mg", ("duplication", "critical")),
        (METO, "Tenormin 50 mg", ("duplication", "major")),
        (METO, "bisoprolol 5 mg", ("duplication", "major")),
        (ATORVA, "Livalo 2 mg", ("duplication", "major")),
        (CLOPI, "Brilinta 90 mg", ("duplication", "major")),
        (IBU, "Xarelto 20 mg", ("interaction", "major")),
    ],
)
def test_classes_outside_the_table(drug, med, expected):
    assert only(case(*drug, meds=[med])) == expected


def test_brand_names_of_the_prescribed_drug():
    assert summary(case("Flexeril 10 mg tablet", DAILY, 10)) == []
    assert only(case(*KEFLEX, allergies=[("Duricef", "anaphylaxis")])) == ("allergy", "critical")
    # Two real problems: the drug has no table row, and it repeats a class.
    both = case("Zebeta 5 mg tablet", DAILY, 30, meds=["metoprolol tartrate 50 mg tablet"])
    assert sorted(summary(both)) == [("duplication", "major"), ("unverifiable", "major")]


def test_every_brand_is_lower_case_and_not_its_own_generic():
    assert all(b == b.lower() and b != g for b, g in policy.BRANDS.items())


def test_every_name_in_the_drug_table_is_read_inside_free_text():
    for row in STORE.table("drugs"):
        aliases = row.data.get("unsourced_aliases", [])
        for name in (*row.data["brand_names"], *row.data["synonyms"], *aliases):
            assert read_medicine(f"anaphylaxis to {name} last yr").names, name


@pytest.mark.parametrize("brand", ["Amoxil", "amoxil"])
def test_a_discontinued_brand_in_a_note_is_still_an_allergy(brand):
    c = case(
        "amoxicillin 400 mg/5 mL suspension",
        "Give 7.5 mL by mouth twice daily for 10 days",
        150,
        age=4,
        weight_kg=16,
        rx={"notes": f"Mom states pt had anaphylaxis to {brand} last yr"},
    )
    assert ("allergy", "critical") in summary(c)
