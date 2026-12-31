import socket
from datetime import date

import pytest

from core.records import RecordStore
from tools import (
    calc_days_supply,
    calc_refill_timing,
    check_dose,
    check_interactions,
    get_label_section,
    lookup_drug,
)

STORE = RecordStore.load()


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("tools must not use the network")

    monkeypatch.setattr(socket, "socket", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)


# --- lookup_drug ---


@pytest.mark.parametrize(
    "text, record_id, amounts",
    [
        (
            "Augmentin 875-125 mg tab",
            "drugs:amoxicillin-clavulanate",
            {"amoxicillin": 875, "clavulanate": 125},
        ),
        (
            "Bactrim DS",
            "drugs:sulfamethoxazole-trimethoprim",
            {"sulfamethoxazole": 800, "trimethoprim": 160},
        ),
        (
            "Norco 5-325",
            "drugs:hydrocodone-acetaminophen",
            {"hydrocodone": 5, "acetaminophen": 325},
        ),
        (
            "hydrocodone/APAP 10/325 mg tablet",
            "drugs:hydrocodone-acetaminophen",
            {"hydrocodone": 10, "acetaminophen": 325},
        ),
        (
            "lisinopril/HCTZ 20-12.5 mg",
            "drugs:lisinopril-hydrochlorothiazide",
            {"lisinopril": 20, "hydrochlorothiazide": 12.5},
        ),
        ("amoxicillin 400 mg/5 mL suspension", "drugs:amoxicillin", {"amoxicillin": 80}),
        (
            "amoxicillin-clavulanate 400-57 mg/5 mL",
            "drugs:amoxicillin-clavulanate",
            {"amoxicillin": 80, "clavulanate": 11.4},
        ),
        ("Children's Tylenol 160 mg/5 mL", "drugs:acetaminophen", {"acetaminophen": 32}),
        ("levothyroxine 50 mcg tablet", "drugs:levothyroxine", {"levothyroxine": 0.05}),
        ("valacyclovir 1 gram tablet", "drugs:valacyclovir", {"valacyclovir": 1000}),
        ("Glucophage 1,000 mg", "drugs:metformin", {"metformin": 1000}),
        (
            "Adderall 20 mg",
            "drugs:amphetamine-dextroamphetamine",
            {"amphetamine": 10, "dextroamphetamine": 10},
        ),
        (
            "clavulanate potassium 125 mg / amoxicillin 875 mg tablet",
            "drugs:amoxicillin-clavulanate",
            {"amoxicillin": 875, "clavulanate": 125},
        ),
        (
            "acetaminophen 325 mg / hydrocodone bitartrate 5 mg tablet",
            "drugs:hydrocodone-acetaminophen",
            {"hydrocodone": 5, "acetaminophen": 325},
        ),
        ("Coumadin 5 mg", "drugs:warfarin", {"warfarin": 5}),
        ("albuterol HFA 108 (90 base) mcg/act inhaler", "drugs:albuterol", {"albuterol": 0.09}),
    ],
)
def test_lookup_resolves_brands_combinations_and_abbreviations(text, record_id, amounts):
    result = lookup_drug(text)
    assert result.status == "resolved" and result.record_ids == [record_id]
    assert result.amount_mg_per_unit == pytest.approx(amounts)
    assert set(result.ingredients) == set(amounts)


def test_lookup_returns_the_branded_rxcui():
    result = lookup_drug("Augmentin 875-125 mg tab")
    assert result.product_status == "matched"
    product = next(
        p
        for p in STORE.get("drugs:amoxicillin-clavulanate").data["products"]
        if p["name"] == result.product_name
    )
    assert result.rxcui in {b["rxcui"] for b in product["brands"]}


@pytest.mark.parametrize(
    "text",
    [
        "",
        "ketorolac 10 mg",
        "Vasotec 5 mg",
        "vitamin D 1000 units",  # D2 or D3 is not stated
        "penicillin 500 mg",
        "warfarin 5 mg take with aspirin",
        "lisinopril 10 mg-mcg",
        "Zocar 20 mg",  # misspelled Zocor
        "Tylenol PM",
        "acetaminophen with codeine 300-30 mg",
        "lithium citrate 300 mg",
        "trimethoprim 100 mg",  # only the combination is in the table
        "Norco ibuprofen",
        "amoxicillin 500 mg 250 mg",
        "Lipitor DS",
    ],
)
def test_lookup_never_guesses(text):
    result = lookup_drug(text)
    assert result.status == "unresolved" and result.message
    assert result.ingredients == [] and result.rxcui is None and result.record_ids == []


def test_lookup_separates_unclear_products():
    unclear = lookup_drug("metoprolol 50 mg")
    assert unclear.product_status == "ambiguous" and unclear.release is None and unclear.notes
    assert lookup_drug("metoprolol succinate 50 mg").release == "extended"
    assert lookup_drug("metoprolol tartrate 50 mg").release == "immediate"

    either_form = lookup_drug("amoxicillin 500 mg")
    assert either_form.product_status == "ambiguous" and either_form.rxcui is None
    assert either_form.amount_mg_per_unit == {"amoxicillin": 500}

    wrong_strength = lookup_drug("amoxicillin 5000 mg capsule")
    assert wrong_strength.product_status == "not_listed" and wrong_strength.stated_mg == [5000]
    assert wrong_strength.amount_mg_per_unit == {}
    swapped = lookup_drug("amoxicillin 125 mg / clavulanate 875 mg tablet")
    assert swapped.product_status == "not_listed"
    assert lookup_drug("warfarin").product_status == "not_stated"


@pytest.mark.parametrize(
    "name",
    "acetaminophen alprazolam amlodipine amoxicillin apixaban atorvastatin clarithromycin "
    "folic_acid ibuprofen levothyroxine lisinopril meloxicam metformin methotrexate "
    "nitroglycerin oxycodone sertraline sildenafil simvastatin valacyclovir warfarin "
    "Eliquis Lipitor Norco Norvasc Valtrex Viagra Xanax Zocor".split(),
)
def test_requested_drugs_are_covered(name):
    assert lookup_drug(name.replace("_", " ")).status == "resolved"


# --- get_label_section ---


@pytest.mark.parametrize(
    "text, drug, amounts",
    [
        ("Vicodin 5-325 mg", "hydrocodone/acetaminophen", {"hydrocodone": 5, "acetaminophen": 325}),
        ("Flexeril 10 mg tablet", "cyclobenzaprine", {"cyclobenzaprine": 10}),
        ("Lortab 5/325", "hydrocodone/acetaminophen", {"hydrocodone": 5, "acetaminophen": 325}),
        ("Amoxil 500 mg capsule", "amoxicillin", {"amoxicillin": 500}),
    ],
)
def test_old_brand_names_are_marked_as_unsourced(text, drug, amounts):
    found = lookup_drug(text)
    assert (found.drug, found.amount_mg_per_unit) == (drug, amounts)
    assert any("unsourced" in note for note in found.notes)
    assert not any("unsourced" in note for note in lookup_drug(drug).notes)


def test_directions_after_the_name_are_split_only_on_request():
    text = "warfarin 5 mg take 1 tablet every evening"
    assert lookup_drug(text).status == "unresolved"
    found = lookup_drug(text, split_directions=True)
    assert found.amount_mg_per_unit == {"warfarin": 5}
    assert found.directions_text == "take 1 tablet every evening"
    # A second drug is never dropped as directions.
    assert lookup_drug("warfarin 5 mg with aspirin", split_directions=True).status == "unresolved"
    assert lookup_drug("unknownol 5 mg daily", split_directions=True).status == "unresolved"


@pytest.mark.parametrize(
    "text, drug, strength",
    [
        ("Lantus SoloStar 100 units/mL", "insulin glargine", "100 units/mL"),
        ("Humalog KwikPen U-100", "insulin lispro", "100 units/mL"),
        ("potassium chloride ER 20 mEq", "potassium chloride", "20 mEq"),
        ("diclofenac 1% gel", "diclofenac", "1 %"),
    ],
)
def test_strengths_that_are_not_a_weight(text, drug, strength):
    found = lookup_drug(text)
    assert (found.drug, found.other_strength) == (drug, strength)
    assert found.product_status == "matched" and found.amount_mg_per_unit == {}


def test_insulin_dose_is_not_read_as_a_strength():
    found = lookup_drug("insulin glargine 10 units")
    assert found.product_status == "not_stated" and found.other_strength is None and found.notes


@pytest.mark.parametrize(
    "text, amounts",
    [
        ("Advair Diskus 250/50", {"fluticasone": 0.25, "salmeterol": 0.05}),
        ("Symbicort 160/4.5", {"budesonide": 0.16, "formoterol": 0.0045}),
        ("Loestrin Fe 1/20", {"norethindrone": 1, "ethinyl estradiol": 0.02}),
        ("Sprintec 0.25-35 mg-mcg", {"norgestimate": 0.25, "ethinyl estradiol": 0.035}),
        ("metoprolol succ 50 mg", {"metoprolol": 50}),
        ("Vitamin B-12 1000 mcg", {"cyanocobalamin": 1}),
        ("CoQ-10 100 mg", {"ubidecarenone": 100}),
        ("Vitamin D3 2000 units", {"cholecalciferol": 0.05}),
        ("Trulicity 1.5 mg/0.5 mL", {"dulaglutide": 1.5}),
    ],
)
def test_strengths_of_new_forms(text, amounts):
    assert lookup_drug(text).amount_mg_per_unit == pytest.approx(amounts)


@pytest.mark.parametrize(
    "args, form, status",
    [
        (("fluticasone", 0.2, 1, 40), "Metered Dose Nasal Spray", "within_range"),
        (("fluticasone", 0.4, 1, 40), "Metered Dose Nasal Spray", "over_maximum"),
        (("tiotropium", 0.018, 1, 60), "Inhalation Powder", "within_range"),
        (("tiotropium", 0.018, 1, 60), "Inhalation Spray", "over_maximum"),
        (("tiotropium", 0.018, 1, 60), None, "cannot_check"),
        (("semaglutide", 1, 1 / 7, 50), "Pen Injector", "within_range"),
        (("semaglutide", 1, 1, 50), "Pen Injector", "over_maximum"),
        (("estradiol", 0.05, 1, 50), "Transdermal System", "cannot_check"),
        (("alendronate", 70, 1 / 7, 70), None, "within_range"),
        (("alendronate", 70, 1, 70), None, "over_maximum"),
        (("insulin glargine", 1, 1, 50), "Pen Injector", "cannot_check"),
    ],
)
def test_product_form_decides_the_route(args, form, status):
    assert check_dose(*args, form=form).status == status


def test_label_of_estradiol_is_not_a_contraceptive():
    labels = get_label_section("estradiol", "contraindications").labels
    assert [label.label for label in labels] == ["estradiol"]
    assert get_label_section("valproate", "boxed_warning").status == "found"


def test_label_section():
    found = get_label_section("warfarin", "drug_interactions")
    assert found.status == "found" and found.labels[0].text
    assert "interactions:ibuprofen+warfarin" in found.record_ids
    assert get_label_section("warfarin", "nonsense").status == "section_not_in_label"
    assert get_label_section("ketorolac", "warnings").status == "no_label"
    assert get_label_section("", "warnings").status == "no_label"


# --- check_interactions ---


def test_interactions_found_in_either_order():
    for a, b in (("warfarin", "ibuprofen"), ("ibuprofen", "warfarin")):
        result = check_interactions([a], [b])
        assert result.status == "interaction_found"
        assert result.record_ids == ["interactions:ibuprofen+warfarin"]


def test_most_severe_interaction_comes_first():
    result = check_interactions(["warfarin"], ["ibuprofen", "metronidazole"])
    assert [i.severity for i in result.interactions] == ["critical", "major"]


def test_no_interaction_carries_a_caveat():
    result = check_interactions(["amoxicillin"], ["lisinopril"])
    assert result.status == "none_found" and "does not mean" in result.caveat


def test_interactions_that_could_not_be_checked():
    unknown = check_interactions(["amoxicillin"], ["ginkgo"])
    assert unknown.status == "could_not_check" and unknown.not_covered == ["ginkgo"]
    partly = check_interactions(["warfarin"], ["ibuprofen", "ginkgo"])
    assert partly.status == "interaction_found" and partly.not_covered == ["ginkgo"]
    assert check_interactions([], ["warfarin"]).status == "could_not_check"
    assert check_interactions(["ginkgo"], []).status == "could_not_check"
    assert check_interactions(["warfarin"], []).status == "nothing_to_compare"


# --- check_dose ---


def test_usual_dose_is_within_range():
    result = check_dose("amoxicillin", 500, 3, age=34)
    assert result.status == "within_range" and result.record_ids == [
        "dose_limits:amoxicillin:adult"
    ]
    assert result.unchecked  # kidney function was not recorded


@pytest.mark.parametrize(
    "ingredient, dose, per_day, age, weight",
    [
        ("lisinopril", 400, 1, 50, None),
        ("levothyroxine", 3, 1, 50, None),
        ("amoxicillin", 8000, 2, 4, 18),
        ("acetaminophen", 1600, 4, 3, 14),
    ],
)
def test_tenfold_error_is_obvious(ingredient, dose, per_day, age, weight):
    result = check_dose(ingredient, dose, per_day, age, weight)
    assert result.status == "over_maximum" and result.ratio_to_max >= 5
    assert result.record_ids and result.exceeded


def test_tenfold_error_is_ten_times_the_ratio():
    right = check_dose("amlodipine", 10, 1, age=50)
    wrong = check_dose("amlodipine", 100, 1, age=50)
    assert (right.status, right.ratio_to_max) == ("within_range", 1)
    assert (wrong.status, wrong.ratio_to_max) == ("over_maximum", 10)


def test_daily_methotrexate_is_over_the_weekly_limit():
    assert check_dose("methotrexate", 10, 1 / 7, age=60).status == "within_range"
    daily = check_dose("methotrexate", 10, 1, age=60)
    assert daily.status == "over_maximum" and daily.exceeded == ["frequency"]


def test_pediatric_limits_use_weight():
    assert check_dose("amoxicillin", 400, 2, 4, 18).status == "within_range"
    high = check_dose("amoxicillin", 800, 2, 4, 18)  # 89 mg/kg/day
    assert high.status == "within_range" and high.above_usual_range
    assert check_dose("amoxicillin", 800, 2, 4, 12).status == "over_maximum"
    # 105% of a weight-based limit is inside the rounding tolerance, which is then cited.
    rounded = check_dose("amoxicillin", 47.25 * 10, 2, 1, 10)
    assert rounded.status == "within_range" and rounded.ratio_to_max == pytest.approx(1.05)
    assert "policy:weight-dose-rounding" in rounded.record_ids


def test_kidney_function_changes_the_result():
    assert check_dose("gabapentin", 600, 3, 70, crcl_ml_min=90).status == "within_range"
    assert check_dose("gabapentin", 600, 3, 70, crcl_ml_min=40).status == "over_maximum"
    assert check_dose("metformin", 500, 2, 60, crcl_ml_min=25).status == "not_recommended"
    halved = check_dose("fluconazole", 400, 1, 50, crcl_ml_min=30)
    assert halved.status == "over_maximum" and halved.ratio_to_max == 2


def test_dose_under_the_minimum():
    result = check_dose("amoxicillin", 50, 3, age=34)
    assert result.status == "under_minimum" and result.min_daily_mg == 750


def test_metoprolol_limits_depend_on_the_release():
    er = check_dose("metoprolol", 50, 2, 60, form="Extended Release Oral Tablet")
    assert er.status == "over_maximum" and er.exceeded == ["frequency"]
    assert check_dose("metoprolol", 50, 2, 60, form="Oral Tablet").status == "within_range"


@pytest.mark.parametrize(
    "reason, args, extra",
    [
        ("ingredient_not_in_table", ("clavulanate", 125, 2, 40), {}),
        ("invalid_input", ("amoxicillin", 0, 3, 40), {}),
        ("invalid_input", ("amoxicillin", 500, float("nan"), 40), {}),
        ("invalid_input", ("amoxicillin", 500, 3, 4, 0), {}),
        ("route_or_form_not_covered", ("warfarin", 5, 1, 40), {"route": "intravenous"}),
        ("route_or_form_not_covered", ("albuterol", 2, 3, 40), {"route": "oral"}),
        ("route_or_form_not_covered", ("metformin", 500, 1, 40), {"form": "Extended Release"}),
        ("age_not_covered", ("acetaminophen", 80, 4, 1), {}),
        ("missing_age", ("amoxicillin", 250, 2, None), {}),
        ("missing_weight", ("amoxicillin", 400, 2, 4), {}),
        ("missing_weight", ("omeprazole", 20, 1, 5), {}),
        ("weight_not_covered", ("lithium", 300, 2, 8, 15), {}),
        ("weight_not_covered", ("acetaminophen", 160, 4, 2, 8), {}),
        ("no_labeled_maximum", ("oxycodone", 30, 6, 50), {}),
    ],
)
def test_dose_that_cannot_be_checked(reason, args, extra):
    result = check_dose(*args, **extra)
    assert (result.status, result.reason) == ("cannot_check", reason)
    assert result.message


def test_missing_weight_does_not_hide_an_impossible_dose():
    result = check_dose("amoxicillin", 8000, 2, age=4)
    assert result.status == "over_maximum" and "weight not recorded" in result.unchecked


# --- days supply and refills ---


def test_days_supply():
    assert calc_days_supply(30, 1, 3).days_supply == 10
    assert calc_days_supply(100, 7.5, 2).days_supply == 6
    for bad in ((0, 1, 3), (30, None, 3), (30, 1, 0), (float("inf"), 1, 1)):
        result = calc_days_supply(*bad)
        assert result.status == "cannot_calculate" and result.days_supply is None


def test_refill_timing():
    filled = date(2026, 1, 1)
    early = calc_refill_timing(filled, 30, date(2026, 1, 11), scheduled=True)
    assert (early.status, early.days_early) == ("too_early", 20)
    assert early.record_ids == ["policy:early-refill-controlled"]

    day_25 = date(2026, 1, 26)
    assert calc_refill_timing(filled, 30, day_25, scheduled=True).status == "too_early"
    assert calc_refill_timing(filled, 30, day_25, scheduled=False).status == "allowed"
    late = calc_refill_timing(filled, 30, date(2026, 3, 1), scheduled=False)
    assert (late.status, late.days_early) == ("allowed", 0)


@pytest.mark.parametrize(
    "args",
    [
        (None, 30, date(2026, 1, 11), True),
        (date(2026, 1, 1), None, date(2026, 1, 11), True),
        (date(2026, 1, 1), 0, date(2026, 1, 11), True),
        (date(2026, 1, 1), 30, date(2026, 1, 11), None),
        (date(2026, 2, 1), 30, date(2026, 1, 11), True),
    ],
)
def test_refill_timing_that_cannot_be_calculated(args):
    result = calc_refill_timing(*args)
    assert result.status == "cannot_calculate" and result.days_early is None


def test_every_result_cites_real_records():
    results = [
        lookup_drug("Norco 5-325"),
        check_dose("amoxicillin", 400, 2, 4, 18),
        check_interactions(["sildenafil"], ["nitroglycerin"]),
        get_label_section("metformin", "contraindications"),
        calc_refill_timing(date(2026, 1, 1), 30, date(2026, 1, 5), False),
    ]
    for result in results:
        assert result.record_ids and all(STORE.get(i) for i in result.record_ids)


def test_every_drug_ingredient_has_a_saved_label():
    for row in STORE.table("drugs"):
        if row.data.get("label_review", {}).get("labels") == []:
            continue  # supplements without a label
        for ingredient in row.ingredients:
            assert get_label_section(ingredient, "warnings").status != "no_label", ingredient
