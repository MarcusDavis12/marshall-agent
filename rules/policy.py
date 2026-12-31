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
  - an unknown medicine is on the profile and the new drug is in HIGH_RISK_DRUGS
  - an unknown allergy is on the profile and the new drug belongs to an allergy class
Otherwise it is written to the audit log and mentioned in the rationale, but is not a finding:
  - kidney function not recorded for anyone else
  - an unknown medicine alongside a lower-risk drug, or a harmless one (LOW_RISK_UNLISTED)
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
        "stevens", r"sjs\b", "epidermal necrolysis", r"ten\b", r"dress\b", "blister", "hypotension",
        "passed out", "collapse", "serum sickness", "hemolytic",
    ),
    "immediate": ("hives", "urticaria"),
    "mild": ("rash", "itch", "pruritus", "redness", "flush"),
    "intolerance": (
        "nausea", "vomit", "upset stomach", "stomach", "gi upset", "gi intolerance", "diarrhea",
        "constipation", "headache", "dizz", "drows", "sleepy", "sedation", "fatigue", "cough",
        "jitter", "dry mouth", "yeast infection", "intolerance", "side effect", "heartburn",
        "muscle ache", "muscle pain", "myalgia", "insomnia",
    ),
}  # fmt: skip
# Itching from an opioid is usually a side effect, not an allergy.
OPIOID_INTOLERANCE = ("itch", "pruritus")
# An ACE-inhibitor cough is not an allergy, but it will probably come back, so it is noted.
ACE_COUGH_SEVERITY = MINOR
# Allergies that say nothing about any drug in the tables. No finding is made for them.
UNRELATED_ALLERGENS = (
    "latex", "peanut", "nut", "shellfish", "fish", "egg", "milk", "dairy", "soy", "wheat",
    "gluten", "strawberry", "pollen", "ragweed", "grass", "dust", "mold", "cat", "dog", "bee",
    "wasp", "venom", "insect", "adhesive", "tape", "nickel", "iodine", "contrast", "seasonal",
    "vancomycin", "lidocaine", "novocaine", "gentamicin", "neomycin", "insulin", "food", "dye",
    "perfume", "environmental", "sesame", "banana", "avocado", "kiwi",
)  # fmt: skip
NO_ALLERGY = ("nkda", "nka", "none", "no known", "no drug allerg", "denies")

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
# Unlisted medicines that are not worth stopping a prescription for.
LOW_RISK_UNLISTED = (
    "vitamin", "multivitamin", "calcium", "cetirizine", "zyrtec", "loratadine", "claritin",
    "fexofenadine", "allegra", "famotidine", "pepcid", "docusate", "colace", "senna", "miralax",
    "polyethylene glycol", "fluticasone", "flonase", "biotin", "probiotic", "melatonin",
    "artificial tears", "latanoprost", "saline", "glucosamine",
)  # fmt: skip
# Prescribed drugs for which an unidentified medicine on the profile must be identified first.
HIGH_RISK_DRUGS = frozenset(
    {"warfarin", "methotrexate", "lithium", "digoxin", "apixaban", "sildenafil", "nitroglycerin",
     "clarithromycin", "oxycodone", "hydrocodone", "tramadol", "alprazolam"}
)  # fmt: skip

# --- Dose ---

# Small overdoses of these can cause serious harm.
HIGH_ALERT_DRUGS = frozenset(
    {"warfarin", "methotrexate", "lithium", "digoxin", "apixaban", "clopidogrel", "oxycodone",
     "hydrocodone", "tramadol", "alprazolam",  "levothyroxine", "acetaminophen"}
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
                "nephropathy")  # fmt: skip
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
# Two products sharing an ingredient, with a combined daily dose inside the maximum.
SHARED_INGREDIENT_WITHIN_LIMIT_SEVERITY = MINOR
# Aspirin up to this daily dose (mg) is for the heart, so it does not duplicate an NSAID.
LOW_DOSE_ASPIRIN_MG = 325
# Long-acting plus short-acting versions of these are often used together.
LONG_AND_SHORT_ACTING_OK = frozenset({"oxycodone", "tramadol", "amphetamine", "dextroamphetamine"})

# --- Refills and controlled substances ---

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
# A condition matching one of these is not the situation the row warns about.
CONDITION_EXCEPTIONS = {
    "contraindications:metoprolol:heart-block": r"first[- ]degree|1st[- ]degree|pacemaker|paced",
    "contraindications:nsaids:cabg": r"history|hx|h/o|s/p|years? ago|remote|\b(?:19|20)\d\d\b",
}
# Before the condition, in the same phrase: "no history of seizure", "family history of ...".
NOT_THIS_PATIENT = r"\b(?:no|not|denies|without|negative for|family history|fhx)\b[^,;.]*$"
CONDITION_SYNONYMS = {
    r"\ba[- ]?fib\b": "atrial fibrillation",
    r"\bpud\b": "peptic ulcer",
    r"\bhf[rp]ef\b": "heart failure",
    r"\bgi hemorrhage\b": "gi bleed",
    r"\bgastrointestinal hemorrhage\b": "gastrointestinal bleed",
    r"\brecent mi\b": "recent myocardial infarction",
    r"\brecent heart attack\b": "recent myocardial infarction",
    r"\bepileptic\b": "epilepsy",
}
COUNSEL_PREGNANCY_AGES = (12, 55)  # women given pregnancy warnings when status is not recorded

# --- Quantity ---

# Quantity compared with what the directions need for the written duration.
QUANTITY_SHORT_RATIO = 0.9
QUANTITY_OVER_RATIO = 1.25
LIQUID_OVER_RATIO = 2.0  # bottles are dispensed whole
# With no written duration, a supply longer than this is probably a quantity error.
MAX_DAYS_SUPPLY = 190
