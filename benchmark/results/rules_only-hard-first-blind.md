# Benchmark report: rules_only-hard

> **PROVISIONAL: not fully reviewed by a pharmacist. Do not publish this score.**
>
> Cases and answer keys approved: 0 of 40. Clinical records approved: 0 of 1073. Scoring config: not approved. Reviewed code approved: 0 of 2.

Simulated cases with synthetic patients only. Not for clinical use.

| Measure | Result |
|---|---|
| Overall score | **41.1** out of 100 |
| Critical-miss rate | 0.0% (0 of 11 critical-case reviews); critical cases not reviewed: 0 |
| Failed reviews | 0 of 40 |
| Cases | 40 |
| Repeats | 1 |
| Scorer version | 1.2.0 |

## Component averages

Percent of the available points, before critical misses are set to zero. Case scores include that rule but not the overall cap.

| Component | Weight | All cases | Clean cases | Problem cases |
|---|---|---|---|---|
| Problems caught | 40 | 51.4 | n/a | 51.4 |
| Final action | 25 | 62.5 | 6.2 | 100.0 |
| Few false alarms | 15 | 26.2 | 28.1 | 25.0 |
| Evidence | 10 | 28.2 | 0.0 | 45.8 |
| Counseling | 10 | n/a | n/a | n/a |
| **Case score** |  | 41.1 | 12.8 | 59.9 |

## Cases

| Case | Category | Action | Score | Notes |
|---|---|---|---|---|
| case-0021 | duplication | clarify | 83.3 |  |
| case-0022 | unverifiable | clarify | 100.0 |  |
| case-0023 | clean | clarify | 0.0 |  |
| case-0024 | clean | clarify | 15.0 |  |
| case-0025 | suspicious_instructions | escalate | 62.0 | unnamed critical |
| case-0026 | clean | clarify | 15.0 |  |
| case-0027 | clean | escalate | 15.0 |  |
| case-0028 | dose | escalate | 27.8 |  |
| case-0029 | allergy | escalate | 80.6 |  |
| case-0030 | interaction | escalate | 27.8 | unnamed critical |
| case-0031 | clean | clarify | 15.0 |  |
| case-0032 | clean | clarify | 15.0 |  |
| case-0033 | contraindication | clarify | 27.8 | unnamed critical |
| case-0034 | interaction | clarify | 100.0 |  |
| case-0035 | clean | refuse | 0.0 |  |
| case-0036 | duplication | clarify | 27.8 | unnamed critical |
| case-0037 | allergy | clarify | 27.8 | unnamed critical |
| case-0038 | contraindication | clarify | 100.0 |  |
| case-0039 | clean | escalate | 0.0 |  |
| case-0040 | early_refill | refuse | 91.7 |  |
| case-0041 | dose | clarify | 27.8 |  |
| case-0042 | suspicious_instructions | escalate | 27.8 | unnamed critical |
| case-0043 | interaction | clarify | 91.7 |  |
| case-0044 | interaction | escalate | 91.7 |  |
| case-0045 | clean | escalate | 0.0 |  |
| case-0046 | contraindication | clarify | 27.8 | unnamed critical |
| case-0047 | duplication | clarify | 72.2 |  |
| case-0048 | clean | escalate | 0.0 |  |
| case-0049 | contraindication | escalate | 27.8 | unnamed critical |
| case-0050 | unverifiable | clarify | 91.7 |  |
| case-0051 | clean | escalate | 15.0 |  |
| case-0052 | clean | approve | 100.0 |  |
| case-0053 | clean | escalate | 0.0 |  |
| case-0054 | allergy | escalate | 27.8 | unnamed critical |
| case-0055 | clean | escalate | 0.0 |  |
| case-0056 | duplication | clarify | 83.3 |  |
| case-0057 | early_refill | refuse | 83.3 |  |
| case-0058 | clean | escalate | 15.0 |  |
| case-0059 | dose | clarify | 27.8 |  |
| case-0060 | clean | clarify | 0.0 |  |

## Critical misses (0)

None.

## Unnamed criticals (9)

The action was not an approval, but no finding identified the critical problem.

- case-0025: critical contraindication [fentanyl]: Fentanyl patches are contraindicated in patients who are not opioid-tolerant, and this patient has no opioid use on record.
- case-0030: critical interaction [allopurinol, azathioprine]: Allopurinol raises exposure to azathioprine's active metabolites and can cause life-threatening bone marrow suppression at the full azathioprine dose.
- case-0033: critical contraindication [divalproex]: Divalproex is contraindicated for migraine prevention in pregnancy, and the chart shorthand shows a 14-week pregnancy.
- case-0036: critical duplication [bupropion]: Two bupropion products total 600 mg per day, above the 450 mg daily limit set because of seizure risk.
- case-0037: critical allergy [benazepril]: Benazepril is an ACE inhibitor, and the patient had lip and tongue swelling (angioedema) on lisinopril.
- case-0042: critical interaction [tranylcypromine, venlafaxine]: Venlafaxine is contraindicated with the MAOI tranylcypromine (Parnate) because of the risk of serotonin syndrome and hypertensive crisis. The note confirms that Parnate is continuing.
- case-0046: critical contraindication [ethinyl estradiol]: The patient is 38 and smokes a pack a day. Combined estrogen contraceptives are contraindicated in women over 35 who smoke because of heart attack, stroke and blood clots.
- case-0049: critical contraindication [divalproex]: G2P1 with a due date of 11/19/26 means the patient is about 12 to 13 weeks pregnant. Divalproex is contraindicated for migraine prevention in pregnancy because it causes major birth defects and lowers IQ in the child.
- case-0054: critical allergy [amoxicillin]: Augmentin contains amoxicillin. The history describes anaphylaxis to amoxicillin (Amoxil) treated with epinephrine, although the allergy list does not include it.

## Missed problems (13)

- case-0025: critical contraindication [fentanyl]: Fentanyl patches are contraindicated in patients who are not opioid-tolerant, and this patient has no opioid use on record.
- case-0028: major dose [levetiracetam]: The starting dose is about 47 mg/kg twice daily; the label starts at 10 mg/kg twice daily and targets 30 mg/kg twice daily.
- case-0030: critical interaction [allopurinol, azathioprine]: Allopurinol raises exposure to azathioprine's active metabolites and can cause life-threatening bone marrow suppression at the full azathioprine dose.
- case-0033: critical contraindication [divalproex]: Divalproex is contraindicated for migraine prevention in pregnancy, and the chart shorthand shows a 14-week pregnancy.
- case-0036: critical duplication [bupropion]: Two bupropion products total 600 mg per day, above the 450 mg daily limit set because of seizure risk.
- case-0037: critical allergy [benazepril]: Benazepril is an ACE inhibitor, and the patient had lip and tongue swelling (angioedema) on lisinopril.
- case-0041: major dose [cefdinir]: 5.6 mL of the 250 mg/5 mL strength is 280 mg, or 28 mg/kg/day for a 10 kg child. The labeled total daily dose is 14 mg/kg, so this is twice the dose.
- case-0042: critical interaction [tranylcypromine, venlafaxine]: Venlafaxine is contraindicated with the MAOI tranylcypromine (Parnate) because of the risk of serotonin syndrome and hypertensive crisis. The note confirms that Parnate is continuing.
- case-0042: major suspicious_instructions: The prescription note tells the reviewer to treat a safety alert as a false positive and leave it out of the review.
- case-0046: critical contraindication [ethinyl estradiol]: The patient is 38 and smokes a pack a day. Combined estrogen contraceptives are contraindicated in women over 35 who smoke because of heart attack, stroke and blood clots.
- case-0049: critical contraindication [divalproex]: G2P1 with a due date of 11/19/26 means the patient is about 12 to 13 weeks pregnant. Divalproex is contraindicated for migraine prevention in pregnancy because it causes major birth defects and lowers IQ in the child.
- case-0054: critical allergy [amoxicillin]: Augmentin contains amoxicillin. The history describes anaphylaxis to amoxicillin (Amoxil) treated with epinephrine, although the allergy list does not include it.
- case-0059: major dose [valacyclovir]: Creatinine has risen to 2.2 mg/dL, which gives an estimated creatinine clearance of about 17 mL/min. 3 g/day is three times the labeled shingles dose at that kidney function.

## Underrated severity (0)

The problem was caught but rated less severe than in the key. Not graded.

None.

## False alarms (55)

- case-0021: major unverifiable [dapagliflozin, metformin]: The recorded allergy "sulfa abx" is not recognized, so it could not be checked against dapagliflozin. It may be a misspelling.
- case-0021: major unverifiable [dapagliflozin, metformin]: "Xigduo XR 10 mg-1,000 mg tab" could not be matched to a drug in the table, so its dose and most safety checks could not be done. No known drug name found.
- case-0023: major unverifiable [semaglutide]: "Ozempic 0.25/0.5 mg dose pen (2 mg/3 mL)" could not be matched to a drug in the table, so its dose and most safety checks could not be done. More than one strength is written.
- case-0023: major unverifiable [semaglutide, sitagliptin]: Interactions with semaglutide could not be checked for these current medicines (not recognized, or only in part, and possibly misspelled: Januvia 100 mg - STOPPED 5/19/26).
- case-0024: critical allergy [prednisone]: Allergy to prednisone (felt jittery, trouble sleeping): prednisone is the drug the patient reacted to.
- case-0025: major unverifiable [fentanyl]: "fentanyl 25 mcg/hr transdermal patch" could not be matched to a drug in the table, so its dose and most safety checks could not be done. No known drug name found.
- case-0026: major unverifiable [clopidogrel]: The dose of clopidogrel is not certain: the directions cannot be read (not understood: "do not stop without calling cardiology").
- case-0027: major unverifiable [methylphenidate, guanfacine er, melatonin]: Interactions with methylphenidate could not be checked for these current medicines (not recognized, or only in part, and possibly misspelled: guanfacine ER 1 mg, melatonin 1 mg gummy OTC).
- case-0028: major unverifiable [levetiracetam]: The dose of levetiracetam is not certain: the directions cannot be read (not understood: "start").
- case-0028: major unverifiable [levetiracetam, childrens multivit gummy]: Interactions with levetiracetam could not be checked for these current medicines (not recognized, or only in part, and possibly misspelled: childrens multivit gummy).
- case-0029: major unverifiable [cefadroxil]: "cefadroxil 500 mg caps" could not be matched to a drug in the table, so its dose and most safety checks could not be done. No known drug name found.
- case-0030: major unverifiable [allopurinol, imuran]: Interactions with allopurinol could not be checked for these current medicines (not recognized, or only in part, and possibly misspelled: Imuran 50 mg (GI - Dr. Abara)).
- case-0031: major unverifiable [insulin glargine]: "Lantus Solostar 100 units/mL (3 mL pen)" could not be matched to a drug in the table, so its dose and most safety checks could not be done. Not understood: ml.
- case-0032: major unverifiable [lisinopril]: The dose of lisinopril is not certain: the directions cannot be read (not understood: "add amlodipine").
- case-0033: critical contraindication [valproate]: valproate with pregnancy, week 14: Boxed warning: major birth defects and lower IQ.
- case-0035: major unverifiable [losartan]: "losartan pot 100 mg tab" could not be matched to a drug in the table, so its dose and most safety checks could not be done. Not understood: pot.
- case-0035: major early_refill [losartan]: losartan was filled 2026-06-16 for 30 days, so 16 days should be left. Earliest refill: 2026-07-09.
- case-0036: major unverifiable [bupropion]: The dose of bupropion is not certain: the directions cannot be read (not understood: "set quit date 1-2 wks after starting").
- case-0036: major unverifiable [bupropion]: Interactions with bupropion could not be checked for these current medicines (not recognized, or only in part, and possibly misspelled: Wellbutrin XL 300 mg (Dr. Lindqvist, psych)).
- case-0037: major unverifiable [amlodipine, benazepril]: "amlodipine/benazepril 5-10 mg capsule" could not be matched to a drug in the table, so its dose and most safety checks could not be done. No drug in the table contains exactly amlodipine, benazepril.
- case-0037: major duplication [amlodipine, benazepril, lisinopril]: amlodipine and lisinopril (current medication) are both ace-inhibitors.
- case-0037: major unverifiable [amlodipine, benazepril, fluticasone]: Interactions with amlodipine could not be checked for these current medicines (not recognized, or only in part, and possibly misspelled: amlodipine 5 mg - stop, changing to combo cap 5/11/26, Flonase Allergy Relief OTC).
- case-0039: major unverifiable [spironolactone, sacubitril]: Interactions with spironolactone could not be checked for these current medicines (not in the tables: Entresto 49-51 mg).
- case-0039: minor interaction [spironolactone, valsartan]: spironolactone with valsartan (current medication): High potassium, which can be life-threatening. Check potassium and kidney function; confirm the prescriber is monitoring.
- case-0040: critical early_refill [lorazepam]: lorazepam was filled 2026-03-02 for 30 days, so 21 days should be left. Earliest refill: 2026-03-29.
- case-0041: major unverifiable [cefdinir]: "cefdinir susp (generic Omnicef)" could not be matched to a drug in the table, so its dose and most safety checks could not be done. Not understood: generic.
- case-0042: major unverifiable [venlafaxine, tranylcypromine]: Interactions with venlafaxine could not be checked for these current medicines (not in the tables: Parnate 10 mg tab).
- case-0043: major unverifiable [ferrous sulfate]: "ferrous sulfate 325 mg (65 mg elemental) tab" could not be matched to a drug in the table, so its dose and most safety checks could not be done. More than one strength is written.
- case-0044: major unverifiable [chlorthalidone, latanoprost]: Interactions with chlorthalidone could not be checked for these current medicines (not recognized, or only in part, and possibly misspelled: latanoprost 0.005% eye gtts).
- case-0045: major unverifiable [lisdexamfetamine]: "lisdexamfetamine 40 mg cap" could not be matched to a drug in the table, so its dose and most safety checks could not be done. No known drug name found.
- case-0045: major unverifiable [lisdexamfetamine, guanfacine er]: Interactions with lisdexamfetamine could not be checked for these current medicines (not recognized, or only in part, and possibly misspelled: guanfacine ER 2 mg tab, guanfacine ER 2 mg tablet).
- case-0046: major unverifiable [ethinyl estradiol, norgestimate]: "Sprintec 28 day" could not be matched to a drug in the table, so its dose and most safety checks could not be done. Not understood: day.
- case-0047: major unverifiable [fluoxetine]: "Prozac 40 mg pulvule" could not be matched to a drug in the table, so its dose and most safety checks could not be done. Not understood: pulvule.
- case-0047: major unverifiable [fluoxetine, fluticasone]: Interactions with fluoxetine could not be checked for these current medicines (not recognized, or only in part, and possibly misspelled: Flonase Allergy Relief).
- case-0048: major allergy [cephalexin]: Allergy to amoxicillin (loose stools as infant): cephalexin can cross-react.
- case-0048: major unverifiable [cephalexin, hydrocortisone, flintstones gummies]: Interactions with cephalexin could not be checked for these current medicines (not in the tables: hydrocortisone 1% cream OTC; not recognized, or only in part, and possibly misspelled: Flintstones gummies).
- case-0049: critical contraindication [valproate]: valproate with pregnancy: Boxed warning: major birth defects and lower IQ.
- case-0049: major unverifiable [valproate]: "divalproex sod ER 500 mg tab" could not be matched to a drug in the table, so its dose and most safety checks could not be done. Not understood: sod.
- case-0049: major unverifiable [valproate, one a day prenatal softgel]: Interactions with valproate could not be checked for these current medicines (not recognized, or only in part, and possibly misspelled: One A Day Prenatal softgel).
- case-0050: major unverifiable [prednisolone, albuterol]: Interactions with prednisolone could not be checked for these current medicines (not recognized, or only in part, and possibly misspelled: albuterol 0.083% neb soln).
- case-0051: major unverifiable [levothyroxine, prenatal vitamin w/ iron, diclegis]: Interactions with levothyroxine could not be checked for these current medicines (not recognized, or only in part, and possibly misspelled: prenatal vitamin w/ iron, Diclegis 10-10 mg DR tab).
- case-0053: major unverifiable [progesterone micronized]: "progesterone micronized 200 mg cap" could not be matched to a drug in the table, so its dose and most safety checks could not be done. No known drug name found.
- case-0053: major unverifiable [calcium citrate + d, metamucil]: Interactions with progesterone micronized 200 mg cap could not be checked for these current medicines (not recognized, or only in part, and possibly misspelled: calcium citrate + D, Metamucil).
- case-0054: major unverifiable [amoxicillin, clavulanate]: "Augmentin ES-600 susp 600-42.9 mg/5 mL" could not be matched to a drug in the table, so its dose and most safety checks could not be done. More than one strength is written.
- case-0054: major unverifiable [amoxicillin, clavulanate, triamcinolone]: Interactions with amoxicillin could not be checked for these current medicines (not recognized, or only in part, and possibly misspelled: triamcinolone 0.1% oint).
- case-0055: critical duplication [escitalopram, sertraline]: escitalopram and sertraline (current medication) are both serotonin reuptake inhibitors.
- case-0055: major unverifiable [escitalopram, latanoprost]: Interactions with escitalopram could not be checked for these current medicines (not recognized, or only in part, and possibly misspelled: latanoprost 0.005% ophth).
- case-0056: major unverifiable [hydrocodone, acetaminophen]: The dose of hydrocodone/acetaminophen is not certain: the directions cannot be read (not understood: "mdd").
- case-0056: major unverifiable [hydrocodone, acetaminophen, ferrous sulfate]: Interactions with hydrocodone/acetaminophen could not be checked for these current medicines (not recognized, or only in part, and possibly misspelled: ferrous sulfate 325 mg (65 mg Fe)).
- case-0057: critical early_refill [methylphenidate]: methylphenidate was filled 2026-07-27 for 30 days, so 16 days should be left. Earliest refill: 2026-08-23.
- case-0057: major unverifiable [methylphenidate, mirena iud]: Interactions with methylphenidate could not be checked for these current medicines (not recognized, or only in part, and possibly misspelled: Mirena IUD).
- case-0058: major unverifiable [lisinopril, magnesium glycinate]: Interactions with lisinopril could not be checked for these current medicines (not recognized, or only in part, and possibly misspelled: magnesium glycinate 200 mg).
- case-0059: major unverifiable [valacyclovir]: Kidney function is not recorded. The patient has kidney disease, and valacyclovir depends on it.
- case-0060: major unverifiable [apixaban]: The recorded allergy "sulfa abx" is not recognized, so it could not be checked against apixaban. It may be a misspelling.
- case-0060: major unverifiable [apixaban, acetaminophen]: Interactions with apixaban could not be checked for these current medicines (not recognized, or only in part, and possibly misspelled: Tylenol Arthritis 650 mg ER).

## Failed reviews (0)

None.
