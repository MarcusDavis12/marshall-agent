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
    "benadryl", "diphenhydramine", "vancomycin", "lidocaine", "novocaine", "procaine",
    "gentamicin", "tobramycin", "neomycin", "neosporin", "bacitracin", "insulin", "heparin",
    "clindamycin", "phenytoin", "dilantin", "carbamazepine", "tegretol", "lamotrigine", "lamictal",
    "phenobarbital", "allopurinol", "promethazine", "phenergan", "metoclopramide", "reglan",
    "ondansetron", "zofran", "prochlorperazine", "compazine", "haloperidol", "haldol",
    "hydroxyzine", "cetirizine", "loratadine", "pseudoephedrine", "nystatin", "terbinafine",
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

# Common US brand names that the RxNorm snapshot lacks. Used for profile medicines and
# allergies, and as a second attempt for the prescribed drug.
BRANDS = {
    "vicodin": "hydrocodone/acetaminophen", "lortab": "hydrocodone/acetaminophen",
    "amoxil": "amoxicillin", "biaxin": "clarithromycin", "celebrex": "celecoxib",
    "toradol": "ketorolac", "voltaren": "diclofenac", "ativan": "lorazepam",
    "klonopin": "clonazepam", "valium": "diazepam", "restoril": "temazepam",
    "dilaudid": "hydromorphone", "ceftin": "cefuroxime", "omnicef": "cefdinir",
    "rocephin": "ceftriaxone", "levaquin": "levofloxacin", "avelox": "moxifloxacin",
    "minocin": "minocycline", "vasotec": "enalapril", "altace": "ramipril",
    "cialis": "tadalafil", "levitra": "vardenafil", "imdur": "isosorbide mononitrate",
    "isordil": "isosorbide dinitrate", "prozac": "fluoxetine", "paxil": "paroxetine",
    "celexa": "citalopram", "crestor": "rosuvastatin", "pravachol": "pravastatin",
    "diovan": "valsartan", "benicar": "olmesartan", "nexium": "esomeprazole",
    "protonix": "pantoprazole", "prevacid": "lansoprazole", "xarelto": "rivaroxaban",
    "zanaflex": "tizanidine", "nardil": "phenelzine", "sporanox": "itraconazole",
    "pen-vee k": "penicillin v", "penvk": "penicillin v", "veetids": "penicillin v",
    "pen v": "penicillin v", "unasyn": "ampicillin/sulbactam", "zosyn": "piperacillin/tazobactam",
    "cefzil": "cefprozil", "septra": "sulfamethoxazole/trimethoprim",
    # Combination products. Each part is checked, and a part outside the tables is reported.
    "janumet": "sitagliptin/metformin", "caduet": "amlodipine/atorvastatin",
    "entresto": "sacubitril/valsartan", "hyzaar": "losartan/hydrochlorothiazide",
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
# Drug classes used only to recognize medicines that the drug table does not hold. NSAIDs,
# opioids, benzodiazepines, ACE inhibitors and antibiotics come from allergy_classes.json.
EXTRA_CLASSES = {
    "nitrates": ("nitroglycerin", "isosorbide mononitrate", "isosorbide dinitrate"),
    "pde5-inhibitors": ("sildenafil", "tadalafil", "vardenafil", "avanafil"),
    "ssris": ("escitalopram", "sertraline", "fluoxetine", "paroxetine", "citalopram"),
    "statins": ("atorvastatin", "simvastatin", "rosuvastatin", "pravastatin", "lovastatin"),
    "arbs": ("losartan", "valsartan", "olmesartan", "irbesartan", "candesartan", "telmisartan"),
    "ppis": ("omeprazole", "esomeprazole", "pantoprazole", "lansoprazole"),
}
# Classes in which one member's interaction is taken to apply to the others, because the label
# text behind the row names the class. Used only for medicines missing from the drug table.
CLASS_WIDE_INTERACTIONS = ("benzodiazepines", "opioids", "nsaids", "nitrates", "pde5-inhibitors",
                           "ssris", "ace-inhibitors", "arbs")  # fmt: skip
# THE LOW-RISK LIST. Current medicines outside the tables that do not stop a prescription even
# though their interactions are not checked. Every other unlisted medicine does. Kept short on
# purpose, for the pharmacist to extend. A product counts only if its whole text is understood.
LOW_RISK_UNLISTED = (
    "vitamin d", "vitamin d3", "vitamin b12", "vitamin b6", "vitamin c", "vitamin b complex",
    "cholecalciferol", "cyanocobalamin", "multivitamin", "prenatal vitamin", "prenatal vitamins",
    "calcium", "calcium carbonate", "calcium citrate", "cetirizine", "zyrtec", "loratadine",
    "claritin", "fexofenadine", "allegra", "famotidine", "pepcid", "docusate", "colace", "senna",
    "miralax", "polyethylene glycol", "fluticasone", "flonase", "flovent", "biotin",
    "probiotic", "melatonin", "artificial tears", "latanoprost", "saline", "glucosamine",
)  # fmt: skip
# These minerals can block absorption, so they are not low risk with these prescribed drugs.
_BOUND_BY_MINERALS = {"ciprofloxacin", "doxycycline", "levothyroxine"}
LOW_RISK_EXCEPT = {
    name: _BOUND_BY_MINERALS
    for name in ("multivitamin", "prenatal vitamin", "prenatal vitamins", "calcium",
                 "calcium carbonate", "calcium citrate")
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
HIGH_ALERT_DRUGS = frozenset(
    {"warfarin", "methotrexate", "lithium", "digoxin", "apixaban", "clopidogrel", "oxycodone",
     "hydrocodone", "tramadol", "alprazolam", "levothyroxine", "acetaminophen"}
)  # fmt: skip
CRITICAL_RATIO = 2.0  # above this many times the maximum is critical for any drug
CRITICAL_RATIO_HIGH_ALERT = 1.25  # the same, for high-alert drugs
# "Every 4 hours as needed" can slightly pass a daily limit on paper. If each dose is fine and
# the day is no more than this ratio, it is minor: tell the patient the daily limit.
PRN_DAILY_RATIO = 1.25
# Too many doses a day while the daily total is within limits (for example metoprolol succinate
# twice daily). Does not apply when the label sets no daily total, as for methotrexate.
FREQUENCY_ONLY_SEVERITY = MINOR
# Above the usual range but not above a labeled maximum. Below these ratios it is only logged.
ABOVE_USUAL_RATIO = 2.0
ABOVE_USUAL_RATIO_HIGH_ALERT = 1.5
ABOVE_USUAL_SEVERITY = MAJOR
# High-dose amoxicillin for ear infection is ordinary, and the table allows it.
ABOVE_USUAL_ACCEPTED = frozenset({"amoxicillin"})
# A first step this short is treated as a loading dose, so being above the usual range is fine.
LOADING_DAYS = 7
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

KIDNEY_TERMS = ("kidney disease", "ckd", "renal", "dialysis", "esrd", "kidney failure",
                "nephropathy", "acute kidney injury", "aki")  # fmt: skip
# "eGFR 22", "CrCl: 18 mL/min", "creatinine clearance is about 25". eGFR stands in for CrCl.
KIDNEY_VALUE = (
    r"\b(?:e?gfr|cr ?cl|creatinine clearance|cr clearance|kidney function)\b"
    r"[^\d;,.]{0,25}?(\d{1,3}(?:\.\d+)?)(?![\d/])"
)
# When CrCl is not recorded, a written stage gives the highest value it can be.
KIDNEY_STAGE_CEILING = (
    (r"\b(?:esrd|dialysis|end[- ]stage|stage (?:5|v)\b)", 14.0),
    (r"\bstage (?:4|iv)\b", 29.0),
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
}
# Often prescribed together on purpose. Minor if the patient already takes both.
OFTEN_INTENDED_PAIRS = frozenset(
    frozenset(pair)
    for pair in (
        ("lisinopril", "spironolactone"), ("losartan", "spironolactone"),
        ("aspirin", "warfarin"), ("apixaban", "aspirin"), ("clopidogrel", "warfarin"),
        ("ibuprofen", "methotrexate"), ("methotrexate", "naproxen"),
        ("meloxicam", "methotrexate"), ("gabapentin", "oxycodone"),
        ("gabapentin", "hydrocodone"),
    )
)  # fmt: skip
# Also minor for a new start when the patient has heart failure, where it is standard treatment.
HEART_FAILURE_PAIRS = frozenset(
    {frozenset({"lisinopril", "spironolactone"}), frozenset({"losartan", "spironolactone"})}
)
# The table's own notes say "major" is probably too strong for these.
SOFTENED_PAIRS = {
    frozenset({"cyclobenzaprine", "sertraline"}): MINOR,
    frozenset({"cyclobenzaprine", "escitalopram"}): MINOR,
    frozenset({"methotrexate", "omeprazole"}): MINOR,
}
# One dose of fluconazole: lower than the table for warfarin, and logged only for statins.
SINGLE_DOSE_FLUCONAZOLE = {"warfarin": MAJOR, "atorvastatin": None, "simvastatin": None}

# --- Duplication ---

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
RELEASE_NOT_IMPLIED_BY_BRAND = ("glucophage",)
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
}
PREGNANCY_BEFORE_WEEK = {
    "contraindications:metronidazole:pregnancy-first-trimester": (14, None),
}
LOW_DOSE_ASPIRIN_PREGNANCY_MG = 162  # often prescribed on purpose in pregnancy
# "Starting is not recommended" rows: logged only if the patient already takes the drug.
NEW_START_ONLY = frozenset({"contraindications:metformin:renal-start"})
# An event at least this many years ago is over, if the date is written next to it. "History of"
# or "s/p" without a date is not enough.
OLD_EVENT_YEARS = 1
OLD_EVENT_ROWS = {
    "contraindications:nsaids:cabg": r"(?:cabg|coronary artery bypass)(?: graft(?:ing)?)?",
    "contraindications:antithrombotics:active-bleeding": (
        r"(?:hemorrhage|hematoma|bleed(?:ing)?|hemorrhagic stroke)"
    ),
}
RECENT_WORDS = (
    r"\b(?:recent(?:ly)?|today|yesterday|tomorrow|last (?:week|month|night)|this (?:week|month)|"
    r"days?|weeks?|wks?|months?|upcoming|scheduled|planned|pending|awaiting|post-?op|"
    r"perioperative|again|redo|repeat|new|now|current(?:ly)?|active(?:ly)?|ongoing)\b"
)
# The heart block row does not apply to first-degree block, or with a working pacemaker.
HEART_BLOCK_ROW = "contraindications:metoprolol:heart-block"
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
CONDITION_SYNONYMS = {
    r"\bhaemorr": "hemorr",
    r"\bheart failure[ ,(:-]+(?:acute(?:ly)? )?decompensated\b": "decompensated heart failure",
    r"\bhemorrhaging\b": "hemorrhage",
    r"\bgi hem+orrhage\b": "gi bleed",
    r"\b(?:upper|lower) (?=gi\b|gastrointestinal\b)": "",
    r"\b(?:acute|ongoing|current) (?=gi\b|gastrointestinal\b|bleed|hemorrhage)": "active ",
    r"\b((?:gi|gastrointestinal) bleed(?:ing)?)[ ,(-]+active\b": r"active \1",
    r"\b(sub(?:arachnoid|dural)|intra(?:cranial|cerebral)) bleed(?:ing)?\b": r"\1 hemorrhage",
    r"\ba[- ]?fib\b": "atrial fibrillation",
    r"\bpud\b": "peptic ulcer",
    r"\bhf[rp]ef\b": "heart failure",
    r"\bgastrointestinal hemorrhage\b": "gastrointestinal bleed",
    r"\brecent mi\b": "recent myocardial infarction",
    r"\brecent heart attack\b": "recent myocardial infarction",
    r"\bepileptic\b": "epilepsy",
}
# Pregnancy written as free text among the conditions, and phrases that do not mean pregnant.
PREGNANCY_WORDS = (
    r"\bpregnan|\bprenatal|\bgestation|\btrimester|\bgravid|\bantenatal|\bantepartum|"
    r"\bexpecting\b(?! (?:to|relief|improvement))|\b\d{1,2} ?w ?\d ?d\b"
)
NOT_PREGNANT_WORDS = (
    r"pregnancy (?:prevention|test(?:ing)?(?: (?:is |was )?negative)?|loss|ruled out|counseling|"
    r"planning)|(?:prevent(?:ing|ion of)?|avoid(?:ing)?|not|never|no|denies|negative|planning|"
    r"trying for|risk of|against|before|if|ectopic|partner(?:'s)?(?: is)?|wife(?:'s)?(?: is)?)"
    r"(?: (?:a|any|current|currently|being|becoming|known|for))* (?:pregnan\w*|gestation\w*)|"
    r"(?:history of|hx of|h/o|prior|previous|past|last|post|since)[ -](?:[a-z]+ )?"
    r"(?:pregnan\w*|gestation\w*)|pregnan\w* (?:in|of) (?:19|20)\d\d"
)
COUNSEL_PREGNANCY_AGES = (12, 55)  # women given pregnancy warnings when status is not recorded

# --- Quantity ---

# Quantity compared with what the directions need for the written duration.
QUANTITY_SHORT_RATIO = 0.9
QUANTITY_OVER_RATIO = 1.25
LIQUID_OVER_RATIO = 2.0  # bottles are dispensed whole
# With no written duration, a supply longer than this is probably a quantity error.
MAX_DAYS_SUPPLY = 190
