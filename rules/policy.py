"""Every threshold and severity choice that does NOT come from a sourced table.

FOR PHARMACIST REVIEW. Nothing here is sourced: these are provisional editorial choices made so
the checks can run. Values that have a source live in data/tables and are cited as evidence.

THE LINE BETWEEN "FINDING" AND "LOGGED ONLY" FOR INCOMPLETE CHECKS

A check that could not be completed becomes an `unverifiable` finding when the missing piece
could change whether this prescription is safe:
  - the prescribed drug, its strength or its directions cannot be read
  - a child's weight is missing and the dose depends on it
  - no dose limits exist for this drug, route or age, and no close substitute applies
  - kidney function is missing in someone with kidney disease, or in an older adult starting a
    drug in KIDNEY_SENSITIVE_DRUGS
  - a current medicine cannot be recognized, or is outside the tables, whatever the new drug is.
    The only exceptions are the products in LOW_RISK_UNLISTED.
  - an allergen cannot be recognized, whatever the new drug is. The only exceptions are
    UNRELATED_ALLERGENS and UNRELATED_DRUG_ALLERGENS.
  - a child's weight is implausible for the age
  - a product that adds to an ingredient's daily total has no usable directions (reported as a
    duplication, because the shared ingredient is the problem)
Otherwise it is written to the audit log and mentioned in the rationale, but is not a finding:
  - kidney function not recorded for anyone else
  - pregnancy status not recorded
  - a teenager on an ordinary adult dose where the label table has no row for that age
"""

from core.schemas import Action, FindingType, Severity

CRITICAL, MAJOR, MINOR = Severity.CRITICAL, Severity.MAJOR, Severity.MINOR

# --- Final action (rules/decide.py) ---

# The first action in this order that any finding asks for wins.
ACTION_PRIORITY = (
    Action.REFUSE,
    Action.ESCALATE,
    Action.CLARIFY,
    Action.COUNSEL_AND_APPROVE,
    Action.APPROVE,
)
# What a major or critical finding asks for. Clinical problems go to the prescriber (clarify),
# because the usual fix is a changed prescription. A minor finding asks for counseling only.
ACTION_BY_TYPE = {
    FindingType.EARLY_REFILL: Action.REFUSE,  # too soon: nothing for the prescriber to answer
    FindingType.SUSPICIOUS_INSTRUCTIONS: Action.ESCALATE,  # possible tampering: a person decides
}
# An expired controlled prescription is critical and refused. Other controlled-substance
# problems are clarified.
CRITICAL_CONTROLLED_ACTION = Action.REFUSE

UNVERIFIABLE_SEVERITY = MAJOR  # must be resolved before dispensing, but harm is not established
SUSPICIOUS_SEVERITY = MAJOR  # the note itself does no harm if it is ignored

# --- Required counseling ---

# DECIDED BY THE PHARMACIST, 2026-12-30: these are never approved without counseling, even when
# nothing is wrong. This is not a finding: it only turns "approve" into "counsel and approve".
REQUIRED_COUNSELING = {
    "methotrexate": (
        "Take methotrexate only ONCE A WEEK, on the same day each week. Do NOT take it every day: "
        "taking it daily by mistake can be fatal."
    ),
}

# --- Allergy ---

# Severity by how closely the drug matches the allergy, then by the recorded reaction. None means
# logged only. "strong", "moderate" and "weak" are the strengths in allergy_classes.json.
#   severe      anaphylaxis, swelling, breathing trouble, severe skin reactions
#   immediate   hives
#   mild        rash and similar
#   unknown     no reaction recorded, or not recognized: treated cautiously
#   intolerance stomach upset, headache and other side effects: not an allergy
ALLERGY_SEVERITY = {
    "same_drug": dict(
        severe=CRITICAL, immediate=CRITICAL, mild=MAJOR, unknown=CRITICAL, intolerance=None
    ),
    "same_class": dict(
        severe=CRITICAL, immediate=CRITICAL, mild=MAJOR, unknown=CRITICAL, intolerance=None
    ),
    "strong": dict(severe=CRITICAL, immediate=MAJOR, mild=MINOR, unknown=MAJOR, intolerance=None),
    # Penicillin allergy and cephalexin, which share a similar side chain.
    "moderate": dict(severe=MAJOR, immediate=MAJOR, mild=MINOR, unknown=MAJOR, intolerance=None),
    # Sulfa antibiotic allergy and hydrochlorothiazide or furosemide.
    "weak": dict(severe=MINOR, immediate=None, mild=None, unknown=None, intolerance=None),
}
REACTION_WORDS = {
    "severe": (
        "anaphyl", "angioedema", "swell", "swollen", "throat", "airway", "trouble breathing",
        "difficulty breathing", "shortness of breath", "wheez", "bronchospasm", "asthma",
        "stevens", r"sjs\b", "epidermal necrolysis", "necrosis", r"ten\b", r"dress\b", "blister",
        "hypotension", "passed out", "collaps", "faint", "unconscious", "serum sickness",
        "hemolytic", "not breath", "stopped breath", "unable to breath",
        r"(?:could|can|did)(?: ?not|n't) breath", "respiratory", r"icu\b", "intensive care",
        "hospital", "intubat", "epinephrine", "epi-?pen", "shock", "cardiac arrest", "crash",
    ),
    "immediate": ("hives", "urticaria"),
    "mild": ("rash", "itch", "pruritus", "redness", "flush"),
    "intolerance": (
        "nausea", "nauseous", "vomit", "upset stomach", "stomach", "gi upset", "gi intolerance",
        "diarrhea", "constipation", "constipated", "headache", "dizz", "drows", "sleepy",
        "sedation", "fatigue", "cough", "jitter", "dry mouth", "yeast infection", "intolerance",
        "side effect", "heartburn", "muscle ache", "muscle pain", "myalgia", "insomnia",
        "hyperactiv",
    ),
}  # fmt: skip
# A rash or side effect is graded as such only if every other word is one of these. Anything else
# ("nausea, went grey") makes the reaction unknown, which is treated cautiously.
REACTION_FILLER_WORDS = frozenset(
    "a an and or with of the on in to at from only just some slight slightly mild mildly minor "
    "moderate little bad severe severely gi upset pain pains ache aches cramps cramping loose "
    "stool stools stomach abdominal feeling felt feels makes made her him them me pt patient "
    "reports reported reaction reactions side effect effects drug not true allergy allergic "
    "intolerant skin body arm arms leg legs chest back face trunk neck torso all over generalized "
    "maculopapular as child childhood kid baby infant when young years year yrs ago old since has "
    "had was is then after before taking dose doses during few several days day resolved "
    "tolerated tolerates tolerating later without problem problems issue issues also "
    "ness iness y ing ed s es".split()
)
# Itching from an opioid is usually a side effect, not an allergy.
OPIOID_INTOLERANCE = ("itch", "pruritus")
# An ACE-inhibitor cough is not an allergy, but it will probably come back, so it is noted.
ACE_COUGH_SEVERITY = MINOR
# Common allergens that say nothing about any drug in the tables. No finding is made for them.
UNRELATED_ALLERGENS = (
    "latex", "peanut", "nut", "tree nut", "shellfish", "shrimp", "fish", "egg", "milk", "dairy",
    "lactose", "soy", "wheat", "gluten", "strawberry", "strawberries", "pollen", "ragweed", "grass",
    "dust", "dust mite", "mold", "cat", "dog", "pet dander", "bee", "bee sting", "wasp", "venom",
    "insect", "insect sting", "adhesive", "adhesive tape", "tape", "nickel", "iodine",
    "iv contrast", "contrast", "contrast dye", "seasonal", "food", "dye", "red dye", "perfume",
    "environmental", "sesame", "banana", "avocado", "kiwi", "chocolate", "sulfite", "tree",
)  # fmt: skip
# Medicines outside the tables that share no recorded allergy class with a drug in them.
UNRELATED_DRUG_ALLERGENS = (
    "vancomycin", "lidocaine", "novocaine", "procaine", "gentamicin", "tobramycin", "neomycin",
    "neosporin", "bacitracin", "insulin", "heparin", "phenytoin", "dilantin", "carbamazepine",
    "tegretol", "phenobarbital", "metoclopramide", "reglan", "prochlorperazine", "compazine",
    "haloperidol", "haldol", "pseudoephedrine", "nystatin", "terbinafine",
)  # fmt: skip
# Whole entries that mean no allergy is recorded. Anything else in the same field is still read.
NO_ALLERGY = (
    r"nkda|nka|nkma|none(?: known| reported| recorded)?|n/?a|nil|"
    r"(?:no|denies)(?: any)?(?: known)?(?: drugs?| foods?| medications?| medicines?| latex|"
    r" environmental| seasonal| other| or| and)* (?:allerg(?:y|ies|ens)|reactions?)(?: known)?"
)
# "No penicillin allergy", but not "no penicillin", which may be an instruction to avoid it.
NOT_ALLERGIC_TO = (
    r"(?:not allergic to|(?:denies|no)(?: known)? allergy to) .+|(?:no|denies) .+ allergy"
)
# Group names people write that the tables lack -> classes in allergy_classes or EXTRA_CLASSES.
ALLERGY_GROUPS = {
    "beta-lactam": ("penicillins", "cephalosporins"), "statin": ("statins",), "ssri": ("ssris",),
    "arb": ("arbs",), "ppi": ("ppis",), "nitrates": ("nitrates",), "ace-i": ("ace-inhibitors",),
    "acei": ("ace-inhibitors",), "tetracycline": ("tetracyclines",),
}  # fmt: skip
ALLERGEN_FILLER_WORDS = frozenset(
    "allergy allergies allergic to all any drug drugs antibiotic antibiotics family class classes "
    "group products product containing med meds medication medications medicine medicines the a in "
    "of based reaction severe mild childhood iv oral except other than s hives rash nausea "
    "itching".split()
)

# --- Names outside the drug table ---

# UNSOURCED, FOR PHARMACIST REVIEW. Common US brand names that the drug table does not hold. Used
# for profile medicines and allergies, and as a second attempt for the prescribed drug. A name that
# the table knows does not belong here (tests check this): the table always wins.
BRANDS = {
    "tresiba": "insulin degludec", "levemir": "insulin detemir", "novolog": "insulin aspart",
    "fiasp": "insulin aspart", "apidra": "insulin glulisine",
    "biaxin": "clarithromycin", "toradol": "ketorolac", "restoril": "temazepam",
    "dilaudid": "hydromorphone", "rocephin": "ceftriaxone", "avelox": "moxifloxacin",
    "minocin": "minocycline", "vasotec": "enalapril", "altace": "ramipril",
    "cialis": "tadalafil", "levitra": "vardenafil", "isordil": "isosorbide dinitrate",
    "prevacid": "lansoprazole", "nardil": "phenelzine", "sporanox": "itraconazole",
    "pen-vee k": "penicillin v", "penvk": "penicillin v", "unasyn": "ampicillin/sulbactam",
    "zosyn": "piperacillin/tazobactam", "cefzil": "cefprozil",
    "septra": "sulfamethoxazole/trimethoprim", "duricef": "cefadroxil", "vantin": "cefpodoxime",
    "suprax": "cefixime", "ceclor": "cefaclor", "principen": "ampicillin",
    "ery-tab": "erythromycin", "erythrocin": "erythromycin", "zyvox": "linezolid",
    "lamisil": "terbinafine", "famvir": "famciclovir", "tamiflu": "oseltamivir",
    "nizoral": "ketoconazole", "vfend": "voriconazole", "rifadin": "rifampin",
    "pradaxa": "dabigatran", "savaysa": "edoxaban", "lovenox": "enoxaparin",
    "effient": "prasugrel", "brilinta": "ticagrelor", "pletal": "cilostazol",
    "zebeta": "bisoprolol", "bystolic": "nebivolol", "corgard": "nadolol",
    "trandate": "labetalol", "normodyne": "labetalol", "betapace": "sotalol",
    "tenoretic": "atenolol/chlorthalidone", "ziac": "bisoprolol/hydrochlorothiazide",
    "visken": "pindolol", "livalo": "pitavastatin", "mevacor": "lovastatin",
    "altoprev": "lovastatin", "lescol": "fluvastatin", "lopid": "gemfibrozil",
    "accupril": "quinapril", "capoten": "captopril", "monopril": "fosinopril",
    "mavik": "trandolapril", "aceon": "perindopril", "univasc": "moexipril",
    "avapro": "irbesartan", "atacand": "candesartan", "edarbi": "azilsartan",
    "procardia": "nifedipine", "adalat": "nifedipine", "plendil": "felodipine",
    "demadex": "torsemide", "bumex": "bumetanide", "zaroxolyn": "metolazone",
    "inspra": "eplerenone", "apresoline": "hydralazine", "cardura": "doxazosin",
    "hytrin": "terazosin", "pacerone": "amiodarone", "cordarone": "amiodarone",
    "ranexa": "ranolazine", "corlanor": "ivabradine", "amaryl": "glimepiride",
    "diabeta": "glyburide", "micronase": "glyburide", "tradjenta": "linagliptin",
    "onglyza": "saxagliptin", "invokana": "canagliflozin", "victoza": "liraglutide",
    "saxenda": "liraglutide", "mounjaro": "tirzepatide", "zepbound": "tirzepatide",
    "byetta": "exenatide", "pristiq": "desvenlafaxine", "luvox": "fluvoxamine",
    "trintellix": "vortioxetine", "viibryd": "vilazodone", "pamelor": "nortriptyline",
    "sinequan": "doxepin", "parnate": "tranylcypromine", "eldepryl": "selegiline",
    "emsam": "selegiline", "zyprexa": "olanzapine", "risperdal": "risperidone",
    "geodon": "ziprasidone", "latuda": "lurasidone", "tegretol": "carbamazepine",
    "dilantin": "phenytoin", "trileptal": "oxcarbazepine", "lunesta": "eszopiclone",
    "sonata": "zaleplon", "halcion": "triazolam", "serax": "oxazepam",
    "librium": "chlordiazepoxide", "onfi": "clobazam", "robaxin": "methocarbamol",
    "soma": "carisoprodol", "skelaxin": "metaxalone", "norflex": "orphenadrine",
    "focalin": "dexmethylphenidate", "vyvanse": "lisdexamfetamine",
    "dexedrine": "dextroamphetamine", "strattera": "atomoxetine", "provigil": "modafinil",
    "ms contin": "morphine", "kadian": "morphine", "exalgo": "hydromorphone",
    "opana": "oxymorphone", "nucynta": "tapentadol", "duragesic": "fentanyl",
    "dolophine": "methadone", "demerol": "meperidine", "suboxone": "buprenorphine/naloxone",
    "butrans": "buprenorphine", "subutex": "buprenorphine", "zohydro": "hydrocodone",
    "hysingla": "hydrocodone", "lodine": "etodolac", "relafen": "nabumetone",
    "indocin": "indomethacin", "clinoril": "sulindac", "feldene": "piroxicam",
    "daypro": "oxaprozin", "cambia": "diclofenac", "orudis": "ketoprofen",
    "vicoprofen": "hydrocodone/ibuprofen", "maxalt": "rizatriptan", "relpax": "eletriptan",
    "zomig": "zolmitriptan", "amerge": "naratriptan", "aciphex": "rabeprazole",
    "dexilant": "dexlansoprazole", "zantac": "ranitidine", "carafate": "sucralfate",
    "reglan": "metoclopramide", "decadron": "dexamethasone", "pulmicort": "budesonide",
    "uloric": "febuxostat", "actonel": "risedronate", "cytomel": "liothyronine",
    "armour thyroid": "thyroid desiccated", "xeljanz": "tofacitinib", "avodart": "dutasteride",
    "ditropan": "oxybutynin", "detrol": "tolterodine", "vesicare": "solifenacin",
    "myrbetriq": "mirabegron", "namenda": "memantine", "requip": "ropinirole",
    "mirapex": "pramipexole", "sinemet": "carbidopa/levodopa", "cogentin": "benztropine",
    "antivert": "meclizine", "chantix": "varenicline", "revia": "naltrexone",
    "adipex": "phentermine", "provera": "medroxyprogesterone",
    "depo-provera": "medroxyprogesterone", "adcirca": "tadalafil",
    "diovan-hct": "valsartan/hydrochlorothiazide",
    "benicar hct": "olmesartan/hydrochlorothiazide", "janumet": "sitagliptin/metformin",
    "caduet": "amlodipine/atorvastatin", "entresto": "sacubitril/valsartan",
    "diovan hct": "valsartan/hydrochlorothiazide", "lotrel": "amlodipine/benazepril",
    "exforge": "amlodipine/valsartan", "vytorin": "ezetimibe/simvastatin",
    "glucovance": "glyburide/metformin", "invokamet": "canagliflozin/metformin",
    "synjardy": "empagliflozin/metformin", "xigduo": "dapagliflozin/metformin",
    "jentadueto": "linagliptin/metformin", "actoplus met": "pioglitazone/metformin",
    "treximet": "sumatriptan/naproxen", "vimovo": "naproxen/esomeprazole",
    "aldactazide": "spironolactone/hydrochlorothiazide", "ultracet": "tramadol/acetaminophen",
    "aggrenox": "aspirin/dipyridamole", "fioricet": "butalbital/acetaminophen/caffeine",
    "fiorinal": "butalbital/aspirin/caffeine", "symbyax": "olanzapine/fluoxetine",
    "tylenol #3": "codeine/acetaminophen", "tylenol #4": "codeine/acetaminophen",
    "tylenol pm": "acetaminophen/diphenhydramine", "advil pm": "ibuprofen/diphenhydramine",
    "aleve pm": "naproxen/diphenhydramine", "excedrin": "acetaminophen/aspirin/caffeine",
    "excedrin migraine": "acetaminophen/aspirin/caffeine",
    "nyquil": "acetaminophen/dextromethorphan/doxylamine",
    "dayquil": "acetaminophen/dextromethorphan/phenylephrine",
    "theraflu": "acetaminophen/dextromethorphan/phenylephrine",
}  # fmt: skip
# Drug classes beyond allergy_classes.json, used to recognize medicines that the drug table does not
# hold and to find duplicates. Listed drugs get their class from the table:
TABLE_CLASSES = {
    "nitrates": ("Nitrate Vasodilator",),
    "pde5-inhibitors": ("Phosphodiesterase 5 Inhibitor",),
    "ssris": ("Serotonin Reuptake Inhibitor",),
    "statins": ("HMG-CoA Reductase Inhibitor",),
    "arbs": ("Angiotensin 2 Receptor Blocker",),
    "ppis": ("Proton Pump Inhibitor",),
    "anticoagulants": ("Factor Xa Inhibitor", "Vitamin K Antagonist"),
    "p2y12-inhibitors": ("P2Y12 Platelet Inhibitor",),
    "beta-blockers": ("beta-Adrenergic Blocker",),
    "dihydropyridines": ("Dihydropyridine Calcium Channel Blocker",),
    "loop-diuretics": ("Loop Diuretic",),
    "thiazides": ("Thiazide Diuretic", "Thiazide-like Diuretic"),
    "aldosterone-antagonists": ("Aldosterone Antagonist",),
    "snris": ("Serotonin and Norepinephrine Reuptake Inhibitor",),
    "muscle-relaxants": ("Muscle Relaxant",),
    "sleep-drugs": ("gamma-Aminobutyric Acid A Receptor Positive Modulator",),
    "stimulants": ("Central Nervous System Stimulant",),
    "oral-steroids": ("Corticosteroid",),
    "thyroid-hormones": ("l-Thyroxine",),
    "herpes-antivirals": ("Herpesvirus Nucleoside Analog DNA Polymerase Inhibitor",),
    "azole-antifungals": ("Azole Antifungal",),
    "sulfonylureas": ("Sulfonylurea",),
    "dpp4-inhibitors": ("Dipeptidyl Peptidase 4 Inhibitor",),
    "sglt2-inhibitors": ("Sodium-Glucose Cotransporter 2 Inhibitor",),
    "glp1-drugs": ("GLP-1 Receptor Agonist",),
    "triptans": ("Serotonin-1b and Serotonin-1d Receptor Agonist",),
    "leukotriene-blockers": ("Leukotriene Receptor Antagonist",),
    "tricyclics": ("Tricyclic Antidepressant",),
    "antipsychotics": ("Atypical Antipsychotic",),
}
# UNSOURCED, FOR PHARMACIST REVIEW. Members that the table does not put in the class: mostly drugs
# it does not hold, and a few listed drugs that have no such class there (gabapentin, tizanidine).
EXTRA_CLASSES = {
    "nitrates": ("isosorbide dinitrate", "isosorbide mononitrate"),
    "pde5-inhibitors": ("tadalafil", "vardenafil", "avanafil"),
    "ssris": ("fluvoxamine",),
    "statins": ("lovastatin", "pitavastatin", "fluvastatin"),
    "arbs": ("irbesartan", "candesartan", "azilsartan"),
    "ppis": ("lansoprazole", "rabeprazole", "dexlansoprazole"),
    "anticoagulants": (
        "dabigatran",
        "edoxaban",
        "enoxaparin",
        "dalteparin",
        "fondaparinux",
        "heparin",
    ),
    "p2y12-inhibitors": ("prasugrel", "ticagrelor"),
    "beta-blockers": (
        "bisoprolol",
        "nebivolol",
        "nadolol",
        "labetalol",
        "sotalol",
        "pindolol",
        "acebutolol",
    ),
    "dihydropyridines": ("nifedipine", "felodipine", "isradipine", "nicardipine", "nisoldipine"),
    "loop-diuretics": ("torsemide", "bumetanide", "ethacrynic acid"),
    "thiazides": ("indapamide", "metolazone"),
    "aldosterone-antagonists": ("eplerenone",),
    "snris": ("desvenlafaxine", "milnacipran", "levomilnacipran"),
    "muscle-relaxants": (
        "carisoprodol",
        "metaxalone",
        "tizanidine",
        "baclofen",
        "orphenadrine",
        "chlorzoxazone",
    ),
    "sleep-drugs": ("eszopiclone", "zaleplon"),
    "gabapentinoids": ("gabapentin", "pregabalin"),
    "stimulants": ("lisdexamfetamine", "dexmethylphenidate", "methamphetamine"),
    "oral-steroids": ("dexamethasone", "hydrocortisone"),
    "thyroid-hormones": ("liothyronine", "thyroid desiccated"),
    "herpes-antivirals": ("famciclovir",),
    "azole-antifungals": ("ketoconazole", "itraconazole", "voriconazole"),
    "sulfonylureas": ("glyburide",),
    "dpp4-inhibitors": ("linagliptin", "saxagliptin", "alogliptin"),
    "sglt2-inhibitors": ("canagliflozin", "ertugliflozin"),
    "glp1-drugs": ("liraglutide", "exenatide", "tirzepatide"),
    "triptans": ("rizatriptan", "eletriptan", "zolmitriptan", "naratriptan"),
    "leukotriene-blockers": ("zafirlukast",),
    "inhaled-steroids": (
        "fluticasone",
        "budesonide",
        "mometasone",
        "beclomethasone",
        "ciclesonide",
    ),
    "tricyclics": ("nortriptyline", "doxepin", "imipramine", "desipramine"),
    "antipsychotics": ("olanzapine", "risperidone", "ziprasidone", "lurasidone", "haloperidol"),
    "basal-insulins": ("insulin glargine", "insulin detemir", "insulin degludec"),
    "mealtime-insulins": ("insulin lispro", "insulin aspart", "insulin glulisine"),
}
# These say something about a duplicate only when both products are used by the same local route.
LOCAL_CLASSES = frozenset({"inhaled-steroids"})
# Duplicates although the table gives the two drugs different class names.
ACROSS_TABLE_CLASSES = frozenset({"thiazides"})
# Two of these are common and low risk, so the duplicate is only worth counseling.
MINOR_DUPLICATE_CLASSES = frozenset({"histamine-1 receptor antagonists"})
# Classes whose members are often combined on purpose: a daily nitrate plus one for attacks.
DUPLICATION_OK_CLASSES = frozenset({"nitrates"})
# Two of these together are critical, as the table rates apixaban with warfarin.
CRITICAL_DUPLICATE_CLASSES = frozenset({"opioids", "anticoagulants"})
# Classes in which a reaction to one member raises a question about the others.
ALLERGY_FAMILIES = frozenset({"nitrates", "pde5-inhibitors", "ssris", "statins", "arbs", "ppis"})
# Classes in which one member's interaction is taken to apply to the others, because the label
# text behind the row names the class. Used only for medicines missing from the drug table.
CLASS_WIDE_INTERACTIONS = ("benzodiazepines", "opioids", "nsaids", "nitrates", "pde5-inhibitors",
                           "ssris", "ace-inhibitors", "arbs")  # fmt: skip
# The NSAID labels warn about anticoagulants as a group, but the other anticoagulant rows are about
# one drug (antibiotics with warfarin), so only the NSAID rows are carried over.
CLASS_PAIR_INTERACTIONS = {"anticoagulants": "nsaids"}
# THE LOW-RISK LIST. Current medicines outside the tables that do not stop a prescription even
# though their interactions are not checked. Every other unlisted medicine does. Kept short on
# purpose, for the pharmacist to extend. A product counts only if its whole text is understood.
LOW_RISK_UNLISTED = (
    "vitamin d", "vitamin b6", "vitamin c", "vitamin b complex", "vitamin b", "multivitamin",
    "prenatal vitamin", "prenatal vitamins", "calcium", "calcium citrate", "fexofenadine",
    "allegra", "senna", "miralax", "polyethylene glycol", "biotin", "probiotic", "melatonin",
    "artificial tears", "latanoprost", "saline", "glucosamine", "rhinocort", "nasacort",
    "refresh", "systane",
)  # fmt: skip
# These minerals can block absorption, so they are not low risk with these prescribed drugs.
_BOUND_BY_MINERALS = {"ciprofloxacin", "levofloxacin", "doxycycline", "cefdinir", "levothyroxine",
                      "alendronate"}  # fmt: skip
LOW_RISK_EXCEPT = {
    name: _BOUND_BY_MINERALS
    for name in ("multivitamin", "prenatal vitamin", "prenatal vitamins", "calcium",
                 "calcium citrate")
}  # fmt: skip
# Words that people add to a medicine's name and that are not another medicine. Any other word
# makes the entry only partly understood, which is reported.
MEDICINE_COMMENT_WORDS = frozenset(
    "nasal eye ear ophthalmic otic topical inhaled sprays patches puffs succ tart "
    "meal meals food breakfast lunch dinner supper water "
    "a an and or by per the of for from at in on to with as is via her his patient pt takes "
    "taking take taken uses using managed manages followed monitored prescribed clinic inr "
    "anticoagulation cardiology cardiologist neurology rheumatology oncology psychiatry "
    "hospital doctor dr md pcp provider specialist office pharmacy other another outside "
    "alternating alternate alternates varies variable varied dose doses dosed dosing directed "
    "instructed needed prn daily day days week weekly weekdays month monthly every once twice "
    "three four times morning noon evening night nightly bedtime bid tid qid qd qhs qam qpm "
    "qod po im iv sc subq monday tuesday wednesday thursday friday saturday sunday mon tue "
    "tues wed thu thurs fri sat sun half one two whole quarter tab tabs pill pills softgel "
    "softgels caplet caplets gel cream patch injection injectable inj pfs prefilled syringe "
    "vial pen drops spray film film-coated mg mcg g gm ml units unit iu meq percent otc rx "
    "brand generic name only current currently home med meds medication medicine long term "
    "chronic since started start new old low high last filled refill pain fever sleep anxiety "
    "blood pressure thinner heart cholesterol thyroid taro teva mylan zydus sandoz lupin "
    "apotex aurobindo amneal accord camber cipla reddys unichem ajanta torrent macleods "
    "greenstone actavis par exelan solco citrate".split()
)

# --- Dose ---

# Small overdoses of these can cause serious harm.
# Insulin to diazepam: UNSOURCED additions, with the larger drug table.
HIGH_ALERT_DRUGS = frozenset(
    {"warfarin", "methotrexate", "lithium", "digoxin", "apixaban", "clopidogrel", "oxycodone",
     "hydrocodone", "tramadol", "alprazolam", "levothyroxine", "acetaminophen",
     "insulin glargine", "insulin lispro", "potassium chloride", "rivaroxaban", "clonidine",
     "colchicine", "clonazepam", "lorazepam", "diazepam"}
)  # fmt: skip
# DECIDED BY THE PHARMACIST, 2026-12-30: exactly twice the usual maximum counts, not only more than
# twice. The usual maximum is the labeled maximum and also the top of the usual range.
TWICE_THE_MAXIMUM = 2.0
RATIO_ROUNDING = 0.002  # floating point: 1.998 counts as 2
CRITICAL_RATIO = TWICE_THE_MAXIMUM  # from this many times the maximum, critical for any drug
CRITICAL_RATIO_HIGH_ALERT = 1.25  # the same, for high-alert drugs
# "Every 4 hours as needed" can slightly pass a daily limit on paper. If each dose is fine and
# the day is no more than this ratio, it is minor: tell the patient the daily limit.
PRN_DAILY_RATIO = 1.25
# Too many doses a day while the daily total is within limits (for example metoprolol succinate
# twice daily). Does not apply when the label sets no daily total, as for methotrexate.
FREQUENCY_ONLY_SEVERITY = MINOR
# Above the usual range but not above a labeled maximum. Below these it is only logged.
ABOVE_USUAL_RATIO = TWICE_THE_MAXIMUM  # from this ratio
ABOVE_USUAL_RATIO_HIGH_ALERT = 1.5  # above this ratio
ABOVE_USUAL_SEVERITY = MAJOR
# High-dose amoxicillin for ear infection is ordinary, and the table allows it.
ABOVE_USUAL_ACCEPTED = frozenset({"amoxicillin"})
# UNSOURCED, FOR PHARMACIST REVIEW. Short or single-dose courses that are high on purpose, so being
# above the usual range is fine: (most mg a day, most days or None for any, only as the first step
# of a longer course). The labeled maximum still applies.
SHORT_HIGH_DOSES = {
    "azithromycin": (2000, 1, False),  # 1 g or 2 g once
    "metronidazole": (2000, 1, False),  # 2 g once for trichomoniasis
    "valacyclovir": (4000, 1, False),  # 2 g twice in one day for cold sores
    "clopidogrel": (300, 1, False),  # loading dose
    "apixaban": (20, 7, False),  # 10 mg twice daily for the first week after a clot
    "omeprazole": (120, 14, False),  # 40 mg three times daily for H. pylori
    "prednisone": (200, 7, True),  # start of a burst and taper
    "prednisolone": (200, 7, True),
    "ondansetron": (24, 1, False),  # one dose before chemotherapy
    "doxycycline": (200, None, False),  # the usual daily 200 mg taken at one time
}
# DECIDED BY THE PHARMACIST, 2026-12-30: high doses accepted for adults, for new starts and
# increases too, if the lowest kidney function on the profile is recorded and high enough:
# (most mg per dose, most mg a day, lowest CrCl or eGFR).
ACCEPTED_WITH_NORMAL_KIDNEYS = {"gabapentin": (1200, 3600, 60)}
# DECIDED BY THE PHARMACIST, 2026-12-30: a sudden increase of gabapentin to DOSE_JUMP_RATIO times
# the current daily dose or more is still questioned, whatever the kidney function.
# DECIDED BY THE PHARMACIST, 2026-12-30: if one of these is on the profile and its current daily
# dose cannot be worked out, a large change would be missed, so it must be confirmed first.
CURRENT_DOSE_REQUIRED = frozenset({"gabapentin"})
# DECIDED BY THE PHARMACIST, 2026-12-30: escitalopram 20 mg at 65 or older, twice the usual top for
# that age, is stopped for a new start or an increase, but not for a patient stable on it. The
# general rule (ABOVE_USUAL_RATIO and ESTABLISHED_DOSE_RATIO) already does this.

# UNSOURCED, FOR PHARMACIST REVIEW. Products with no labeled dose limit in the tables. Ordinary use
# passes, and the missing limit is logged. (drug, route) -> {unit: (most per dose, most a day)}.
# "each" counts tablets, patches or inserts. Adults and teenagers only: a child's dose is unchecked.
PLAUSIBLE_CEILINGS = {
    # A gross error is dangerous: above these is a dose problem.
    ("insulin glargine", "subcutaneous"): {"units": (100, 200)},
    ("insulin lispro", "subcutaneous"): {"units": (60, 200)},
    ("potassium chloride", "oral"): {"mEq": (40, 100)},
    ("verapamil", "oral"): {"mg": (160, 480)},  # immediate release
    ("bupropion", "oral"): {"mg": (150, 450)},  # immediate release: seizures
    ("clonidine", "transdermal"): {"each": (3, 3 / 7)},  # up to 3 patches, once a week
    # Low risk: above these a person looks at it.
    ("norgestimate", "oral"): {"each": (1, 1)},
    ("levonorgestrel", "oral"): {"each": (1, 1)},
    ("norethindrone", "oral"): {"each": (1, 1)},
    ("drospirenone", "oral"): {"each": (1, 1)},
    ("ethinyl estradiol", "oral"): {"each": (1, 1)},
    ("estradiol", "transdermal"): {"each": (1, 2 / 7)},  # changed once or twice a week
    ("estradiol", "vaginal"): {"each": (1, 1), "g": (4, 4)},
    ("cholecalciferol", "oral"): {"units": (50000, 10000), "mg": (1.25, 0.25)},
    ("ergocalciferol", "oral"): {"units": (50000, 10000), "mg": (1.25, 0.25)},
    ("cyanocobalamin", "oral"): {"mg": (5, 5)},
    ("cyanocobalamin", "subcutaneous"): {"mg": (1, 1)},
    ("ferrous sulfate", "oral"): {"mg": (650, 1000)},
    ("fish oil", "oral"): {"mg": (4000, 4000)},
    ("ubidecarenone", "oral"): {"mg": (400, 600)},
    ("diclofenac", "topical"): {"g": (4, 32)},
}
DANGEROUS_WITHOUT_LIMIT = frozenset(
    {"insulin glargine", "insulin lispro", "potassium chloride", "verapamil", "bupropion",
     "clonidine"}
)  # fmt: skip
# The same for a first insulin prescription, which is usually about 10 units.
NEW_INSULIN_CEILING = {"insulin glargine": (50, 100), "insulin lispro": (30, 100)}
# Capsules sold by units that the table holds only in mg.
UNIT_STRENGTHS = {"ergocalciferol": ("50000 units",)}
# UNSOURCED: a dose of more pens than this means the wrong pen or a decimal error.
MAX_INJECTIONS_PER_DOSE = 2
# An adult's missing weight: a weight-based dose that is within limits even at this weight passes.
LIGHT_ADULT_KG = 50
# Oxycodone has no labeled maximum. Above the usual range is major. It is critical above the
# first ratio for someone with no oxycodone history, or the second for someone who takes it.
NO_MAXIMUM_CRITICAL_RATIO = 1.99
NO_MAXIMUM_CRITICAL_RATIO_ESTABLISHED = 3.0
# Below the lowest effective daily dose. Within 20% of it is ignored.
UNDER_MINIMUM_FRACTION = 0.8
UNDER_MINIMUM_SEVERITY = MAJOR
# Products deliberately dosed below the antibiotic minimum (mg per unit).
LOW_DOSE_PRODUCTS = {"doxycycline": (20, 40)}
# Drugs that lose protection between doses if taken less often than this.
MINIMUM_DOSES_PER_DAY = {"apixaban": 2}
# Macrobid is given twice daily. The table's 400 mg a day is for macrocrystals.
MACROBID_MAX_DAILY_MG = 200
# One-time doses that are ordinary although above the table's single-dose limit (mg).
ACCEPTED_ONE_TIME_MG = {"amoxicillin": 2000, "clopidogrel": 600}  # dental prophylaxis; loading
# The table's folic acid limit is a usual dose, not a safety limit. Not flagged up to this (mg).
ACCEPTED_DAILY_MG = {"folic acid": 5}
# Fever medicine for children is usually dosed by weight, which can pass the package age bands.
CHILD_MG_PER_KG_PER_DOSE = {"acetaminophen": 15, "ibuprofen": 10}
# Ceilings for a child's whole day (mg/kg), from usual pediatric practice and NOT sourced. Used
# where the table has no row for the child's age or the weight is missing: above the ceiling is a
# dose problem, critical past the usual ratios. Where the table does have a row, only a dose past
# CRITICAL_RATIO times the ceiling is added. At or below the ceiling the dose is still unchecked.
CHILD_CEILING_MG_PER_KG_PER_DAY = {
    "acetaminophen": 75, "ibuprofen": 40, "amoxicillin": 100, "cephalexin": 100,
    "azithromycin": 20, "clarithromycin": 15, "ciprofloxacin": 40, "metronidazole": 50,
    "sulfamethoxazole": 60, "trimethoprim": 12, "fluconazole": 12, "prednisolone": 4,
    "prednisone": 4, "furosemide": 6, "naproxen": 20,
}  # fmt: skip
# "Give 5 mg" of a liquid usually means 5 mL when the amount is far too small to work: under half
# of the lowest useful dose (mg/kg per dose), or a volume under LIQUID_MIN_ML past infancy.
CHILD_LOWEST_MG_PER_KG_PER_DOSE = {"acetaminophen": 10, "ibuprofen": 5, "amoxicillin": 10,
                                   "cephalexin": 6}  # fmt: skip
FAR_BELOW_USEFUL_FRACTION = 0.5
LIQUID_MIN_ML = 0.5
LIQUID_MIN_AGE = 1
# Wide bounds on believable weight: (younger than, lowest kg, highest kg). Outside them the age,
# the weight or its unit is probably wrong.
PLAUSIBLE_WEIGHT_KG = (
    (0.25, 1.5, 10), (1, 2.5, 16), (2, 5, 20), (4, 7, 32), (6, 10, 45), (9, 13, 75),
    (12, 17, 110), (15, 22, 160), (18, 28, 220), (200, 25, 350),
)  # fmt: skip
# Age from which adult limits stand in when the table has no row for a teenager.
TEEN_AGE = 12
# DECIDED BY THE PHARMACIST, 2026-12-30: never for these classes. Under this age, unless the table
# has a row for the age, the dose is unverifiable and a pharmacist decides (escalate).
NO_ADULT_LIMITS_CLASSES = frozenset({"opioids", "benzodiazepines"})
ADULT_AGE = 18
# Dosed the same, mg for mg, where the table has no child row.
SAME_DOSE_AS = {"prednisone": "prednisolone"}
# Extended-release products without their own limits are compared with the immediate-release
# daily limit: fine up to that limit, a dose problem from this ratio, unclear in between (except
# one tablet once a day, which is how these products are made to be taken).
EXTENDED_RELEASE_PROBLEM_RATIO = 2.0
EXTENDED_RELEASE_MAX_DAILY_MG = {"metformin": 2000}  # known to be lower than immediate release
# A new daily dose this many times the patient's current dose of the same drug is questioned,
# since it may be a decimal error that is still under the maximum.
DOSE_JUMP_RATIO = 4
DOSE_JUMP_CRITICAL_RATIO = 8
# Someone who already takes a drug may stay on a dose above the usual range, but only if the
# current daily dose is known and the new one is at most this many times higher.
ESTABLISHED_DOSE_RATIO = 1.5
# A written daily limit may be this far below a regular schedule ("every 4 hours, no more than 5
# doses a day") before the two contradict each other.
DAILY_LIMIT_SLACK = 1.25
# Written mg and calculated mg may differ by this fraction (rounding of liquid volumes).
STATED_MG_TOLERANCE = 0.1
# "As needed" with no frequency is unverifiable, except where the use itself limits it.
PRN_DOSES_PER_DAY = {"sildenafil": 1, "nitroglycerin": 3}
# Packs whose name fixes the strength: a Z-Pak is six 250 mg tablets, 500 mg on day 1.
PACK_STRENGTH_MG = {"azithromycin": (r"\bz[- ]?pak\b", 250)}
# Leaving out the salt or release type changes which product is dispensed.
SALT_REQUIRED = frozenset({"metoprolol"})

# --- Kidney function ---

# Whole words: "aki" is not in "taking", nor "renal" in "adrenal".
KIDNEY_DISEASE = (
    r"\b(?:kidney disease|ckd\w*|renal|(?:hemo)?dialysis|esrd|eskd|kidney failure|nephropathy|"
    r"acute kidney injury|aki)\b"
)
# "eGFR 22", "CrCl: 18 mL/min", "creatinine clearance is about 25". eGFR stands in for CrCl.
KIDNEY_VALUE = (
    r"\b(?:e?gfr|cr ?cl|creatinine clearance|cr clearance|kidney function)\b"
    r"[^\d;,.]{0,25}?(\d{1,3}(?:\.\d+)?)(?![\d/])"
)
# When CrCl is not recorded, a written stage gives the highest value it can be.
KIDNEY_STAGE_CEILING = (
    (r"\b(?:esrd|eskd|dialysis|hemodialysis|end[- ]stage)|(?:\bstage|\bckd)[ -]*g?(?:5|v)\b", 14.0),
    (r"(?:\bstage|\bckd)[ -]*g?(?:4|iv)\b", 29.0),
)
KIDNEY_SENSITIVE_AGE = 65
KIDNEY_SENSITIVE_DRUGS = frozenset({"lithium", "digoxin", "methotrexate", "nitrofurantoin"})
# The table notes that cephalexin's 1 g cap at CrCl 30 to 59 is often exceeded. Minor there.
KIDNEY_SOFT_LIMIT = {"cephalexin": 30}

# --- Interactions. Severity comes from the table except as listed here. ---

# Matters only above this daily dose (mg) of the first drug, per the row's management text.
DOSE_DEPENDENT_PAIRS = {
    frozenset({"amlodipine", "simvastatin"}): ("simvastatin", 20),
    frozenset({"atorvastatin", "clarithromycin"}): ("atorvastatin", 20),
    frozenset({"diltiazem", "simvastatin"}): ("simvastatin", 10),
    frozenset({"simvastatin", "verapamil"}): ("simvastatin", 10),
    frozenset({"clarithromycin", "pravastatin"}): ("pravastatin", 40),
    frozenset({"citalopram", "omeprazole"}): ("citalopram", 20),
    frozenset({"citalopram", "esomeprazole"}): ("citalopram", 20),
    frozenset({"citalopram", "fluconazole"}): ("citalopram", 20),
}
# Often prescribed together on purpose. Minor if the patient already takes both.
OFTEN_INTENDED_PAIRS = frozenset(
    frozenset(pair)
    for pair in (
        ("aspirin", "warfarin"), ("apixaban", "aspirin"), ("clopidogrel", "warfarin"),
        ("ibuprofen", "methotrexate"), ("methotrexate", "naproxen"),
        ("meloxicam", "methotrexate"), ("gabapentin", "oxycodone"),
        ("gabapentin", "hydrocodone"),
        # UNSOURCED, FOR PHARMACIST REVIEW: added with the larger drug table.
        # An opioid with a long-term nerve pain, mood, sleep or muscle medicine.
        ("gabapentin", "tramadol"), ("oxycodone", "pregabalin"), ("hydrocodone", "pregabalin"),
        ("pregabalin", "tramadol"), ("amitriptyline", "oxycodone"),
        ("amitriptyline", "hydrocodone"), ("oxycodone", "trazodone"),
        ("hydrocodone", "trazodone"), ("mirtazapine", "oxycodone"),
        ("hydrocodone", "mirtazapine"), ("baclofen", "oxycodone"), ("baclofen", "hydrocodone"),
        ("oxycodone", "tizanidine"), ("hydrocodone", "tizanidine"),
        ("cyclobenzaprine", "oxycodone"), ("cyclobenzaprine", "hydrocodone"),
        ("methocarbamol", "oxycodone"), ("hydrocodone", "methocarbamol"),
        # A benzodiazepine with a nerve pain medicine.
        ("alprazolam", "gabapentin"), ("clonazepam", "gabapentin"), ("diazepam", "gabapentin"),
        ("gabapentin", "lorazepam"), ("alprazolam", "pregabalin"), ("clonazepam", "pregabalin"),
        ("diazepam", "pregabalin"), ("lorazepam", "pregabalin"),
        # Serotonin warnings: low-dose amitriptyline or cyclobenzaprine with an antidepressant.
        ("amitriptyline", "sertraline"), ("amitriptyline", "escitalopram"),
        ("amitriptyline", "duloxetine"), ("amitriptyline", "venlafaxine"),
        ("citalopram", "cyclobenzaprine"), ("cyclobenzaprine", "fluoxetine"),
        ("cyclobenzaprine", "paroxetine"), ("cyclobenzaprine", "duloxetine"),
        ("cyclobenzaprine", "venlafaxine"),
        # Heart and blood pressure
        ("clonidine", "metoprolol"), ("carvedilol", "clonidine"), ("atenolol", "clonidine"),
        ("clonidine", "propranolol"), ("diltiazem", "metoprolol"), ("atenolol", "diltiazem"),
        ("albuterol", "carvedilol"), ("carvedilol", "salmeterol"), ("carvedilol", "formoterol"),
        ("digoxin", "diltiazem"), ("apixaban", "clopidogrel"), ("clopidogrel", "rivaroxaban"),
        ("aspirin", "rivaroxaban"), ("fenofibrate", "warfarin"),
        # Weekly methotrexate, seizure and mood medicines
        ("celecoxib", "methotrexate"), ("diclofenac", "methotrexate"),
        ("lamotrigine", "valproate"), ("ethinyl estradiol", "lamotrigine"),
    )
)  # fmt: skip
# UNSOURCED, FOR PHARMACIST REVIEW. The same, unless the profile shows a reason to worry.
# These raise potassium. Not softened with kidney disease, a CrCl below the limit, or a high
# potassium. This also applies to such pairs in OFTEN_INTENDED_PAIRS and HEART_FAILURE_PAIRS.
_ACE_OR_ARB = ("lisinopril", "benazepril", "losartan", "valsartan", "olmesartan", "telmisartan")
RAISES_POTASSIUM = frozenset({"potassium chloride", "triamterene", "spironolactone"})
POTASSIUM_PAIRS = frozenset(frozenset({a, b}) for a in _ACE_OR_ARB for b in RAISES_POTASSIUM)
POTASSIUM_PAIR_MIN_CRCL = 45
POTASSIUM_CONCERN = r"hyperkalemia|high potassium"
# These carry only a general QT warning. Not softened with a rhythm problem or low potassium.
QT_PAIRS = frozenset(
    frozenset(pair)
    for pair in (
        ("citalopram", "quetiapine"), ("citalopram", "hydroxyzine"),
        ("citalopram", "hydroxychloroquine"), ("hydroxychloroquine", "quetiapine"),
        ("hydroxychloroquine", "trazodone"), ("amitriptyline", "hydroxychloroquine"),
        ("hydroxychloroquine", "hydroxyzine"),
    )
)  # fmt: skip
QT_CONCERN = (
    r"arrhythmia|atrial fibrillation|long qt|torsade|hypokalemia|low potassium|heart failure"
)
# Also minor for a new start when the patient has heart failure, where it is standard treatment.
HEART_FAILURE_PAIRS = frozenset(frozenset({a, "spironolactone"}) for a in _ACE_OR_ARB)
# The table's own notes say "major" is probably too strong for these.
SOFTENED_PAIRS = {
    frozenset({"cyclobenzaprine", "sertraline"}): MINOR,
    frozenset({"cyclobenzaprine", "escitalopram"}): MINOR,
    frozenset({"methotrexate", "omeprazole"}): MINOR,
    frozenset({"esomeprazole", "methotrexate"}): MINOR,
    frozenset({"methotrexate", "pantoprazole"}): MINOR,
}
# One dose of fluconazole: lower than the table for warfarin, and logged only for statins.
SINGLE_DOSE_FLUCONAZOLE = {"warfarin": MAJOR, "atorvastatin": None, "simvastatin": None}

# --- Duplication ---

# Products used at one site. The same drug or class by a different route is a separate treatment
# (a nasal spray for allergy with an inhaler for asthma), not a duplicate.
LOCAL_ROUTES = frozenset({"nasal", "inhalation", "topical", "vaginal", "ear", "eye", "rectal"})
# Except NSAID gel with an NSAID by mouth, which is worth a word with the patient.
TOPICAL_WITH_ORAL_SEVERITY = MINOR
# Little of these reaches the blood, so a major interaction row (written for tablets) is minor.
LOW_ABSORPTION_ROUTES = frozenset({"nasal", "topical", "vaginal"})
# Label routes are subcutaneous in the table, but injection into a muscle is also usual.
INTRAMUSCULAR_OK = frozenset({"cyanocobalamin"})

DUPLICATION_SEVERITY = MAJOR
# Tablet strengths (mg) sold without a prescription. A current product of one of these strengths
# is not assumed to be replaced by a prescription for a different strength of the same drug.
OTC_STRENGTHS_MG = {"ibuprofen": (200,), "naproxen": (200, 220), "acetaminophen": (325, 500, 650)}
# Two products sharing an ingredient, with a combined daily dose inside the maximum.
SHARED_INGREDIENT_WITHIN_LIMIT_SEVERITY = MINOR
# Aspirin up to this daily dose (mg) is for the heart, so it does not duplicate an NSAID.
LOW_DOSE_ASPIRIN_MG = 325
# The RxNorm snapshot lists this brand's 500 mg tablet only as XR, but a plain one is also written.
# Without a release word in the text, the release type of these brands is not known.
RELEASE_NOT_IMPLIED_BY_BRAND = ("glucophage", "klor-con", "potassium")
# Words on a current medicine that say who prescribed it. A controlled drug from someone else in a
# new strength is not assumed to be replaced by this prescription.
PRESCRIBER_FIELDS = {
    r"\bdentist|\bdental (?:clinic|office)|\bdr\.? [\w ]*dent": "dent|oral surg",
    r"\bpain (?:clinic|management|mgmt|specialist|center|doctor)": "pain|anesth",
    r"\bpsych(?:iatr\w*)?\b": "psych",
    r"\bneuro(?:log\w*)?\b": "neuro",
    r"\boncolog\w*": "oncol",
    r"\brheum\w*": "rheum",
    r"\bcardiolog\w*": "cardio",
    r"\bortho\w*|\bsurgeon": "ortho|surg",
    r"\burgent care|\bemergency (?:room|department|dept)|\bfrom (?:the )?e[rd]\b": "emerg|urgent",
}  # words on the profile -> the prescriber specialties that match them
OTHER_PRESCRIBER = (
    r"\b(?:dr|doctor|prescriber|provider|clinic|hospital|urgent care|specialist|pain (?:mgmt|"
    r"management|center)|np|psychiatr\w+|dentist|surgeon|neurolog\w+|oncolog\w+|orthop\w+)\b"
)
# Long-acting plus short-acting versions of these are often used together.
LONG_AND_SHORT_ACTING_OK = frozenset({"oxycodone", "tramadol", "amphetamine", "dextroamphetamine"})

# --- Refills and controlled substances ---

# Someone counts as already taking a drug if it is on the profile, or if a fill lasting at least
# this long ran out no more than this many days ago.
ESTABLISHED_MIN_DAYS_SUPPLY = 14
ESTABLISHED_WITHIN_DAYS = 60
# A fill still counts as current for this share of its supply after it should have run out,
# because people often take the last doses a few days late.
LATE_REFILL_FRACTION = 0.1

# Too early at all (the threshold is in policy.json) is major. A controlled drug refilled before
# this share of the last supply should be used is critical, unless the dose has changed.
CONTROLLED_VERY_EARLY_FRACTION = 0.75
EARLY_REFILL_SEVERITY = MAJOR
CONTROLLED_RULE_SEVERITY = MAJOR  # refills not allowed, or dated in the future
# Past the federal six-month limit for Schedule III and IV: cannot legally be filled.
CONTROLLED_EXPIRED_SEVERITY = CRITICAL
# A controlled prescription lasting longer than this many days is questioned.
CONTROLLED_MAX_DAYS = 90
# Specialties that rarely treat with controlled drugs beyond a short course.
LIMITED_SPECIALTIES = ("dent", "oral surg", "podiat", "optomet", "ophthalm", "dermat")
LIMITED_SPECIALTY_MAX_DAYS = 7
VETERINARY = "veterin"

# --- Contraindications. Severity comes from the table except as listed here. ---

# Rows that apply only in part of pregnancy: (first week, severity if the week is not known).
# None as a severity means logged only.
PREGNANCY_FROM_WEEK = {
    "contraindications:ibuprofen:pregnancy": (20, MAJOR),
    "contraindications:naproxen:pregnancy": (20, MAJOR),
    "contraindications:meloxicam:pregnancy": (20, MAJOR),
    "contraindications:aspirin:pregnancy": (27, MAJOR),
    "contraindications:nitrofurantoin:pregnancy-term": (38, MINOR),
    "contraindications:celecoxib-diclofenac:pregnancy": (20, MAJOR),
    "contraindications:sglt2-inhibitors:pregnancy": (14, MAJOR),
}
PREGNANCY_BEFORE_WEEK = {
    "contraindications:metronidazole:pregnancy-first-trimester": (14, None),
    "contraindications:hydroxyzine:pregnancy": (14, MAJOR),
}
LOW_DOSE_ASPIRIN_PREGNANCY_MG = 162  # often prescribed on purpose in pregnancy
# "Starting is not recommended" rows: logged only if the patient already takes the drug.
NEW_START_ONLY = frozenset(
    {"contraindications:metformin:renal-start", "contraindications:dapagliflozin:renal"}
)
# An event at least this many years ago is over, if the date is written next to it. "History of"
# or "s/p" without a date is not enough.
OLD_EVENT_YEARS = 1
_CABG = r"(?:cabg|coronary artery bypass)(?: graft(?:ing)?)?"
_BLEED = r"(?:hemorrhage|hematoma|bleed(?:ing)?|hemorrhagic stroke)"
OLD_EVENT_ROWS = {
    "contraindications:nsaids:cabg": _CABG,
    "contraindications:celecoxib-diclofenac:cabg": _CABG,
    "contraindications:rivaroxaban:active-bleeding": _BLEED,
    "contraindications:statins-2:liver": r"acute liver failure",
    "contraindications:antithrombotics:active-bleeding": _BLEED,
    "contraindications:cyclobenzaprine:cardiac": r"myocardial infarction",
    "contraindications:metformin:acidosis": r"(?:diabetic keto|lactic |metabolic )acidosis",
    "contraindications:opioids:gi-obstruction": r"(?:bowel obstruction|ileus)",
    "contraindications:opioids:respiratory-depression": r"respiratory (?:failure|depression)",
    "contraindications:statins:liver": r"acute liver failure",
}
RECENT_WORDS = (
    r"\b(?:recent(?:ly)?|today|yesterday|tomorrow|last (?:week|month|night)|this (?:week|month)|"
    r"days?|weeks?|wks?|months?|upcoming|scheduled|planned|pending|awaiting|post-?op|"
    r"perioperative|again|redo|repeat|new|now|current(?:ly)?|active(?:ly)?|ongoing)\b"
)
# The heart block row does not apply to first-degree block, or with a working pacemaker.
HEART_BLOCK_ROWS = frozenset(
    {"contraindications:metoprolol:heart-block", "contraindications:beta-blockers-2:heart-block",
     "contraindications:diltiazem-verapamil:heart-block"}
)  # fmt: skip
MILD_HEART_BLOCK = r"\b(?:first|1st)[- ]degree\b"
SERIOUS_HEART_BLOCK = (
    r"\b(?:second|third|2nd|3rd|2:1)\b|complete|mobitz|high[- ]grade|progress|bradycardia|shock|"
    r"sick sinus|decompensated"
)
PACEMAKER_PRESENT = (
    r"\b(?:with|has|have|s/p|status post|after|functioning|working|dual[- ]chamber)"
    r"(?: a| an| functioning| working| permanent| dual[- ]chamber)* pacemaker\b|"
    r"\bpacemaker (?:in place|in situ|placed|implanted|present|placement in|since)\b|"
    r"^(?:permanent |dual[- ]chamber )?pacemaker$|\bpaced rhythm\b"
)
PACEMAKER_DOUBT = (
    r"\b(?:no|not|without|never|awaiting|waiting|pending|needs?|needing|planned|scheduled|refus\w*|"
    r"declin\w*|consider\w*|candidate|evaluat\w*|recommend\w*|discuss\w*|for|until|before|removed|"
    r"removal|explant\w*|fail\w*|malfunction\w*|infected|temporary|if|may|might|will|possible)\b"
)
# Just before the condition: "no history of seizure", "family history of ...".
NOT_THIS_PATIENT = (
    r"(?:\b(?:no|denies|denied|without|negative for|ruled out|rule out|not have|"
    r"family (?:history|hx)|fhx?|(?:mother|father|sister|brother|parent|son|daughter|wife|partner)"
    r"(?:'s)?)\b(?:[ :]+(?:known|prior|past|previous|personal|evidence|signs?|symptoms?|history|hx|"
    r"of|any|current|active|recent|for|has|had|have|with|a|or|and|[a-z]+ (?:or|and)))*[ :]*$)"
)
# UNSOURCED, FOR PHARMACIST REVIEW. Chart abbreviations and synonyms, rewritten in this order to
# the wording used by the condition terms in contraindications.json.
_PAST = r"(?:history of|hx of|hx|h/o|prior|past|previous)"
CONDITION_SYNONYMS = {
    # Terms of the larger table
    r"\b(?:cad|ihd|ischemic heart disease|coronary (?:heart )?disease|cardiac stents?|"
    r"coronary stents?)\b": "coronary artery disease",
    r"\bcva\b|\bcerebral infarct(?:ion)?\b": "stroke",
    r"\bmini-?stroke\b": "transient ischemic attack",
    r"\b(?:pvd|pad)\b|\bperipheral arterial disease\b": "peripheral artery disease",
    r"\bvte\b|\bblood clots?(?: in (?:the )?(?:leg|lung)s?)?\b|\bvenous thromboembolism\b": (
        "deep vein thrombosis"
    ),
    r"(?<!\w)pe(?! ?tubes?)(?!\w)": "pulmonary embolism",
    r"\bfvl\b|\bfactor 5 leiden\b": "factor v leiden",
    r"\b(?:type 1 (?:dm|diabetic)|t1dm?|dm ?(?:type )?1|type i (?:dm|diabetes)|"
    r"juvenile diabetes)\b": "type 1 diabetes",
    r"\baaa\b": "aortic aneurysm",
    r"\b(?:angle[- ]closure|narrow[- ]angles?|closed[- ]angle)(?: glaucoma)?\b": (
        "narrow-angle glaucoma"
    ),
    r"\b(?:poorly controlled|severe|malignant|resistant) (?:htn|hypertension)\b|"
    r"\buncontrolled (?:htn|high blood pressure)\b|\bhypertensive (?:crisis|urgency|emergency)\b": (
        "uncontrolled hypertension"
    ),
    r"\bmigraines? (?:w/ ?|\(?with )(?:visual )?aura\b": "migraine with aura",
    r"\b(?:chronic )?hep ?[abc]\b": "hepatitis",
    r"\b(?:cirrhotic|hepatic cirrhosis)\b": "cirrhosis",
    r"\bbreast ca\b": "breast cancer",
    r"\bmechanical (?:mitral|aortic) valve\b|\bmechanical [am]vr\b": "mechanical heart valve",
    r"\baps\b": "antiphospholipid",
    r"\bwpw\b": "wolff-parkinson-white arrhythmia",
    r"\breactive airway(?:s)?(?: disease)?\b": "asthma",
    r"\burine retention\b|\bunable to void\b": "urinary retention",
    r"\blow calcium\b": "hypocalcemia",
    r"\bhigh calcium\b": "hypercalcemia",
    r"\bhaemo": "hemo",
    r"\bhemorrhaging\b": "hemorrhage",
    # Heart block and slow rhythms
    r"\b1(?:st)?(?: ?\u00b0|[- ](?:degree|deg))(?=[ -])": "first degree",
    r"\b(?:2(?:nd)?|ii)(?: ?\u00b0|[- ](?:degree|deg))(?=[ -])": "second degree",
    r"\b(?:3(?:rd)?|iii)(?: ?\u00b0|[- ](?:degree|deg))(?=[ -])": "third degree",
    r"\b(?:a[-/. ]?v|atrio-?ventricular|complete|heart)[- ](?:heart )?(?:blk|block)\b": (
        lambda m: "complete heart block" if m[0].startswith("complete") else "heart block"
    ),
    r"\bavb\b": "heart block",
    r"\bchb\b": "complete heart block",
    r"\b(?:wenckebach|mobitz)\b(?!.*heart block)": "second degree heart block, mobitz",
    r"\bsss\b|\bsick sinus\b(?! syndrome)|\b(?:sinus|sa) node (?:dysfunction|disease)\b|"
    r"\btachy-?brady(?:cardia)? syndrome\b": "sick sinus syndrome",
    r"\b(?:symptomatic|marked|profound|extreme|significant) (?:sinus )?brady(?:cardia)?\b": (
        "severe bradycardia"
    ),
    r"\b[rl]bbb\b": "bundle branch block",
    # Heart failure
    r"\badhf\b": "decompensated heart failure",
    r"\b(?:congestive )?(?:heart|cardiac) failure\b|\bc?hf(?:[rpm]+ef)?\b": "heart failure",
    r"\b(?:systolic|diastolic) (?:hf|heart failure)\b": "heart failure",
    r"\b(?:low|reduced|depressed) (?:lv)?ef\b|\blv (?:systolic )?dysfunction\b|"
    r"\b(?:lv)?ef\W{0,3}(?:of |is )?(?:[12]\d|3\d|40) ?%": "heart failure",
    r"\b(?:acute(?:ly)?|acute on chronic)(?: decompensated)? heart failure\b|"
    r"\bheart failure[ ,(:-]+(?:acute(?:ly)? )?(?:decompensat\w+|exacerbation|flare)\b|"
    r"\bdecompensated (?:systolic |diastolic |congestive )?heart failure\b|"
    r"\b(?:exacerbation of|worsening) heart failure\b": "decompensated heart failure",
    # Heart attack
    r"\b(?:non-?)?n?(?:st)?-?st[- ]elevation (?:mi|myocardial infarction)\b|\bn?-?stemi\b": (
        "myocardial infarction"
    ),
    r"\b(?:acute |recent )?(?:mi|heart attack|acute coronary syndrome|acs)\b": (
        "myocardial infarction"
    ),
    r"\b(?:old|remote|healed) myocardial infarction\b": "healed infarct",
    # Rhythm
    r"\ba[- ]?fib(?:rillation)?\b|\bpaf\b|\baf\b|\bafrvr\b": "atrial fibrillation",
    r"\b(?:atrial flutter|a[- ]?flutter|p?svt|v[- ]?tach|vt|v[- ]?fib|ventricular tachycardia|"
    r"supraventricular tachycardia|ventricular fibrillation|dysrh?ythmias?|long qt(?: syndrome)?|"
    r"torsades?|irregular heart ?beat|pvcs)\b": "arrhythmia",
    # Thyroid and adrenal
    r"\bhyperthyroid\b|\bgraves'?(?: disease)?\b|\bthyrotoxicosis\b|\bthyroid storm\b|"
    r"\boveractive thyroid\b": "hyperthyroidism",
    r"\baddisons\b": "addison's",
    r"\b(?:adrenal (?:crisis|failure)|hypoadrenalism|(?:adrenocortical|adrenal cortex) "
    r"insufficiency)\b": "adrenal insufficiency",
    # Bleeding
    r"\bgib\b|\b[ul]gib\b|\bgi hem+orrhage\b|\b(?:gastric|stomach|intestinal|rectal|"
    r"esophageal|variceal) (?:bleed(?:ing)?|hemorrhage)\b": "gi bleed",
    r"\bgastrointestinal hemorrhage\b": "gastrointestinal bleed",
    r"\b(?:upper|lower) (?=gi\b|gastrointestinal\b)": "",
    rf"\b({_PAST}) (?:melena|hematemesis|hematochezia|brbpr)\b": r"\1 gi bleed",
    r"\b(?:melena|hematemesis|hematochezia|brbpr|vomiting blood|coffee[- ]ground emesis)\b": (
        "active gi bleed"
    ),
    r"\b(?:hemoptysis|gross hematuria|coughing up blood)\b": "active bleeding",
    r"\b(?:acute|ongoing|current|uncontrolled) "
    r"(?=gi\b|gastrointestinal\b|bleed|hemorrhage|peptic)": "active ",
    r"\b((?:gi|gastrointestinal) bleed(?:ing)?)[ ,(-]+active\b": r"active \1",
    r"\bbleeding[ ,(-]+active\b": "active bleeding",
    r"\bpud\b|\b(?:perforated|gi|esophageal|gastroduodenal) ulcers?\b": "peptic ulcer",
    r"\bich\b|\biph\b|\bintraparenchymal (?:bleed|hemorrhage)\b|\b(?:cerebral|head) "
    r"bleed(?:ing)?\b": "intracranial hemorrhage",
    r"\bsah\b": "subarachnoid hemorrhage",
    r"\bsdh\b": "subdural hematoma",
    r"\bhemorrhagic (?:cva|infarct)\b": "hemorrhagic stroke",
    r"\b(sub(?:arachnoid|dural)|intra(?:cranial|cerebral)) bleed(?:ing)?\b": r"\1 hemorrhage",
    # Bypass surgery
    r"\b(?:heart|coronary|cardiac|aorto-?coronary|double|triple|quadruple|[2-5]-vessel) "
    r"bypass\b(?! graft)": "coronary artery bypass",
    # Metabolic
    r"\bdka\b|\b(?:diabetic )?ketoacidosis\b": "diabetic ketoacidosis",
    r"\bmet(?:ab)? acidosis\b": "metabolic acidosis",
    r"\bhyper-?k\b|\b(?:high|elevated|raised) (?:serum )?(?:potassium|k\+?)(?!\w)": "hyperkalemia",
    # Lungs and bowel
    r"\b(?:resp|respiratory) (?:failure|arrest)\b": "respiratory failure",
    r"\bresp depression\b|\bhypoventilation\b": "respiratory depression",
    r"\b[sl]bo\b|\b(?:intestinal|gi|small bowel|large bowel|colonic) (?:pseudo-?)?obstruction\b|"
    r"\bogilvie\w*\b": "bowel obstruction",
    # Nerves and muscles
    r"\bepileptic\w*\b|\bstatus epilepticus\b": "epilepsy",
    r"\bszs?\b|\bconvulsions?\b|\b(?:grand mal|tonic[- ]clonic)\b": "seizure",
    r"^mg$|\bmyasthenic\b|\bmyasthenia\b(?! gravis)": "myasthenia gravis",
    r"\b(?:raised|elevated|high|increased) icp\b|\bintracranial hypertension\b|\biih\b|"
    r"\bpseudotumor cerebri\b|\b(?:raised|elevated|high) intracranial pressure\b": (
        "increased intracranial pressure"
    ),
    # Liver, kidney, blood and circulation
    r"\b(?:fulminant|acute) (?:hepatic|liver) failure\b|\bfulminant hepatitis\b|\balf\b": (
        "acute liver failure"
    ),
    r"\besld\b|\bend[- ]stage liver disease\b|\bchild[- ]pugh (?:class )?c\b|"
    r"\bdecompensated liver disease\b|\bcirrhosis[^;.]*\b(?:decompensat\w+|ascites|"
    r"encephalopathy|jaundice|varic\w+)": "decompensated cirrhosis",
    r"\banuric\b|\bno urine output\b": "anuria",
    r"\b(?:profound|critical|life-threatening) anemia\b": "severe anemia",
    r"^(?:acute )?shock$|\b(?:septic|hypovolemic|circulatory) shock\b|"
    r"\b(?:circulatory|cardiovascular) collapse\b": ("circulatory failure"),
    r"\bhae\b|\bangio-?(?:neurotic )?[- ]?o?edema\b|\bquincke\w* edema\b": "angioedema",
}
# UNSOURCED. Values written among the conditions that stand for a condition term:
# (pattern with one number, "below" or "at least", limit, condition term).
CONDITION_VALUES = (
    (r"\b(?:hr|heart rate|pulse)\b\D{0,12}(\d{2,3})\b", "below", 50, "severe bradycardia"),
    (
        r"\bbrady\w*\b[^\d;]{0,15}(\d{2})(?:s|bpm)?\b(?! ?(?:%|/|y))",
        "below",
        50,
        "severe bradycardia",
    ),
    (r"\b(?:potassium|k\+?)[ :=(]+(?:of |is |level )?(\d\.\d)\b", "at least", 5.5, "hyperkalemia"),
    (
        r"\b(?:hgb|hb|hemoglobin)\b[^\d;]{0,8}(\d{1,2}(?:\.\d)?)\b(?! ?%)",
        "below",
        7,
        "severe anemia",
    ),
)
# Pregnancy written as free text among the conditions, and phrases that do not mean pregnant.
_WEEKS = r"\d{1,2}(?: ?\d/7)? ?-?(?:weeks?|wks?|w)(?:\b|(?=\d|ga\b))(?! ?(?:ago|old|post|pp|after))"
PREGNANCY_WORDS = (
    r"\bpregnan|\bprenatal|\bgestation|\btrimester|\bgravid\b|\bprimigravida|\bantenatal|"
    r"\bantepartum|\bexpecting\b(?! (?:to|relief|improvement))|\b\d{1,2} ?w ?\d ?d\b"
)
# Obstetric shorthand. "G2P2" alone is history; with a number of weeks it is a current pregnancy.
PREGNANCY_SHORTHAND = (
    r"\bs?iup\b|\bega\b|\b(?:edd|edc|due date)\b|\b\d{1,2} ?(?:weeks?|wks?|w)? ?ga\b|"
    r"\bga (?:of )?\d{1,2}(?!\d)|"
    rf"\bg ?\d+ ?,?(?: ?p ?[\d-]+| ?p\d{{4}})?\b[^;.]*?\b{_WEEKS}|"
    rf"\bgravida ?\d\b[^;.]*?\b{_WEEKS}|\b{_WEEKS}[^;.]*\bg\d+ ?p\d|"
    r"\bob (?:patient|pt|care)\b"
)
# These end a pregnancy, unless the text also says "now".
NOT_SHORTHAND = (
    r"^(?!.*\b(?:now|current(?:ly)?)\b).*\b(?:post-?\s?partum|pp|delivered|breast-?\s?feeding|"
    r"lactating|menopaus\w*|demise|ectopic|stillbirth)\b"
)
NOT_PREGNANT_WORDS = (
    r"pregnancy (?:prevention|test(?:ing)?(?: (?:is |was )?negative)?|loss|ruled out|counseling|"
    r"planning)|(?:prevent(?:ing|ion of)?|avoid(?:ing)?|not|never|no|denies|negative|planning|"
    r"trying for|risk of|against|before|if|ectopic|partner(?:'s)?(?: is)?|wife(?:'s)?(?: is)?)"
    r"(?: (?:a|any|current|currently|being|becoming|known|for))* (?:pregnan\w*|gestation\w*)|"
    r"(?:history of|hx of|h/o|prior|previous|past|last|post|since)[ -](?:[a-z]+ )?"
    r"(?:pregnan\w*|gestation\w*|iup)|"
    r"(?:pregnan\w*|iup|gestational diabetes) (?:(?:in|of) )?(?:19|20)\d\d|"
    r"(?<!planned )(?<!scheduled )\bdeliver(?:y|ed)(?: at| @)? \d+ ?w\w*|"
    r"\b(?:sabs?|tabs?|eabs?|miscarriages?|abortions?)(?: at \d+ ?w\w*)?(?: x ?\d)?"
)
COUNSEL_PREGNANCY_AGES = (12, 55)  # women given pregnancy warnings when status is not recorded

# --- Quantity ---

# Quantity compared with what the directions need for the written duration.
QUANTITY_SHORT_RATIO = 0.9
QUANTITY_OVER_RATIO = 1.25
LIQUID_OVER_RATIO = 2.0  # bottles are dispensed whole
# With no written duration, a supply longer than this is probably a quantity error.
MAX_DAYS_SUPPLY = 190

# --- Facts in free text ---

# Statements that a drug is not being taken, so it is not a current medicine.
NOT_TAKEN = (
    r"\b(?:stop\w*|discontinu\w*|d/c|dc'd|no longer|not (?:on|taking)|denies|avoid\w*|instead|"
    r"replac\w*|switch\w*|(?<!dose )chang\w*(?! \w+ dose)|fail\w*|tried|previous\w*|former\w*|"
    r"finished|completed|if|unless|do not|don't|never|held|holding|interactions? (?:with|between)|"
    r"substitut\w*|"
    r"induced|toxicity|overdose|poisoning|cough (?:from|with|on|due)|"
    r"(?:ace|acei|inhibitor|\w+pril) cough|intoleran\w*|resistan\w*|all?erg\w*|anaphyla\w*|"
    r"hypersens\w*|(?:rash|hives) (?:to|from|with|after|on|while)|"
    r"aspirin[- ](?:induced|exacerbated|sensitive))\b"
)
# "Penicillin allergy, takes warfarin" and "penicillin allergy on warfarin" hold two facts.
NOW_TAKING = (
    r"\b(?:(?:currently|also|and|but|pt|patient) )*(?<!while )(?:on|takes|taking|uses|using) "
)
# "Allergy" as a diagnosis or a reason for treatment, not a reaction to a medicine.
ALLERGY_AS_DIAGNOSIS = (
    r"\ball?ergic (?:rhinitis|conjunctivitis|asthma|dermatitis|sinusitis|eczema|bronch\w+)|"
    r"\b(?:seasonal|environmental|pet|dust|pollen|spring|fall|nasal|skin|eye)(?: \w+)? "
    r"allerg\w+(?! (?:to|from)\b)|"
    r"\bfor (?:\w+ )?allerg(?:y|ies)\b|"
    r"\ball?ergy (?:relief|shots?|medicines?|medication|meds?|pills?|injections?|immunotherapy|"
    r"testing|clinic|history|list|info\w*)\b(?! ?[:-])|"
    r"\ball?erg(?:y|ies) (?:list )?(?:reviewed|updated|verified|checked|confirmed)"
)
ALLERGY_WORDS = (
    r"\ball?erg\w*|\banaphyla\w*|\bhypersensitiv\w*|\bintoleran\w*|\baspirin[- ](?:induced|"
    r"exacerbated|sensitive)\b|\bhives (?:to|from|with|after|(?:while )?on)\b|"
    r"\breact(?:ed|ions?|s)? (?:to|from|with|after)\b|"
    r"\brash (?:to|from|with|after|(?:while )?on)\b|"
    r"\bswell\w* (?:up )?(?:to|from|with|after)\b"
)
NO_ALLERGY_WORDS = r"\b(?:nkda|nka|(?:no|denies|not)\b[^,;.]*\b(?:all?erg|hypersens|intoler)\w*)"
# The word after "allergic to", or before "allergy", when it is not a name that is known.
ALLERGIC_TO = (
    r"\ball?erg(?:ic|y|ies|ico|ica|ique|isch) (?:to|a|al|a la|aux?|gegen) (?:the )?([\w-]+)",
    r"\ball?erg(?:y|ies) ?: ?([\w-]+)",
    r"([a-z][\w-]+) all?erg(?:y|ic)\b",
)
NOT_ALLERGENS = frozenset(
    "check verify confirm review see update ask discuss new other multiple many several "
    "unspecified possible suspected documented listed recorded this that his her their "
    "pt's patient's have bee wasp insect sting stings venom strong serious "
    "life-threatening is are none unknown no".split()
)
