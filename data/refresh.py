"""Download trimmed, dated snapshots of RxNorm, openFDA drug labels and DEA refill rules.

    uv run python -m data.refresh              # everything
    uv run python -m data.refresh ibuprofen_rx # only the named labels, "rxnorm" or "ecfr"

This is the only code in the project that uses the network. The tables in data/tables/ quote
these snapshots, and tests check every quote, so after a refresh run the tests: a failure means
a label changed and the affected rows need another look.

Downloaded text is untrusted data. It is stored and quoted, never executed or followed.
Label set IDs are pinned below so a refresh gets a newer version of the same label, never a
different manufacturer's.
"""

import gzip
import html
import json
import re
import ssl
import sys
import time
import urllib.parse
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

SNAPSHOTS_DIR = Path(__file__).resolve().parent / "snapshots"
HEADERS = {"User-Agent": "label-snapshot/1.0", "Accept-Encoding": "gzip"}
SECONDS_BETWEEN_REQUESTS = 0.4
RXNAV = "https://rxnav.nlm.nih.gov/REST"
OPENFDA = "https://api.fda.gov/drug/label.json"
ECFR = "https://www.ecfr.gov/api/versioner/v1"

# openFDA fields kept. Everything else (clinical studies, package images...) is dropped.
SECTIONS = (
    "boxed_warning",
    "indications_and_usage",
    "dosage_and_administration",
    "dosage_forms_and_strengths",
    "contraindications",
    "warnings",
    "warnings_and_cautions",
    "precautions",
    "drug_interactions",
    "pregnancy",
    "pediatric_use",
    "controlled_substance",
    "drug_abuse_and_dependence",
    # Over-the-counter "Drug Facts" headings.
    "active_ingredient",
    "do_not_use",
    "ask_doctor",
    "ask_doctor_or_pharmacist",
    "when_using",
    "stop_use",
    "pregnancy_or_breast_feeding",
)

# Snapshot name -> DailyMed/openFDA set ID.
LABELS = {
    "acetaminophen_childrens": "46ddbfde-54ab-4373-b832-b9c0620b1e9d",
    "acetaminophen_otc": "103d109d-f520-409c-8da2-eb6b0fbec891",
    "albuterol": "fd0389e0-3713-42e0-8ef2-3bb97676fded",
    "alprazolam": "bb5cf72e-3a41-41a8-9a38-80f974eca33f",
    "amlodipine": "7367289c-b0b0-466a-83e2-558e2985c29f",
    "amoxicillin": "13bd4214-9b7f-425b-af5f-fc1ddc678230",
    "amoxicillin_clavulanate": "04a31a42-d79e-bbb4-e063-6394a90a63ee",
    "amoxicillin_clavulanate_es": "59979859-8c9b-4173-a5e3-2e6312fd9d79",
    "amphetamine_dextroamphetamine": "f22635fe-821d-4cde-aa12-419f8b53db81",
    "apixaban": "e9481622-7cc6-418a-acb6-c5450daae9b0",
    "aspirin_otc": "ba106b20-32ac-df90-e053-2995a90adaef",
    "atorvastatin": "a60cc18b-0631-4cf0-b021-9f52224ece65",
    "azithromycin": "db52b91e-79f7-4cc1-9564-f2eee8e31c45",
    "cephalexin": "8e28f049-6110-4473-830f-c494191a7197",
    "ciprofloxacin": "888dc7f9-ad9c-4c00-8d50-8ddfd9bd27c0",
    "clarithromycin": "4d42821d-ce7a-7d64-e063-6294a90a0875",
    "clopidogrel": "de8b0b67-eb25-4684-83b5-7ad785314227",
    "cyclobenzaprine": "17a212c9-1708-48e2-b755-3a75e92cbb59",
    "digoxin": "d91e3646-4c63-4512-ab22-db39c085c4dc",
    "doxycycline": "2b402587-8ecc-4fea-83ad-8071345b6356",
    "escitalopram": "13bb8267-1cab-43e5-acae-55a4d957630a",
    "fluconazole": "f694c617-3383-416c-91b6-b94fda371204",
    "folic_acid": "0baa10dd-6d1d-4946-8236-566451132da3",
    "furosemide": "2c9b4d8f-0770-482d-a9e6-9c616a440b1a",
    "gabapentin": "97935fd9-1d4a-43b6-a5d9-de994591187b",
    "hydrochlorothiazide": "babb1b20-fe82-40ba-8e7a-0c56fe433b4a",
    "hydrocodone_acetaminophen": "136bbd47-7a54-493f-9158-a84d39221d6c",
    "ibuprofen_childrens": "9e1cdef7-921f-4163-869c-6c062e31c5bb",
    "ibuprofen_rx": "39f2664f-6c0a-4726-85d7-4227530d4a49",
    "levothyroxine": "1e11ad30-1041-4520-10b0-8f9d30d30fcc",
    "lisinopril": "838c2d78-d2d8-4981-9ec9-e50ef9e1a5d8",
    "lisinopril_hydrochlorothiazide": "515f735c-5dba-43d9-8a58-97a319cafd56",
    "lithium": "b839ff4b-f62d-41ab-a823-550a756d58ec",
    "losartan": "9949448f-c3b9-44ee-94ed-c1aca8c90f39",
    "meloxicam": "b603255e-1fcf-42ec-ab62-9aa321cb7ac6",
    "metformin": "4ac6d01a-af26-44e7-ae2e-3618de0080aa",
    "methotrexate": "9b34b1d8-d125-41a2-9f6f-3fab67b573bd",
    "metoprolol_succinate": "58441cd3-6043-4bb8-adab-1b32a203bfb2",
    "metoprolol_tartrate": "3ecff825-34ea-4535-b935-627bf2c13d93",
    "metronidazole": "7a235c58-49af-48c2-86c9-d3a876148e6b",
    "montelukast": "482dcc92-b47f-4ea6-854a-f5ac2aea7842",
    "naproxen": "c1cb9bb9-fbae-5e5c-e053-2995a90a0d21",
    "nitrofurantoin": "8f270a9f-12a1-44d4-bc7e-873613555801",
    "nitrofurantoin_macrocrystals": "cfa20cfd-478f-48c6-9b59-3c425abd766a",
    "nitroglycerin": "c555f8de-477f-0225-98a2-baf8945bbd63",
    "omeprazole": "4b1a6f05-ae3e-4f29-bc2d-8e9f51e5fe3e",
    "oxycodone": "5a8157d3-ba20-4abf-b0d4-6ad141b31d63",
    "oxycodone_acetaminophen": "4dd36cf5-8f73-404a-8b1d-3bd53bd90c25",
    "prednisolone": "d1f937e7-fed5-4079-bd52-5d930b34ae9f",
    "prednisone": "fec09050-5ac2-451b-a2b9-5a21b2def212",
    "sertraline": "fda754f6-d0f3-4dce-a17a-927d64f912f7",
    "sildenafil": "d905dc8d-917f-4ea3-a4ee-a1ecf6967d4e",
    "simvastatin": "8f55d5de-5a4f-4a39-8c84-c53976dd6af9",
    "spironolactone": "0fed2822-3a03-4b64-9857-c682fcd462bc",
    "sulfamethoxazole_trimethoprim": "f0e73842-6002-43c2-97fc-0cadc1bf6346",
    "tramadol": "e5005d9e-91cb-4ff8-bcf2-b5ee70cf4f3f",
    "valacyclovir": "f8e0d8f8-cb73-4206-a484-88f5c4fbd719",
    "warfarin": "0cbce382-9c88-4f58-ae0f-532a841e8f95",
    "zolpidem": "747949c5-2c91-4909-8a07-71b6826f8e97",
}

# RxNorm ingredient names to look up. Multi-ingredient products are found through these.
INGREDIENTS = (
    "acetaminophen",
    "albuterol",
    "alprazolam",
    "amlodipine",
    "amoxicillin",
    "amphetamine",
    "apixaban",
    "aspirin",
    "atorvastatin",
    "azithromycin",
    "cephalexin",
    "ciprofloxacin",
    "clarithromycin",
    "clavulanate",
    "clopidogrel",
    "cyclobenzaprine",
    "dextroamphetamine",
    "digoxin",
    "doxycycline",
    "escitalopram",
    "fluconazole",
    "folic acid",
    "furosemide",
    "gabapentin",
    "hydrochlorothiazide",
    "hydrocodone",
    "ibuprofen",
    "levothyroxine",
    "lisinopril",
    "lithium carbonate",
    "losartan",
    "meloxicam",
    "metformin",
    "methotrexate",
    "metoprolol",
    "metronidazole",
    "montelukast",
    "naproxen",
    "nitrofurantoin",
    "nitroglycerin",
    "omeprazole",
    "oxycodone",
    "prednisolone",
    "prednisone",
    "sertraline",
    "sildenafil",
    "simvastatin",
    "spironolactone",
    "sulfamethoxazole",
    "tramadol",
    "trimethoprim",
    "valacyclovir",
    "warfarin",
    "zolpidem",
)

# Brands still used at the counter that RxNorm's "prescribable" subset leaves out.
EXTRA_BRANDS = {
    "azithromycin": ("Zithromax",),
    "cephalexin": ("Keflex",),
    "warfarin": ("Coumadin",),
}

# Classes whose full membership is needed to recognize an allergy to a drug outside our tables.
ALLERGY_CLASSES = {
    "N0000175497": "Penicillin-class Antibacterial",
    "N0000175488": "Cephalosporin Antibacterial",
    "N0000175504": "Sulfonamide Antimicrobial",
    "N0000175722": "Nonsteroidal Anti-inflammatory Drug",
    "N0000175690": "Opioid Agonist",
    "N0000175935": "Macrolide Antimicrobial",
    "N0000193223": "Fluoroquinolone Antibacterial",
    "N0000175882": "Tetracycline-class Drug",
    "N0000175562": "Angiotensin Converting Enzyme Inhibitor",
    "N0000175694": "Benzodiazepine",
    "N0000175435": "Nitroimidazole Antimicrobial",
}

# Title 21 CFR sections on refilling controlled substances.
CFR_SECTIONS = ("1306.12", "1306.22")


def _tls_context() -> ssl.SSLContext:
    """Verified TLS. Some Python builds ship no CA list, so fall back to the system file."""
    context = ssl.create_default_context()
    system_ca = Path("/etc/ssl/cert.pem")
    if not context.get_ca_certs() and system_ca.exists():
        context.load_verify_locations(system_ca)
    return context


def fetch(url: str, params: dict[str, str] | None = None) -> bytes:
    if params:
        url = f"{url}?{urllib.parse.urlencode(params)}"
    request = urllib.request.Request(url, headers=HEADERS)
    time.sleep(SECONDS_BETWEEN_REQUESTS)
    with urllib.request.urlopen(request, timeout=60, context=_tls_context()) as response:
        body = response.read()
        return gzip.decompress(body) if response.headers["Content-Encoding"] == "gzip" else body


def fetch_json(url: str, params: dict[str, str] | None = None) -> Any:
    return json.loads(fetch(url, params))


def fetch_label(set_id: str, retrieved: str) -> dict[str, Any]:
    label = fetch_json(OPENFDA, {"search": f'set_id:"{set_id}"', "limit": "1"})["results"][0]
    if label["set_id"] != set_id:
        raise ValueError(f"asked for {set_id}, got {label['set_id']}")
    openfda = label.get("openfda", {})
    return {
        "set_id": set_id,
        "url": f"https://dailymed.nlm.nih.gov/dailymed/drugInfo.cfm?setid={set_id}",
        "retrieved": retrieved,
        "effective_time": label.get("effective_time"),
        "version": label.get("version"),
        "brand_name": openfda.get("brand_name", []),
        "generic_name": openfda.get("generic_name", []),
        "manufacturer_name": openfda.get("manufacturer_name", []),
        "route": openfda.get("route", []),
        "product_type": openfda.get("product_type", []),
        # Whitespace is collapsed so quotes can be matched exactly.
        "sections": {
            name: " ".join(" ".join(label[name]).split()) for name in SECTIONS if name in label
        },
    }


def _concepts(group: dict[str, Any]) -> list[dict[str, str]]:
    return [
        {"rxcui": c["rxcui"], "name": c["name"], "synonym": c["synonym"], "tty": c["tty"]}
        for concepts in group.get("conceptGroup", [])
        for c in concepts.get("conceptProperties", [])
    ]


def fetch_rxnorm(retrieved: str) -> dict[str, Any]:
    """Currently prescribable products, plus established pharmacologic classes, per ingredient."""
    ingredients = {}
    for name in INGREDIENTS:
        ids = fetch_json(f"{RXNAV}/rxcui.json", {"name": name, "search": "0"})["idGroup"]
        rxcui = ids["rxnormId"][0]
        related = fetch_json(f"{RXNAV}/Prescribe/rxcui/{rxcui}/related.json", {"tty": "SCD SBD"})
        products = _concepts(related["relatedGroup"])
        for brand in EXTRA_BRANDS.get(name, ()):
            group = fetch_json(f"{RXNAV}/drugs.json", {"name": brand})["drugGroup"]
            products += _concepts(group)
        classes = fetch_json(
            f"{RXNAV}/rxclass/class/byRxcui.json", {"rxcui": rxcui, "relaSource": "DAILYMED"}
        )
        epc = {
            row["rxclassMinConceptItem"]["classId"]: row["rxclassMinConceptItem"]["className"]
            for row in classes.get("rxclassDrugInfoList", {}).get("rxclassDrugInfo", [])
            if row["rela"] == "has_epc"
        }
        ingredients[name] = {
            "rxcui": rxcui,
            "url": f"https://mor.nlm.nih.gov/RxNav/search?searchBy=RXCUI&searchTerm={rxcui}",
            "epc": [{"class_id": k, "name": v} for k, v in sorted(epc.items())],
            "products": sorted(
                {p["rxcui"]: p for p in products}.values(), key=lambda p: int(p["rxcui"])
            ),
        }
        print(f"rxnorm {name}: {len(products)} products, {list(epc.values())}")
    class_members = {}
    for class_id, name in ALLERGY_CLASSES.items():
        group = fetch_json(
            f"{RXNAV}/rxclass/classMembers.json",
            {"classId": class_id, "relaSource": "DAILYMED", "rela": "has_epc"},
        )["drugMemberGroup"]
        members = {m["minConcept"]["name"]: m["minConcept"]["rxcui"] for m in group["drugMember"]}
        class_members[class_id] = {
            "name": name,
            "url": f"https://mor.nlm.nih.gov/RxClass/search?query={class_id}",
            "members": members,
        }
        print(f"class {name}: {', '.join(sorted(members))}")
    return {
        "retrieved": retrieved,
        "rxnorm_version": fetch_json(f"{RXNAV}/version.json")["version"],
        "ingredients": ingredients,
        "class_members": class_members,
    }


def fetch_cfr(retrieved: str) -> dict[str, Any]:
    """Text of the refill rules, as current on the latest date eCFR has published."""
    titles = fetch_json(f"{ECFR}/titles.json")["titles"]
    as_of = next(t["up_to_date_as_of"] for t in titles if t["number"] == 21)
    sections = {}
    for section in CFR_SECTIONS:
        xml = fetch(f"{ECFR}/full/{as_of}/title-21.xml", {"section": section}).decode()
        text = html.unescape(re.sub(r"<[^>]+>", " ", xml))
        sections[section] = {
            "url": f"https://www.ecfr.gov/current/title-21/section-{section}",
            "text": " ".join(text.split()),
        }
    return {"retrieved": retrieved, "as_of": as_of, "sections": sections}


def _write(path: Path, content: Any) -> None:
    path.write_text(json.dumps(content, indent=1, ensure_ascii=False, sort_keys=True) + "\n")


def main(names: list[str]) -> None:
    retrieved = datetime.now(UTC).date().isoformat()
    unknown = set(names) - set(LABELS) - {"rxnorm", "ecfr"}
    if unknown:
        raise SystemExit(f"unknown snapshot names: {sorted(unknown)}")
    (SNAPSHOTS_DIR / "labels").mkdir(parents=True, exist_ok=True)
    for name, set_id in LABELS.items():
        if names and name not in names:
            continue
        label = fetch_label(set_id, retrieved)
        _write(SNAPSHOTS_DIR / "labels" / f"{name}.json", label)
        size = sum(map(len, label["sections"].values()))
        print(f"label {name}: {size // 1000} kB, effective {label['effective_time']}")
    if not names or "rxnorm" in names:
        _write(SNAPSHOTS_DIR / "rxnorm.json", fetch_rxnorm(retrieved))
    if not names or "ecfr" in names:
        _write(SNAPSHOTS_DIR / "ecfr.json", fetch_cfr(retrieved))


if __name__ == "__main__":
    main(sys.argv[1:])
