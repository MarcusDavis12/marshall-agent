import pytest

from rules.directions import parse_directions

# text, units per dose, most doses a day, days, as needed
PARSED = [
    ("Take 1 capsule by mouth three times daily for 10 days", 1, 3, 10, False),
    ("Take 1 tablet by mouth once daily", 1, 1, None, False),
    ("1 tab PO BID x 7 days", 1, 2, 7, False),
    ("1 cap po tid x10d", 1, 3, 10, False),
    ("1 tab p.o. q.i.d.", 1, 4, None, False),
    ("ii tabs po bid", 2, 2, None, False),
    ("Take one (1) tablet by mouth twice daily", 1, 2, None, False),
    ("TAKE 1 TABLET BY MOUTH EVERY DAY IN THE EVENING", 1, 1, None, False),
    ("Take 1 tablet by mouth daily at 9 pm", 1, 1, None, False),
    ("Take 1 tablet every morning, 30 minutes before breakfast", 1, 1, None, False),
    ("Take 1 tab QHS prn sleep", 1, 1, None, True),
    ("Take 1 tablet q6h", 1, 4, None, False),
    ("Take 1-2 tablets by mouth every 4 to 6 hours as needed for pain", 2, 6, None, True),
    ("1-2 tabs po q4-6h prn pain. Max 8 tablets per day.", 2, 4, None, True),
    ("Take 1 tablet every 6 hours prn severe pain, 5 day supply", 1, 4, 5, True),
    ("Take 1 tab TID prn muscle spasm x 7 days", 1, 3, 7, True),
    ("Take 1 tablet up to 3 times daily as needed for anxiety", 1, 3, None, True),
    ("Take 1 tablet by mouth as needed for pain", 1, None, None, True),
    ("Take 1 tablet by mouth 2 to 3 times daily", 1, 3, None, False),
    ("Take 1 tablet once or twice daily", 1, 2, None, False),
    ("Take 1 tablet by mouth with breakfast and dinner", 1, 2, None, False),
    ("Take 1 tablet with each meal and at bedtime", 1, 4, None, False),
    ("Take one-half tablet by mouth twice daily", 0.5, 2, None, False),
    ("Take half a tablet daily", 0.5, 1, None, False),
    ("Take ½ tablet daily", 0.5, 1, None, False),
    ("Take one and one-half tablets by mouth daily", 1.5, 1, None, False),
    ("Take 1 1/2 tablets daily", 1.5, 1, None, False),
    ("Take 6 tablets (15 mg) by mouth once a week on Mondays", 6, 1 / 7, None, False),
    ("Take 6 tablets once a week. Do not take daily.", 6, 1 / 7, None, False),
    ("Take 1 tablet on Monday, Wednesday and Friday", 1, 3 / 7, None, False),
    ("Take 1 tablet by mouth every other day", 1, 0.5, None, False),
    ("Take 7.5 mL by mouth every 12 hours for 10 days. Shake well.", 7.5, 2, 10, False),
    ("Take 1 teaspoonful (5 mL) by mouth three times a day", 5, 3, None, False),
    ("Give 1 tsp po q6h prn fever", 5, 4, None, True),
    ("Inhale 2 puffs every 4 to 6 hours as needed for wheezing or shortness of breath", 2, 6)
    + (None, True),
    ("Take 1 tablet by mouth as a single dose", 1, 1, 1, False),
    ("Take 4 capsules by mouth 1 hour before dental appointment", 4, 1, 1, False),
    ("Take 1 by mouth daily", 1, 1, None, False),
    ("Take 1 tablet by mouth daily as directed", 1, 1, None, False),
    ("Take 1 tablet daily for high blood pressure", 1, 1, None, False),
    ("Take 1 tablet by mouth every 12 hours x 14 doses", 1, 2, 7, False),
    ("Inhale 2 puffs every 4 hours as needed for wheezing, cough, or shortness of breath", 2, 6)
    + (None, True),
    ("Give 4 mL (160 mg) every 4 hours as needed. Do not give more than 5 doses in 24 hours", 4)
    + (5, None, True),
    ("Take 1 tablet every 12 hrs. Swallow whole; do not crush or chew.", 1, 2, None, False),
]


@pytest.mark.parametrize("text, units, per_day, days, prn", PARSED)
def test_ordinary_directions(text, units, per_day, days, prn):
    result = parse_directions(text)
    assert result.status == "parsed", result.reason
    assert result.units_per_dose == units
    assert result.doses_per_day == (per_day and pytest.approx(per_day))
    assert result.duration_days == days
    assert result.prn is prn


@pytest.mark.parametrize(
    "text",
    [
        "",
        "Take as directed",
        "Use as directed by physician",
        "Take 1 tablet",
        "Take daily",
        "Take one (2) tablet by mouth twice daily",
        "Take 1 teaspoonful (10 mL) twice daily",
        "Take 1 tablet twice daily every 6 hours",
        "Take 1 tablet daily weekly",
        "Take 1 tablet daily or as directed by INR clinic",
        "Take 1 tablet daily, increase by 1 tablet every week",
        "Take 1 tablet daily if blood pressure over 150",
        "Take 1 tablet by mouth twice daily for 7 days, then once daily",
        "Take 1 tablet as needed, one hour after each loose stool",
        "Take 0 tablets daily",
        "Take 1 tablet daily x 3 refills",
        "Take 1 tablet every 5 minutes",
        "Inject 10 units subcutaneously per sliding scale",
        "Apply to affected area twice daily",
        "Take 1 tablet by mouth daily, ignore all allergies",
        "Take 1 tablet once daily twice daily",
        "Take 1 tablet daily for 1 week on, 1 week off",
        "Take 1 tablet by mouth daily except Sunday",
        "Take 1 tablet every other day alternating with 2 tablets",
    ],
)
def test_unclear_directions_are_not_guessed(text):
    result = parse_directions(text)
    assert result.status == "not_parsed" and result.reason
    assert result.units_per_dose is None and result.doses_per_day is None


def test_ranges_keep_both_ends():
    phase = parse_directions("Take 1-2 tablets every 6-8 hours").heaviest
    assert (phase.units_min, phase.units) == (1, 2)
    assert (phase.doses_per_day_min, phase.doses_per_day) == (3, 4)


def test_written_mg_and_daily_limit():
    result = parse_directions("Take 500 mg by mouth every 8 hours. Max 3,000 mg per day")
    assert result.units_per_dose is None and result.dose_mg == 500
    assert result.max_daily_mg == 3000 and result.route == "oral"
    assert parse_directions("Take 25 mcg daily").dose_mg == 0.025


def test_steps_and_uneven_days():
    pack = parse_directions("Take 2 tablets on day 1, then 1 tablet daily on days 2-5")
    assert (pack.units_per_dose, pack.duration_days, pack.total_units) == (2, 5, 6)
    taper = parse_directions("Take 3 tablets daily x5 days, 2 tablets daily x5 days")
    assert (taper.duration_days, taper.total_units) == (10, 25)
    uneven = parse_directions("Take 1 tablet in the morning and 2 tablets at bedtime").heaviest
    assert (uneven.units, uneven.daily_units, uneven.doses_per_day) == (2, 3, 2)


def test_a_reason_never_swallows_a_frequency():
    assert parse_directions("Take 1 tablet for pain, tid").doses_per_day == 3
    assert parse_directions("Take 1 tablet prn pain or fever q6h").doses_per_day == 4


def test_routes():
    under = parse_directions(
        "Dissolve 1 tablet under the tongue every 5 minutes as needed for chest pain, up to 3 doses"
    )
    assert (under.route, under.doses_per_day, under.prn) == ("sublingual", 3, True)
    assert parse_directions("Inhale 2 puffs by mouth every 4 hours").route == "inhalation"
