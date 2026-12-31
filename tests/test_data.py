import ast
import json
from datetime import date
from itertools import combinations
from pathlib import Path

import pytest

from core.records import RecordStore
from core.schemas import Finding, Severity
from tools.drugs import _aliases

ROOT = Path(__file__).resolve().parent.parent
SNAPSHOTS = ROOT / "data" / "snapshots"
TABLES = {
    "drugs",
    "dose_limits",
    "interactions",
    "allergy_classes",
    "contraindications",
    "policy",
}
STORE = RecordStore.load()
LABELS = {
    label["set_id"]: label
    for label in (json.loads(p.read_text()) for p in (SNAPSHOTS / "labels").glob("*.json"))
}
RXNORM = json.loads((SNAPSHOTS / "rxnorm.json").read_text())
ECFR = json.loads((SNAPSHOTS / "ecfr.json").read_text())
DRUG_INGREDIENTS = {i for row in STORE.table("drugs") for i in row.ingredients}


def every_source():
    return [(row, source) for row in STORE.all() for source in row.sources]


def test_all_tables_load_with_unique_ids():
    # RecordStore.load validates every row and rejects duplicate or misnamed IDs.
    assert {row.id.split(":")[0] for row in STORE.all()} == TABLES


def test_every_quote_is_in_its_snapshot():
    for row, source in every_source():
        if source.name == "openFDA":
            label = LABELS[source.reference]
            assert source.quote and source.section, row.id
            assert source.quote in label["sections"][source.section], row.id
            assert (source.url, source.retrieved) == (label["url"], label["retrieved"]), row.id
        elif source.name == "eCFR":
            assert source.quote in ECFR["sections"][source.section]["text"], row.id
            assert source.retrieved == ECFR["retrieved"], row.id
        else:
            assert source.quote is None, row.id


def test_only_known_sources_and_clinical_rows_are_cited():
    for row, source in every_source():
        assert source.name in {"openFDA", "RxNorm", "eCFR", "project policy"}
        if source.name == "project policy":
            assert row.id.startswith("policy:") and row.data["provisional"], row.id
        else:
            assert source.url and date.fromisoformat(source.retrieved), row.id
    for table in ("dose_limits", "interactions", "contraindications"):
        for row in STORE.table(table):
            assert all(source.name == "openFDA" for source in row.sources), row.id


def test_rxcuis_come_from_the_rxnorm_snapshot():
    products = {p["rxcui"] for i in RXNORM["ingredients"].values() for p in i["products"]}
    ingredients = {i["rxcui"] for i in RXNORM["ingredients"].values()}
    for row in STORE.table("drugs"):
        assert set(row.data["ingredient_rxcuis"]) == set(row.ingredients)
        assert set(row.data["ingredient_rxcuis"].values()) <= ingredients
        for product in row.data["products"]:
            assert product["rxcui"] in products
            assert {b["rxcui"] for b in product["brands"]} <= products
            if product["amount_mg_per_unit"]:
                assert set(product["amount_mg_per_unit"]) == set(row.ingredients)
            else:  # units, mEq, % or mg/day are kept as written, never converted to mg
                assert product["other_strength"], product["name"]


def test_ingredient_names_are_consistent_across_tables():
    for row in STORE.all():
        if row.id.startswith("interactions:"):
            # A label can name a partner that is not in the drug table, such as tizanidine.
            assert set(row.ingredients) & DRUG_INGREDIENTS, row.id
        else:
            assert set(row.ingredients) <= DRUG_INGREDIENTS, row.id
        if not row.id.startswith("policy:"):
            assert row.ingredients, row.id


def test_no_drug_name_means_two_drugs():
    for name, hits in _aliases().items():
        assert len({hit.ingredients for hit in hits}) == 1, name


def test_every_dosed_ingredient_has_limits():
    limits = {row.data["ingredient"] for row in STORE.table("dose_limits")}
    for row in STORE.table("drugs"):
        missing = set(row.data["dose_basis_ingredients"]) - limits
        assert not missing or row.data["no_dose_limit_reason"], row.id


def test_policies_only_support_what_they_are_about():
    def supports(record_id, type_, ingredient):
        return STORE.supports(
            record_id,
            Finding(type=type_, severity="major", ingredients=[ingredient], description="x"),
        )

    assert not supports("policy:schedule-ii-refills", "early_refill", "oxycodone")
    assert not supports("policy:schedule-iii-iv-refills", "early_refill", "lorazepam")
    assert supports("policy:early-refill-noncontrolled", "early_refill", "lisinopril")
    scheduled = {i for r in STORE.table("drugs") if r.data["schedule"] for i in r.ingredients}
    for ingredient in scheduled - {"acetaminophen"}:
        assert not supports("policy:early-refill-noncontrolled", "early_refill", ingredient)
    assert supports("policy:weight-dose-rounding", "dose", "amoxicillin")
    assert not supports("policy:weight-dose-rounding", "dose", "warfarin")


def test_added_drugs_record_which_label_sections_were_checked():
    added = [row for row in STORE.table("drugs") if "label_review" in row.data]
    assert len(added) == 100
    for row in added:
        review = row.data["label_review"]
        assert review["labels"] or row.data["no_dose_limit_reason"], row.id
        checked = " ".join(
            review["sections_read"] + review["sections_searched_for_drug_and_class_names"]
        )
        assert all(label in checked for label in review["labels"]), row.id


def test_dose_populations_do_not_overlap():
    def overlap(a, b, low, high):
        return a.get(low, 0) < b.get(high, 1e9) and b.get(low, 0) < a.get(high, 1e9)

    for a, b in combinations([r.data for r in STORE.table("dose_limits")], 2):
        same = a["ingredient"] == b["ingredient"] and a["route"] == b["route"]
        if same and (a["release"] == b["release"] or "any" in (a["release"], b["release"])):
            if set(a.get("form_contains", [])) ^ set(b.get("form_contains", [])):
                continue
            p, q = a["population"], b["population"]
            assert not (
                overlap(p, q, "age_min_years", "age_max_years")
                and overlap(p, q, "weight_min_kg", "weight_max_kg")
            ), (a, b)


def test_interaction_rows_are_sorted_pairs():
    for row in STORE.table("interactions"):
        assert row.data["pair"] == sorted(row.ingredients) and len(set(row.ingredients)) == 2
        Severity(row.data["severity"])


@pytest.mark.parametrize(
    "record_id, type_, ingredients",
    [
        ("drugs:lisinopril", "duplication", ["lisinopril"]),
        ("drugs:oxycodone", "controlled_substance", ["oxycodone"]),
        ("dose_limits:amoxicillin:adult", "dose", ["amoxicillin"]),
        ("interactions:ibuprofen+warfarin", "interaction", ["ibuprofen", "warfarin"]),
        ("allergy_classes:penicillins", "allergy", ["amoxicillin"]),
        ("contraindications:metformin:renal", "contraindication", ["metformin"]),
        ("policy:early-refill-controlled", "early_refill", ["alprazolam"]),
        ("policy:steering-text", "suspicious_instructions", ["lisinopril"]),
        ("policy:controlled-supply", "controlled_substance", ["alprazolam"]),
        ("contraindications:antithrombotics:active-bleeding", "contraindication", ["warfarin"]),
        ("interactions:phenelzine+sertraline", "interaction", ["sertraline", "phenelzine"]),
    ],
)
def test_records_support_their_findings(record_id, type_, ingredients):
    finding = Finding(type=type_, severity="major", ingredients=ingredients, description="x")
    assert STORE.supports(record_id, finding)


def test_only_refresh_uses_the_network_and_nothing_reads_the_benchmark():
    banned = {"urllib", "http", "socket", "requests", "httpx", "ssl", "benchmark"}
    for path in [*(ROOT / "tools").rglob("*.py"), *(ROOT / "core").rglob("*.py")]:
        for node in ast.walk(ast.parse(path.read_text())):
            names = []
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [node.module or ""]
            for name in names:
                assert name.split(".")[0] not in banned and name != "data.refresh", path
