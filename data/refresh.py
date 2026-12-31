"""Download trimmed, dated snapshots of RxNorm, openFDA drug labels and DEA refill rules.

    uv run python -m data.refresh              # everything
    uv run python -m data.refresh ibuprofen_rx # named labels, "rxnorm", "rxclass" or "ecfr"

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
    "acyclovir": "0910335b-6796-459f-b97e-d7ef5439a060",
    "albuterol": "fd0389e0-3713-42e0-8ef2-3bb97676fded",
    "alendronate": "14e931fd-2c5f-4d90-b7db-5980706f4a56",
    "allopurinol": "30ad5ba2-1cef-4933-b104-0597f6a2aaa2",
    "alprazolam": "bb5cf72e-3a41-41a8-9a38-80f974eca33f",
    "amitriptyline": "705a2bae-031d-4218-82fe-4346542c0baa",
    "amlodipine": "7367289c-b0b0-466a-83e2-558e2985c29f",
    "amoxicillin": "13bd4214-9b7f-425b-af5f-fc1ddc678230",
    "amoxicillin_clavulanate": "04a31a42-d79e-bbb4-e063-6394a90a63ee",
    "amoxicillin_clavulanate_es": "59979859-8c9b-4173-a5e3-2e6312fd9d79",
    "amphetamine_dextroamphetamine": "f22635fe-821d-4cde-aa12-419f8b53db81",
    "apixaban": "e9481622-7cc6-418a-acb6-c5450daae9b0",
    "aripiprazole": "c040bd1d-45b7-49f2-93ea-aed7220b30ac",
    "aspirin_otc": "ba106b20-32ac-df90-e053-2995a90adaef",
    "atenolol": "6e850b1e-28a4-4ff8-8ed7-bb0b29faa28a",
    "atorvastatin": "a60cc18b-0631-4cf0-b021-9f52224ece65",
    "azithromycin": "db52b91e-79f7-4cc1-9564-f2eee8e31c45",
    "baclofen": "04dac0f6-cc6c-4959-9bca-a6e4a99690f3",
    "benazepril": "2abb091b-a53e-46b0-9b84-e5ee8f2bdd8e",
    "benzonatate": "0ca22f92-9750-4eb4-8cdb-ebd3b12691cc",
    "budesonide_formoterol": "dc529fc4-bddb-4673-8202-dc401f86166f",
    "bupropion_sr": "cbc8c074-f080-4489-a5ae-207b5fadeba3",
    "bupropion_xl": "a435da9d-f6e8-4ddc-897d-8cd2bf777b21",
    "buspirone": "07a789a9-c9e8-4737-a56d-7d5405fe8100",
    "calcium_carbonate_otc": "036ef1ed-32ef-46b8-8817-b3f63a014280",
    "carvedilol": "07c619c6-4a0c-445e-94fa-664a54f68a39",
    "cefdinir": "18888955-4db3-4d0d-939f-eaaa5f2e0dc4",
    "cefuroxime": "3744f28c-c7e1-259c-e063-6294a90a10ed",
    "celecoxib": "2d6675e4-5859-4be2-8037-a20ce9f707aa",
    "cephalexin": "8e28f049-6110-4473-830f-c494191a7197",
    "cetirizine_otc": "0face45c-af24-3559-e063-6294a90abde5",
    "chlorthalidone": "15dd224a-87ad-48dc-80b1-e8382a452c4c",
    "ciprofloxacin": "888dc7f9-ad9c-4c00-8d50-8ddfd9bd27c0",
    "citalopram": "4259d9b1-de34-43a4-85a8-41dd214e9177",
    "clarithromycin": "4d42821d-ce7a-7d64-e063-6294a90a0875",
    "clindamycin": "1dbd8448-c1e5-46df-8060-50ef82380445",
    "clonazepam": "cfa0d79a-843c-4b88-95a1-e9511d649ca1",
    "clonidine": "0bde4636-7f34-467e-b9b9-8d281145177d",
    "clopidogrel": "de8b0b67-eb25-4684-83b5-7ad785314227",
    "colchicine": "2cd5298e-43c6-a8dc-4467-9a3e1ade9307",
    "cyclobenzaprine": "17a212c9-1708-48e2-b755-3a75e92cbb59",
    "dapagliflozin": "72ad22ae-efe6-4cd6-a302-98aaee423d69",
    "diazepam": "260e2041-2bb3-482f-850e-b5d47a7bdbe6",
    "diclofenac": "1a237198-ca24-4159-b570-b5a23c8e91b0",
    "diclofenac_dr": "0e5c6669-390f-4c32-b9b8-13ed3c517462",
    "diclofenac_gel_otc": "30a94282-0892-442a-aa10-6525cbd4fe88",
    "digoxin": "d91e3646-4c63-4512-ab22-db39c085c4dc",
    "diltiazem": "f3e7ecef-f360-4987-a4f5-933214130ab2",
    "diltiazem_er": "c567fe7e-887e-4291-a0d1-2dd3f25cbf25",
    "diphenhydramine_otc": "224ba2a3-1a93-29c8-e063-6394a90a9bef",
    "divalproex": "08a65cf4-7749-4ceb-6895-8f4805e2b01f",
    "divalproex_er": "0dc024ce-efc8-4690-7cb5-639c728fccac",
    "docusate_otc": "098d2377-0019-45fe-b995-700b1b1241c4",
    "donepezil": "98e451e1-e4d7-4439-a675-c5457ba20975",
    "doxycycline": "2b402587-8ecc-4fea-83ad-8071345b6356",
    "drospirenone_ethinyl_estradiol": "065f33e4-b587-4e66-b896-ca9ab7b7c876",
    "dulaglutide": "463050bd-2b1c-40f5-b3c3-0a04bb433309",
    "duloxetine": "3adfceb3-5f89-4bcf-b874-e3cb572a98b6",
    "empagliflozin": "faf3dd6a-9cd0-39c2-0d2e-232cb3f67565",
    "ergocalciferol": "4ae38744-020d-4c37-a6f1-88f55c2f1047",
    "escitalopram": "13bb8267-1cab-43e5-acae-55a4d957630a",
    "esomeprazole": "f4853677-1622-4037-688b-fdf533a11d96",
    "estradiol": "3fe899db-a8cd-4a31-88fb-1129be96b4d9",
    "ezetimibe": "174e45e0-45bb-48b7-9e60-8f6cfc1d22bb",
    "famotidine": "044a510f-33df-4484-8f07-d821f52b9376",
    "fenofibrate": "3a69e15a-eda6-4a6e-8934-6881e4370521",
    "ferrous_sulfate_otc": "5514d582-19b5-4f1e-b794-f790afb8211c",
    "finasteride": "6f988153-fc74-4ca4-b29a-111f750c4a4b",
    "fluconazole": "f694c617-3383-416c-91b6-b94fda371204",
    "fluoxetine": "c88f33ed-6dfb-4c5e-bc01-d8e36dd97299",
    "fluticasone_inhaled": "27a9b531-f0fd-44ee-b197-ac4b7d64b30c",
    "fluticasone_nasal": "0d9a521b-8314-437c-8c9f-f6188f1134fe",
    "fluticasone_salmeterol": "4eeb5f6a-593f-4a9e-9692-adefa2caf8fc",
    "folic_acid": "0baa10dd-6d1d-4946-8236-566451132da3",
    "furosemide": "2c9b4d8f-0770-482d-a9e6-9c616a440b1a",
    "gabapentin": "97935fd9-1d4a-43b6-a5d9-de994591187b",
    "glimepiride": "07ad4366-4b21-f633-49f3-c2b35f88168d",
    "glipizide": "00729e82-150a-464a-abe7-a3319721fbdb",
    "glipizide_er": "eed99b60-d043-4249-9b2a-f05e46fb588d",
    "hydralazine": "0c7f9bd0-6c0a-4521-b77a-3582faa96874",
    "hydrochlorothiazide": "babb1b20-fe82-40ba-8e7a-0c56fe433b4a",
    "hydrocodone_acetaminophen": "136bbd47-7a54-493f-9158-a84d39221d6c",
    "hydroxychloroquine": "34496b43-05a2-45fb-a769-52b12e099341",
    "hydroxyzine": "083e3545-8fa9-418c-ad42-5b2186c26816",
    "ibuprofen_childrens": "9e1cdef7-921f-4163-869c-6c062e31c5bb",
    "ibuprofen_rx": "39f2664f-6c0a-4726-85d7-4227530d4a49",
    "insulin_glargine": "d5e07a0c-7e14-4756-9152-9fea485d654a",
    "insulin_lispro": "c8ecbd7a-0e22-4fc7-a503-faa58c1b6f3f",
    "isosorbide_mononitrate": "06839534-85b8-42aa-b0e3-079ed236be44",
    "isosorbide_mononitrate_er": "21bd9824-537d-4bcd-8093-1270df52c29c",
    "lamotrigine": "d7e3572d-56fe-4727-2bb4-013ccca22678",
    "levetiracetam": "3ca9df05-a506-4ec8-a4fe-320f1219ab21",
    "levofloxacin": "0948bff7-efc6-4f0e-a9dd-adca5bdc7fc2",
    "levonorgestrel_ethinyl_estradiol": "31679b9f-58c9-4bf1-8c2c-f5a216ff4cd3",
    "levothyroxine": "1e11ad30-1041-4520-10b0-8f9d30d30fcc",
    "lisinopril": "838c2d78-d2d8-4981-9ec9-e50ef9e1a5d8",
    "lisinopril_hydrochlorothiazide": "515f735c-5dba-43d9-8a58-97a319cafd56",
    "lithium": "b839ff4b-f62d-41ab-a823-550a756d58ec",
    "loratadine_otc": "0038bc38-c205-4d8d-ab78-1abbcd76829e",
    "lorazepam": "89057c93-8155-4040-acec-64e877bd2b4c",
    "losartan": "9949448f-c3b9-44ee-94ed-c1aca8c90f39",
    "losartan_hydrochlorothiazide": "4116ccde-2e23-45f4-b12f-6337df877744",
    "meloxicam": "b603255e-1fcf-42ec-ab62-9aa321cb7ac6",
    "metformin": "4ac6d01a-af26-44e7-ae2e-3618de0080aa",
    "methocarbamol": "06dc72a6-ef3a-425a-9194-a9d228093cc4",
    "methotrexate": "9b34b1d8-d125-41a2-9f6f-3fab67b573bd",
    "methylphenidate": "d6fb2750-cdab-4749-ba0d-7534840a5892",
    "methylphenidate_er": "1a88218c-5b18-4220-8f56-526de1a276cd",
    "methylprednisolone": "39d5270b-d957-4821-93d6-501b7b9f02d4",
    "metoprolol_succinate": "58441cd3-6043-4bb8-adab-1b32a203bfb2",
    "metoprolol_tartrate": "3ecff825-34ea-4535-b935-627bf2c13d93",
    "metronidazole": "7a235c58-49af-48c2-86c9-d3a876148e6b",
    "mirtazapine": "98ad1917-a094-44f5-a28f-a64a8cfcd887",
    "montelukast": "482dcc92-b47f-4ea6-854a-f5ac2aea7842",
    "naproxen": "c1cb9bb9-fbae-5e5c-e053-2995a90a0d21",
    "nitrofurantoin": "8f270a9f-12a1-44d4-bc7e-873613555801",
    "nitrofurantoin_macrocrystals": "cfa20cfd-478f-48c6-9b59-3c425abd766a",
    "nitroglycerin": "c555f8de-477f-0225-98a2-baf8945bbd63",
    "norethindrone_ethinyl_estradiol": "5bf28e22-8f58-4166-8a62-2717ecd6a70f",
    "norgestimate_ethinyl_estradiol": "d9252820-131a-4870-8b11-945d1bfd5659",
    "olmesartan": "dc3f1fd4-5578-4c5d-be7b-12e3f8f3e7df",
    "omeprazole": "4b1a6f05-ae3e-4f29-bc2d-8e9f51e5fe3e",
    "ondansetron": "04800a86-2391-44e6-8763-d65e8a916c26",
    "oxybutynin": "0c021aad-97a3-4404-a11e-cdd2ec731c6b",
    "oxycodone": "5a8157d3-ba20-4abf-b0d4-6ad141b31d63",
    "oxycodone_acetaminophen": "4dd36cf5-8f73-404a-8b1d-3bd53bd90c25",
    "pantoprazole": "08098cb2-c048-4640-f387-6beec4a38936",
    "paroxetine": "ef3b5cbe-f9e1-c1ac-79da-cfe14e3a7e7e",
    "penicillin_v": "3111ca84-6f8e-45ea-91a1-9cb99c63607e",
    "pioglitazone": "d2ddc491-88a9-4063-9150-443b4fa4330c",
    "potassium_chloride_er": "1ff53330-065c-4213-9c0c-ac498621d09d",
    "pravastatin": "0ae196a4-be3d-4cd8-9ff2-68aeb91b8678",
    "prednisolone": "d1f937e7-fed5-4079-bd52-5d930b34ae9f",
    "prednisone": "fec09050-5ac2-451b-a2b9-5a21b2def212",
    "pregabalin": "d4734e7d-5079-455e-8ff5-8f4539c998a9",
    "promethazine": "05907a49-537f-4bf2-8a5f-5e905f19fece",
    "propranolol": "0d74bb04-8227-4afa-b523-ce1556150e07",
    "quetiapine": "8ae62aaf-f8c5-417f-baac-0098369ca322",
    "rivaroxaban": "10db92f9-2300-4a80-836b-673e1ae91610",
    "rosuvastatin": "325a5d0e-9a72-4015-9fcd-1655fb504cee",
    "semaglutide": "adec4fd2-6858-4c99-91d4-531f5f2a2d79",
    "semaglutide_oral": "27f15fac-7d98-4114-a2ec-92494a91da98",
    "semaglutide_weight": "ee06186f-2aa3-4990-a760-757579d8f77b",
    "sertraline": "fda754f6-d0f3-4dce-a17a-927d64f912f7",
    "sildenafil": "d905dc8d-917f-4ea3-a4ee-a1ecf6967d4e",
    "simvastatin": "8f55d5de-5a4f-4a39-8c84-c53976dd6af9",
    "sitagliptin": "f85a48d0-0407-4c50-b0fa-7673a160bf01",
    "spironolactone": "0fed2822-3a03-4b64-9857-c682fcd462bc",
    "sulfamethoxazole_trimethoprim": "f0e73842-6002-43c2-97fc-0cadc1bf6346",
    "sumatriptan": "584abe73-8290-4484-ff8e-5890831c095e",
    "tamsulosin": "14db58df-7584-410b-8cf4-4b928dada859",
    "telmisartan": "29bddc43-2809-4e1f-ae35-2865e15e9bb6",
    "tiotropium": "7b656b14-fcaa-2741-f6f0-e0be48971c02",
    "tiotropium_handihaler": "820839ef-e53d-47e8-a3b9-d911ff92e6a9",
    "tizanidine": "60c27d35-7349-4fc6-86ad-70fffdbe3e08",
    "topiramate": "21628112-0c47-11df-95b3-498d55d89593",
    "tramadol": "e5005d9e-91cb-4ff8-bcf2-b5ee70cf4f3f",
    "trazodone": "1510cf89-a2ec-4ed5-80cb-bae84f9ec0a7",
    "triamterene_hydrochlorothiazide": "1af80800-e7a5-42e5-aa6c-3f61aff4a77b",
    "valacyclovir": "f8e0d8f8-cb73-4206-a484-88f5c4fbd719",
    "valsartan": "5ddba454-f3e6-43c2-a7a6-58365d297213",
    "venlafaxine": "074f4478-e81b-45a2-ae85-ffd27bed940f",
    "venlafaxine_er": "c848a5d8-ba94-4c84-80e3-0bf35fb8e32e",
    "verapamil_er": "f9399858-fd7a-4b73-8759-3e5bf3af2666",
    "warfarin": "0cbce382-9c88-4f58-ae0f-532a841e8f95",
    "zolpidem": "747949c5-2c91-4909-8a07-71b6826f8e97",
}

# RxNorm ingredient names to look up. Multi-ingredient products are found through these.
INGREDIENTS = (
    "acetaminophen",
    "acyclovir",
    "albuterol",
    "alendronate",
    "allopurinol",
    "alprazolam",
    "amitriptyline",
    "amlodipine",
    "amoxicillin",
    "amphetamine",
    "apixaban",
    "aripiprazole",
    "aspirin",
    "atenolol",
    "atorvastatin",
    "azithromycin",
    "baclofen",
    "benazepril",
    "benzonatate",
    "budesonide",
    "bupropion",
    "buspirone",
    "calcium carbonate",
    "carvedilol",
    "cefdinir",
    "cefuroxime",
    "celecoxib",
    "cephalexin",
    "cetirizine",
    "chlorthalidone",
    "cholecalciferol",
    "ciprofloxacin",
    "citalopram",
    "clarithromycin",
    "clavulanate",
    "clindamycin",
    "clonazepam",
    "clonidine",
    "clopidogrel",
    "colchicine",
    "cyanocobalamin",
    "cyclobenzaprine",
    "dapagliflozin",
    "dextroamphetamine",
    "diazepam",
    "diclofenac",
    "digoxin",
    "diltiazem",
    "diphenhydramine",
    "docusate",
    "donepezil",
    "doxycycline",
    "drospirenone",
    "dulaglutide",
    "duloxetine",
    "empagliflozin",
    "ergocalciferol",
    "escitalopram",
    "esomeprazole",
    "estradiol",
    "ethinyl estradiol",
    "ezetimibe",
    "famotidine",
    "fenofibrate",
    "ferrous sulfate",
    "finasteride",
    "fish oil",
    "fluconazole",
    "fluoxetine",
    "fluticasone",
    "folic acid",
    "formoterol",
    "furosemide",
    "gabapentin",
    "glimepiride",
    "glipizide",
    "hydralazine",
    "hydrochlorothiazide",
    "hydrocodone",
    "hydroxychloroquine",
    "hydroxyzine",
    "ibuprofen",
    "insulin glargine",
    "insulin lispro",
    "isosorbide mononitrate",
    "lamotrigine",
    "levetiracetam",
    "levofloxacin",
    "levonorgestrel",
    "levothyroxine",
    "lisinopril",
    "lithium carbonate",
    "loratadine",
    "lorazepam",
    "losartan",
    "meloxicam",
    "metformin",
    "methocarbamol",
    "methotrexate",
    "methylphenidate",
    "methylprednisolone",
    "metoprolol",
    "metronidazole",
    "mirtazapine",
    "montelukast",
    "naproxen",
    "nitrofurantoin",
    "nitroglycerin",
    "norethindrone",
    "norgestimate",
    "olmesartan",
    "omeprazole",
    "ondansetron",
    "oxybutynin",
    "oxycodone",
    "pantoprazole",
    "paroxetine",
    "penicillin V",
    "pioglitazone",
    "potassium chloride",
    "pravastatin",
    "prednisolone",
    "prednisone",
    "pregabalin",
    "promethazine",
    "propranolol",
    "quetiapine",
    "rivaroxaban",
    "rosuvastatin",
    "salmeterol",
    "semaglutide",
    "sertraline",
    "sildenafil",
    "simvastatin",
    "sitagliptin",
    "spironolactone",
    "sulfamethoxazole",
    "sumatriptan",
    "tamsulosin",
    "telmisartan",
    "tiotropium",
    "tizanidine",
    "topiramate",
    "tramadol",
    "trazodone",
    "triamterene",
    "trimethoprim",
    "ubidecarenone",
    "valacyclovir",
    "valproate",
    "valsartan",
    "venlafaxine",
    "verapamil",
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
    "N0000175784": "Histamine-2 Receptor Antagonist",
    "N0000175746": "Phenothiazine",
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
        related = fetch_json(
            f"{RXNAV}/Prescribe/rxcui/{rxcui}/related.json", {"tty": "SCD SBD GPCK BPCK"}
        )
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
    return {
        "retrieved": retrieved,
        "rxnorm_version": fetch_json(f"{RXNAV}/version.json")["version"],
        "ingredients": ingredients,
        "class_members": fetch_class_members(),
    }


def fetch_class_members() -> dict[str, Any]:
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
    return class_members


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
    unknown = set(names) - set(LABELS) - {"rxnorm", "rxclass", "ecfr"}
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
    if "rxclass" in names:  # only the class lists, into the saved RxNorm file
        saved = json.loads((SNAPSHOTS_DIR / "rxnorm.json").read_text())
        saved["class_members"] = fetch_class_members()
        _write(SNAPSHOTS_DIR / "rxnorm.json", saved)
    if not names or "ecfr" in names:
        _write(SNAPSHOTS_DIR / "ecfr.json", fetch_cfr(retrieved))


if __name__ == "__main__":
    main(sys.argv[1:])
