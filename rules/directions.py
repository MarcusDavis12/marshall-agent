"""Read prescription directions ("sigs") with plain code.

The parser removes every phrase it understands. If anything is left that is not a harmless
filler word, the result is "not_parsed": a misread dose is worse than an unread one.

Ranges and "as needed" directions keep both ends. Safety checks use the highest dose allowed.
"""

import re
from typing import Literal

from core.schemas import Strict
from rules import policy

Unit = Literal["solid", "mL", "puff", "spray", "patch", "injection", "units", "mEq"]


class Phase(Strict):
    """One step of the directions. Most prescriptions have one; tapers have several."""

    units: float | None = None  # most units in a single dose; None if only mg is written
    units_min: float | None = None
    unit: Unit | None = None  # None: a bare number, as in "take 1 daily"
    stated_mg: list[float] = []  # mg written next to the dose: units times strength
    tablet_mg: list[float] = []  # mg written as the strength of one tablet
    mg_per_ml: float | None = None
    doses_per_day: float | None = None  # most allowed; None: "as needed" with no limit
    doses_per_day_min: float = 0
    daily_units: float | None = None  # most units in a day
    days: float | None = None
    one_time: bool = False


class Directions(Strict):
    """`units_per_dose`, `doses_per_day` and similar fields describe the heaviest phase."""

    text: str
    status: Literal["parsed", "not_parsed"]
    reason: str | None = None
    phases: list[Phase] = []
    route: str | None = None
    prn: bool = False
    max_daily_mg: float | None = None  # a written limit such as "max 3000 mg per day"

    @property
    def heaviest(self) -> Phase | None:
        def daily(phase: Phase) -> float:
            dose = phase.units or max(phase.stated_mg, default=0)
            return phase.daily_units or dose * (phase.doses_per_day or 1)

        return max(self.phases, key=daily, default=None)

    @property
    def units_per_dose(self) -> float | None:
        return self.heaviest.units if self.heaviest else None

    @property
    def dose_mg(self) -> float | None:
        return max(self.heaviest.stated_mg, default=None) if self.heaviest else None

    @property
    def doses_per_day(self) -> float | None:
        return self.heaviest.doses_per_day if self.heaviest else None

    @property
    def doses_per_day_min(self) -> float | None:
        return self.heaviest.doses_per_day_min if self.heaviest else None

    @property
    def one_time(self) -> bool:
        return bool(self.phases) and all(p.one_time for p in self.phases)

    @property
    def duration_days(self) -> float | None:
        days = [p.days for p in self.phases]
        return sum(days) if days and None not in days else None

    @property
    def total_units(self) -> float | None:
        """Most units the whole course can use, if its length is known."""
        totals = [p.daily_units * p.days if p.daily_units and p.days else None for p in self.phases]
        return sum(totals) if totals and None not in totals else None


class _NotParsed(Exception):
    pass


NUM = r"\d+(?:\.\d+)?"
RANGE = rf"({NUM})(?:\s*(?:-|to|or)\s*({NUM}))?"
HOURS = r"(?:hours?|hrs?|h)"
MINUTES = r"(?:minutes?|mins?)"
SOLID = (
    r"(?:(?:chewable|oral|sublingual|sl|er|xr|dr|ec|extended[- ]release|delayed[- ]release) )*"
    r"(?:tablets?|tabs?|caplets?|capsules?|caps?|pills?|softgels?|gelcaps?|chewables?|inserts?"
    r"|suppository|suppositories)"
)
UNITS = {
    SOLID: ("solid", 1.0),
    r"(?:ml|milliliters?|cc)": ("mL", 1.0),
    r"(?:teaspoons?(?:fuls?)?|tsps?)": ("mL", 5.0),
    r"(?:tablespoons?(?:fuls?)?|tbsps?)": ("mL", 15.0),
    r"(?:puffs?|inhalations?)": ("puff", 1.0),
    r"sprays?": ("spray", 1.0),
    r"patch(?:es)?": ("patch", 1.0),
    r"(?:(?:pre-?filled )?(?:pens?|syringes?)|auto-?injectors?|injections?)": ("injection", 1.0),
    r"(?:(?:international )?units?|iu)": ("units", 1.0),  # insulin and vitamin D
    r"(?:meq|milliequivalents?)": ("mEq", 1.0),
    r"same": (None, 1.0),  # our own marker for a bare number
}
ANY_UNIT = "|".join(UNITS)
MG = {"mg": 1.0, "milligrams": 1.0, "mcg": 0.001, "micrograms": 0.001, "g": 1000.0, "gm": 1000.0}
MG |= {"gram": 1000.0, "grams": 1000.0}
MG_UNIT = "|".join(sorted(MG, key=len, reverse=True))
NUMBER_WORDS = {
    word: str(i)
    for i, word in enumerate(
        "one two three four five six seven eight nine ten eleven twelve".split(), start=1
    )
} | {"fifteen": "15", "twenty": "20", "thirty": "30"}
FRACTIONS = {"1/2": "0.5", "1/4": "0.25", "3/4": "0.75", "1/3": "0.3333", "2/3": "0.6667"}
WEEKDAY = r"(?:mon|tues?|wed(?:nes)?|thu(?:rs?)?|fri|sat(?:ur)?|sun)(?:day)?s?"

ROUTES = {
    "oral": r"by mouth|per os|orally|po",
    "sublingual": r"under (?:the |your )?tongue|sublingually|sublingual|sl",
    "inhalation": r"by inhalation|(?:in)?to (?:the )?lungs|via (?:the )?inhaler|by inhaler",
    "vaginal": r"vaginally|(?:in)?to (?:the )?vagina",
    "rectal": r"rectally|(?:in)?to (?:the )?rectum",
    "topical": r"topically|(?:on)?to (?:the |a |your )?(?:(?:clean|dry|intact|hairless|affected"
    r"|left|right|upper|lower|outer|painful)[, ]*(?:and )?)*"
    r"(?:skin|areas?|arms?|chest|abdomen|buttocks?|hips?|back|shoulders?|knees?|hands?|elbows?"
    r"|ankles?|foot|feet|wrists?|joints?)(?: of (?:the )?skin)?",
    "nasal": r"(?:(?:in(?:to)?|to|up|per) )?(?:(?:each|both|the|every|1|left|right|per) )+nostrils?"
    r"|(?:in(?:to)?|to) (?:the |your )?(?:nostrils|nose)|intranasally|nasally",
    "ear": r"(?:in(?:to)?|to) (?:each |both |the |affected |left |right )+ears?",
    "eye": r"(?:in(?:to)?|to) (?:each |both |the |affected |left |right )+eyes?",
    "subcutaneous": r"subcutaneous(?:ly)?|sub-?q|sub-?cut|sc|sq"
    r"|(?:under|beneath|into) (?:the |your )?skin",
    "injection": r"intramuscular(?:ly)?|intravenously|im|iv|(?:in)?to (?:the |a )?muscle",
}

# Phrases that do not change how much is taken or how often. Each is matched whole.
FILLERS = [
    r"with (?:or without |a little |plenty of )?(?:food|milk|water)(?: or (?:food|milk|water))?",
    r"with (?:a |1 )?(?:full |large )?(?:glass|cup)(?: \(?8 ?oz\)?)? of (?:water|milk)",
    r"(?:(?:on |with )?(?:an )?empty stomach|without food|after eating|after food)",
    rf"(?:at least )?{RANGE} {HOURS} before (?:or|and) {RANGE} {HOURS} after (?:meals|food|eating)",
    rf"(?:at least )?{RANGE} (?:{HOURS}|{MINUTES}) (?:before|after) (?:food|eating)",
    r"between meals|12 hours apart",
    r"(?:diluted|dissolved|mixed) (?:in|with) (?:a glass of )?(?:water|juice|water or juice)",
    rf"(?:(?:about |approximately )?{NUM} {MINUTES} )?after (?:the )?same meal"
    r"(?: (?:each|every) day)?",
    r"not (?:relieved|controlled) (?:by|with) [a-z /]+?(?=[ ]*(?:,|$))",
    r"swallow(?:ed)? whole",
    r"(?:do not|don't) (?:crush|chew|split|break|cut|open)"
    r"(?:[ ,]*(?:or |and )?(?:crush|chew|split|break|cut|open))*(?: (?:tablets?|capsules?))?",
    r"shake (?:well|before using|before use)(?: before (?:each )?(?:use|using|dose))?",
    r"until (?:all )?(?:gone|finished|completed?|taken|all taken)",
    r"(?:finish|complete|take) (?:all|the (?:full|entire) course)(?: of)?(?: the| this)?"
    r"(?: medication| medicine| antibiotics?)?(?: even if (?:you )?feel(?:ing)? (?:better|well))?",
    r"(?:do not|don't|not) (?:take |use )?(?:it )?(?:daily|every day)",
    r"(?:on )?the same day (?:of )?(?:each|every) week",
    r"at (?:about |around )?the same time(?: (?:each|every) (?:day|evening|morning))?",
    r"(?:and )?rinse (?:your )?mouth(?: with water)?(?: and spit)?(?: after(?: each)? use)?",
    r"while awake|around the clock|atc",
    r"(?:and )?rotat(?:e|ing) (?:the )?(?:application |injection )?sites?(?: (?:each|every) time)?",
    r"(?:and )?remove (?:the )?(?:old|previous|used) (?:1|patch)",
    r"(?:in|into) (?:the |your )?(?:abdomen|thigh|stomach|belly|upper arm)"
    r"(?:(?:,| or|, or) (?:the )?(?:abdomen|thigh|stomach|belly|upper arm))*",
    r"(?:via|with|using|by|in) (?:the |a )?(?:handihaler|respimat|diskus)(?: device| inhaler)?",
    r"(?:and )?(?:do not lie down|(?:remain|stay|sit or stand) upright|sit or stand)"
    rf"(?: for)?(?: at least)?(?: {NUM} {MINUTES})?(?: after(?:wards)?(?: taking)?)?",
    rf"(?:(?:at least )?{NUM} {MINUTES} )?before (?:the )?(?:first|1st) "
    r"(?:food|meal|food or drink)(?: of the day)?",
    r"avoid (?:alcohol|driving|sunlight|sun exposure|grapefruit(?: juice)?)",
    r"discard (?:the )?(?:rest|remainder|unused portion)",
    r"(?:if [a-z ]*?(?:relief|pain|persists)[a-z0-9 ]*)?[ ,]*call 911[a-z0-9 ]*",
]
AS_DIRECTED = (
    r"(?:as directed|as instructed|ut dict|utd|ud|per package(?: directions| instructions)?)"
    r"(?: (?:by|per|on|in) (?:your |the |a )?"
    r"(?:doctor|physician|prescriber|provider|package|packaging|label|clinic|md))?"
)
# In "for <words>" or "prn <words>", any of these could change the dose, so the phrase is kept.
DOSE_WORDS = frozenset(
    "each every per if unless repeat increase decrease double until may then when after before "
    "tablet tablets capsule capsules tab tabs ml mg mcg dose doses half more less another "
    "additional extra skip hold alternate alternating day days week weeks month months hour hours "
    "minute minutes times daily max maximum exceed stop up take not no do first last other reduce "
    "adjust taper titrate slowly weight inr directed than level next same total needed bid tid "
    "qid qd qod qhs hs nightly night bedtime morning evening noon weekly monthly prn".split()
)
WORD = r"[a-z][a-z'/-]*(?!\w)"
HARMLESS = frozenset(
    "take give use inhale place dissolve chew swallow let administer patient child to the a an of "
    "with in at on and by please only inhaled inject apply spray change replace new insert".split()
)


def _normalize(text: str) -> str:
    s = text.lower().replace("’", "'").replace("×", "x")
    s = re.sub(r"\bw/ ?o\b", "without", s)
    s = re.sub(r"\bw/ ?(?=[a-z])", "with ", s)
    s = re.sub(r"[–—]", "-", s)
    for mark, plain in (("½", "1/2"), ("¼", "1/4"), ("¾", "3/4")):
        s = s.replace(mark, f" {plain} ")
    s = re.sub(r"\b(?:[a-z]\.){2,}", lambda m: m.group().replace(".", "") + " ", s)
    s = s.replace("(s)", "s")
    s = re.sub(r"(?<=\d),(?=\d{3}\b)", "", s)
    s = re.sub(r"(?<![\d.])\.(?=\d)", "0.", s)
    s = re.sub(r"\band (?:a|one|1)[- ]half\b", "and 0.5", s)
    s = re.sub(r"\b(?:one|1)[- ]half\b", "0.5", s)
    s = re.sub(r"\bhalf(?: of)?(?: an?)? (?=tab|cap|pill|tea)", "0.5 ", s)
    s = re.sub(
        r"^(take |give )?(i{1,3}) (?=tab|cap|po\b|by mouth)",
        lambda m: f"{m[1] or ''}{len(m[2])} ",
        s,
    )
    s = re.sub(rf"\b({'|'.join(NUMBER_WORDS)})\b", lambda m: NUMBER_WORDS[m.group()], s)
    s = re.sub(r"(?<![\d/])(\d/\d)(?![\d/])", lambda m: FRACTIONS.get(m.group(), m.group()), s)
    s = re.sub(r"\b(\d+)(?:\s+and\s+0\.5|\s*-\s*0\.5|\s+0\.5)\b", r"\1.5", s)

    def same_number(match: re.Match[str]) -> str:
        if float(match[1]) != float(match[2]):
            raise _NotParsed(f'"{match.group()}" gives two different numbers')
        return match[1]

    s = re.sub(rf"\b({NUM})\s*\(\s*({NUM})\s*\)", same_number, s)
    s = re.sub(rf"({NUM}) ?x (?={NUM} ?-?(?:{MG_UNIT}) {SOLID})", r"\1 ", s)
    s = re.sub(r"\bq\.? day\b", "qday", s)
    # "1/2 of a 5 mg tablet" -> "0.5 5 mg tablet", which names the tablet's strength.
    s = re.sub(rf"\bhalf (?=(?:of )?(?:an? |the )?{NUM} ?-?(?:{MG_UNIT})\b)", "0.5 ", s)
    s = re.sub(rf"({NUM}) of (?:an? |the |1 )?(?={NUM} ?-?(?:{MG_UNIT}) {SOLID})", r"\1 ", s)
    s = re.sub(rf"\ban? (?=(?:{ANY_UNIT})\b)", "1 ", s)
    s = re.sub(r"\bapply (?:the |new )*(?=patch\b)", "apply 1 ", s)
    s = re.sub(r"\bsub[- ]?(q|cut)\b\.?", r"sub\1", s)
    # "Inhale 2 inhalations of the contents of 1 capsule" is one capsule.
    s = re.sub(rf"(?:{NUM} (?:oral )?inhalations of )?(?:the )?(?:powder )?contents of ", "", s)
    s = re.sub(r"[.;:](?!\d)", " , ", s)
    s = re.sub(r"[()]", " ", s)
    s = re.sub(r"\bonce\b", "1 times", s)
    s = re.sub(r"\btwice\b", "2 times", s)
    s = re.sub(r"\bthrice\b", "3 times", s)
    s = re.sub(r"\b1 times or 2 times\b", "1-2 times", s)
    s = re.sub(r"\bat (?:the )?(?:first sign|onset) of\b", "prn for", s)
    s = re.sub(r"\b(?:as|if|when) needed\b|\bprn\b", "prn", s)
    # "Each night at 9 pm" and "at 9 pm every night" name one time, not two.
    clock = r"(?:at |around |about )*\d{1,2}(?: ?:\d\d| , \d\d)? ?pm"
    night = r"(?:(?:each|every|in the|at) )?(?:night|evening|bedtime)|nightly|qhs|qpm"
    s = re.sub(rf"\b({night})[ ,]*{clock}\b", r"\1", s)
    s = re.sub(rf"\b{clock}[ ,]*({night})\b", r"\1", s)
    s = re.sub(r"\bat (\d{1,2})(?::\d\d| , \d\d)? ?(am|pm)\b", r"\2", s)
    s = re.sub(r"\b(breakfast|lunch),? and (?=lunch|dinner|supper)", r"\1 and with ", s)
    s = re.sub(rf"\bfever (?:greater than|over|above|>) ?{NUM}(?: ?f\b)?", "fever", s)
    s = re.sub(r"\bthrough\b|\bthru\b", "-", s)
    s = re.sub(r"\b(?:today|now|on the first day|day 1 only)\b", "on day 1", s)
    # Keep the meal, which can set the frequency; drop how long before it.
    lead = rf"(?:at least |about )?{RANGE} (?:{MINUTES}|{HOURS}) (?=(?:before|prior to|after) "
    s = re.sub(
        lead + r"(?:breakfast|lunch|dinner|supper|(?:each |every |a )?meals?|bedtime|bed)\b)", "", s
    )
    return " ".join(s.split())


def _same_volume(match: re.Match[str]) -> str:
    """Collapse "1 teaspoonful 5 ml", and refuse "1 teaspoonful 10 ml"."""
    kind, size = _unit(match[2])
    if kind != "mL" or abs(float(match[1]) * size - float(match[3])) > 0.01:
        raise _NotParsed(f'"{match.group()}" gives two different volumes')
    return f"{match[3]} ml"


class _Text:
    """Text that shrinks as phrases are recognized."""

    def __init__(self, text: str):
        self.text = text

    def pull(self, pattern: str) -> list[re.Match[str]]:
        regex = re.compile(rf"(?<![\w.])(?:{pattern})(?![\w])")
        found = list(regex.finditer(self.text))
        self.text = regex.sub(" ~ ", self.text)
        return found

    def leftover(self) -> str:
        words = re.sub(r"[~,\s]+", " ", self.text).split()
        return " ".join(w for w in words if w.strip("-") and w not in HARMLESS)


def _high(match: re.Match[str], first: int = 1) -> float:
    return max(float(match[first]), float(match[first + 1] or 0))


def _low(match: re.Match[str], first: int = 1) -> float:
    return min(float(match[first]), float(match[first + 1] or match[first]))


def _unit(word: str) -> tuple[Unit | None, float]:
    return next(value for pattern, value in UNITS.items() if re.fullmatch(pattern, word))


class _Caps(Strict):
    units: float | None = None
    doses: float | None = None
    mg: float | None = None
    episode_doses: float | None = None


def _pull_caps(text: _Text) -> _Caps:
    """ "Max 8 tablets per day", "up to 4 times daily", "not to exceed 3000 mg in 24 hours"."""
    lead = (
        r"(?:(?:do not|don't|not to|should not) exceed|nte"
        r"|(?:do not (?:take|use|give) more|no more) than"
        r"|(?:up to a )?max(?:imum)?(?: daily dose)?(?: of| is)?|up to|limit(?: of)?)"
    )
    period = (
        r"(?:(?:in|per|within|a|every|each|/)?\s*(?:a |any |1 )?"
        rf"(?:24[- ]?{HOURS}(?: period)?|day)|daily)"
    )
    caps: dict[str, float] = {}
    drug = r"(?: of)?(?: (?:acetaminophen|apap|tylenol))?(?: total)?(?: from all sources)?"
    for m in text.pull(
        rf"{lead} ({NUM})\s*({ANY_UNIT}|{MG_UNIT}|doses?|times)?{drug}\s*{period}{drug}"
    ):
        amount, word = float(m[1]), m[2] or "same"
        if word in MG:
            key, amount = "mg", amount * MG[word]
        elif re.fullmatch(r"doses?|times", word):
            key = "doses"
        else:
            key, amount = "units", amount * _unit(word)[1]
        caps[key] = min(amount, caps.get(key, amount))
    if re.search(rf"every {RANGE} {MINUTES}", text.text):
        within = rf"(?: (?:in|within|per) (?:a )?{NUM}[- ]?{MINUTES}(?: period)?| total)?"
        for m in text.pull(
            rf"(?:(?:for )?{lead}|for|x) ({NUM})\s*(?:doses?|times|{SOLID}){within}"
        ):
            caps["episode_doses"] = float(m[1])
    return _Caps(**caps)


TIMES_OF_DAY = {
    "morning": r"(?:(?:in the|every|each|q) ?)?(?:mornings?|am)|qam"
    r"|(?:with|before|after|at) breakfast",
    "noon": r"(?:(?:at|in the|every|each) )?(?:noon|midday|afternoon)"
    r"|(?:with|before|after|at) lunch",
    "evening": r"(?:(?:in the|every|each|q) ?)?(?:evenings?|pm)|qpm"
    r"|(?:with|before|after|at) (?:the )?(?:dinner|supper|evening meal)",
    "bedtime": r"(?:(?:at|every|each|q|in the) ?)?(?:bedtime|night|hs)|nightly|qhs"
    r"|before (?:going to )?bed(?:time)?|before sleep",
}


def _pull_frequency(text: _Text, caps: _Caps, prn: bool) -> tuple[float | None, float] | None:
    """Most and fewest doses a day, or None if no frequency is written."""
    exact: list[tuple[float, float]] = []  # each entry must agree with the others
    once = r"(?:1 times )?"
    for m in text.pull(rf"{once}(?:every|q)\s*{RANGE}\s*-?{HOURS}"):
        exact.append((24 / _low(m), 24 / _high(m)))
    for m in text.pull(rf"{once}(?:every|q)\s*{RANGE}\s*{MINUTES}"):
        if caps.episode_doses is None:
            raise _NotParsed(f'"{m.group()}" has no limit on the number of doses')
        exact.append((caps.episode_doses, 1))
    for m in text.pull(rf"{once}(?:every|q)\s*{RANGE}\s*(days?|weeks?|months?)"):
        days = {"d": 1, "w": 7, "m": 30}[m[3][0]]
        exact.append((1 / (_low(m) * days), 1 / (_high(m) * days)))
    if text.pull(rf"{once}(?:every other day|every 2nd day|qod)"):
        exact.append((0.5, 0.5))
    if text.pull(rf"{once}every other week"):
        exact.append((1 / 14, 1 / 14))
    for m in text.pull(
        rf"{RANGE}\s*(?:x|times?)\s*(?:a|per|each|every|/)?\s*(day|daily|week|weekly|month|monthly)"
    ):
        days = {"d": 1, "w": 7, "m": 30}[m[3][0]]
        exact.append((_high(m) / days, _low(m) / days))
    if text.pull(r"every week|weekly|(?:a|per) week"):
        exact.append((1 / 7, 1 / 7))
    if text.pull(r"every month|monthly"):
        exact.append((1 / 30, 1 / 30))
    latin = {"bid": 2, "tid": 3, "qid": 4, "qd": 1, "qday": 1}
    for m in text.pull(rf"({'|'.join(latin)})(?:\s*(?:-|to|or)\s*({'|'.join(latin)}))?"):
        counts = [latin[m[1]], latin[m[2] or m[1]]]
        exact.append((max(counts), min(counts)))

    fraction = None  # share of days on which the drug is taken
    for m in text.pull(rf"({NUM}) days (?:a|per|each|every) week"):
        fraction = float(m[1]) / 7
    if text.pull(r"(?:on )?(?:mon(?:day)?s? ?(?:-|to) ?fri(?:day)?s?|weekdays)"):
        fraction = 5 / 7
    names = text.pull(rf"(?:(?:on|every|each) )?({WEEKDAY})")
    mwf = text.pull(r"(?:on )?m/?w/?f")
    if names or mwf:
        fraction = 3 / 7 if mwf else len({m[1][:3] for m in names}) / 7

    slots = {slot for slot, pattern in TIMES_OF_DAY.items() if text.pull(pattern)}
    meals = bool(text.pull(r"(?:with|before|after|at) (?:each |every |all |a )?(?:meals?)|ac|pc"))
    daily = bool(text.pull(r"daily|(?:every|each|per|a) day"))

    if exact:
        highs, lows = [h for h, _ in exact], [low for _, low in exact]
        if max(highs) - min(highs) > 0.01 or max(lows) - min(lows) > 0.01:
            raise _NotParsed("the directions give frequencies that disagree")
        high, low = max(highs), min(lows)
        if len(slots) > max(1, high):
            raise _NotParsed("the times of day do not match the number of doses")
        if daily and high < 1:
            raise _NotParsed("the directions say both daily and less often than daily")
        if fraction is not None:
            if high >= 1:
                high, low = high * fraction, low * fraction
            elif abs(high - fraction) > 0.01:
                raise _NotParsed("the weekdays do not match the number of doses")
    elif slots or meals or daily or fraction is not None:
        if daily and fraction is not None and fraction < 0.2:
            raise _NotParsed("the directions say both daily and once a week")
        high = low = (len(slots) + (3 if meals and not slots & {"morning", "evening"} else 0)) or 1
        high = low = high * (fraction or 1)
    elif caps.doses is not None:
        return caps.doses, 0
    elif prn:
        return None, 0
    else:
        return None
    if caps.doses:
        _check_limit(prn, low, 1, caps.doses)
        high = min(high, caps.doses)
    return high, (0 if prn else low)


def _check_limit(prn: bool, least: float, one_dose: float, limit: float) -> None:
    """A daily limit may trim "as needed" doses. It may not contradict the dose itself, or a
    regular schedule: picking either half would be a guess."""
    if one_dose > limit or (not prn and least > limit * policy.DAILY_LIMIT_SLACK):
        raise _NotParsed("the daily limit contradicts the dose or schedule")


def _parse_phase(segment: str, caps: _Caps, prn: bool) -> Phase:
    text = _Text(segment)
    days = None
    repeat = text.pull(
        rf"(?:may |can )?repeat(?: dose)?(?: 1 times| x ?1)? (?:in|after) {RANGE} ?"
        rf"({HOURS}|days?|weeks?)(?: 1 times| x ?1)?"
        r"(?: if (?:the )?(?:symptoms?|infection|itching|discharge|headache|migraine|pain)"
        r"(?: (?:is|are|has|have|still|do|does))*(?: not)?"
        r" (?:persists?|continues?|remains?|returns?|present|resolved?|improved?|gone|better))?"
    )
    text.pull(r"(?:and )?(?:may |can )?repeat(?: dose)?(?= (?:every|q))")

    for m in text.pull(
        rf"(?:for|x)(?: up to| the next| the first| a total of| a)?\s*{RANGE}\s*-?\s*"
        r"(days?|d|weeks?|wks?|months?)(?: course)?"
    ) + text.pull(rf"{RANGE}[- ]?(days?|weeks?) (?:course|supply)"):
        length = _high(m) * {"d": 1, "w": 7, "m": 30}[m[3][0]]
        if days not in (None, length):
            raise _NotParsed("the directions give two different durations")
        days = length
    for m in text.pull(rf"(?:on )?days? ({NUM})(?:\s*(?:-|to|and)\s*({NUM}))?"):
        if days is not None:
            raise _NotParsed("the directions give two different durations")
        days = float(m[2]) - float(m[1]) + 1 if m[2] else 1.0
        if days <= 0:
            raise _NotParsed("the day numbers are out of order")
    on_days = days is not None and re.search(r"\bdays? \d", segment) is not None

    concentration = text.pull(rf"({NUM})\s*({MG_UNIT})\s*(?:/|per)\s*({NUM})?\s*ml")
    mg_per_ml = None
    if concentration:
        c = concentration[0]
        mg_per_ml = float(c[1]) * MG[c[2]] / float(c[3] or 1)

    stated: list[float] = []
    each = text.pull(rf"{RANGE}\s+({NUM})\s*-?({MG_UNIT})\s+{SOLID}")
    quantities = [(_low(m), _high(m), "solid") for m in each]
    strengths = [float(m[3]) * MG[m[4]] for m in each]
    for m in text.pull(
        rf"({NUM})\s*-?({MG_UNIT})\s+(?:each|per {SOLID}|/ ?{SOLID}|{SOLID}|strength)"
    ):
        strengths.append(float(m[1]) * MG[m[2]])
    for m in text.pull(rf"{RANGE}\s*({ANY_UNIT})"):
        kind, size = _unit(m[3])
        quantities.append((_low(m) * size, _high(m) * size, kind))
    stated += [_high(m) * MG[m[3]] for m in text.pull(rf"{RANGE}\s*({MG_UNIT})(?: total)?")]
    if len(quantities) > 1 and len(set(quantities)) > 1:
        raise _NotParsed("the directions give more than one dose")

    one_time = bool(
        text.pull(r"(?:as |for |x )?(?:a |1 )?(?:single|1[- ]time|1) dose(?: only)?|x ?1(?: dose)?")
    )
    count = text.pull(rf"(?:for|x) ({NUM}) doses")
    frequency = _pull_frequency(text, caps, prn)
    if text.pull(r"1 times?(?: only)?"):  # "once" with nothing after it
        if frequency not in (None, (None, 0)):
            raise _NotParsed('"once" conflicts with the rest of the directions')
        one_time = True
    if one_time and frequency in (None, (None, 0)):
        frequency, days = (1, 1), days or 1.0
    elif frequency is None and on_days:
        frequency = (1, 1)
    else:
        one_time = False

    leftover = text.leftover()
    if leftover:
        raise _NotParsed(f'not understood: "{leftover}"')
    if not quantities and not stated:
        raise _NotParsed("no dose amount is written")
    if frequency is None:
        raise _NotParsed("no frequency is written")

    high, low = frequency
    if count and high and days is None:
        days = float(count[0][1]) / high
    elif count:
        raise _NotParsed("a number of doses is written on top of a duration")
    if repeat:
        if not one_time and high is not None:
            raise _NotParsed("a repeat dose is written on top of a regular schedule")
        in_hours = repeat[0][3].startswith("h") and _low(repeat[0]) < 24
        high, low, one_time, days = (2 if in_hours else 1), 1, True, (1.0 if in_hours else 2.0)

    units_min, units, kind = quantities[0] if quantities else (None, None, None)
    if units == 0 or 0 in stated:
        raise _NotParsed("the dose is zero")
    daily = units * high if units and high else None
    if caps.units and units:
        _check_limit(prn, units_min * low, units, caps.units)
        daily = min(daily or caps.units, caps.units)
        high = min(high, caps.units / units) if high else caps.units / units
    return Phase(
        units=units,
        units_min=units_min,
        unit=kind,
        stated_mg=stated,
        tablet_mg=strengths,
        mg_per_ml=mg_per_ml,
        doses_per_day=high,
        doses_per_day_min=low,
        daily_units=daily,
        days=days,
        one_time=one_time,
    )


def _merge_split_doses(parts: list[Phase]) -> Phase:
    """ "1 tablet in the morning and 2 at bedtime": one phase with an uneven day."""
    if any(p.daily_units is None or p.units is None or p.stated_mg or p.tablet_mg for p in parts):
        raise _NotParsed("the directions give more than one dose")
    if len({p.unit for p in parts if p.unit}) > 1:
        raise _NotParsed("the directions mix units")
    known = {p.days for p in parts if p.days}
    if len(known) > 1:
        raise _NotParsed("the directions give two different durations")
    return Phase(
        units=max(p.units for p in parts),
        units_min=min(p.units_min for p in parts),
        unit=next((p.unit for p in parts if p.unit), None),
        doses_per_day=sum(p.doses_per_day for p in parts),
        doses_per_day_min=sum(p.doses_per_day_min for p in parts),
        daily_units=sum(p.daily_units for p in parts),
        days=next(iter(known), None),
    )


def _parse(raw: str) -> dict:
    text = _Text(_normalize(raw))
    if not text.text:
        raise _NotParsed("no directions are written")

    # Sildenafil-style and pre-procedure doses: one dose per event.
    before = rf"(?:about |approximately |at least )?{RANGE} (?:{MINUTES}|{HOURS})"
    before += rf"(?: (?:-|to) {NUM} {HOURS})? (?:before|prior to) "
    event = bool(
        text.pull(before + r"(?:anticipated |planned )?(?:sexual activity|sex|intercourse)")
    )
    if text.pull(
        before
        + r"(?:your |the |each )?(?:dental |medical )?(?:procedure|appointment|surgery|visit)s?"
    ):
        text.text += " , as 1 dose"

    for filler in FILLERS:
        text.pull(filler)
    if text.pull(AS_DIRECTED) and not text.leftover():
        raise _NotParsed('"as directed" does not say how much or how often')
    caps = _pull_caps(text)
    prn = bool(re.search(r"\bprn\b", text.text)) or event

    found = {name for name, pattern in ROUTES.items() if text.pull(pattern)}
    both_nostrils = re.search(r"\bnostril", _normalize(raw)) and not re.search(
        r"\b(?:in|into|to) (?:1|(?:the )?(?:left|right)) nostril\b", _normalize(raw)
    )
    if re.search(r"\binhale\b|\binhalations?\b|\bpuffs?\b", text.text) and "nasal" not in found:
        found.add("inhalation")
    if re.search(r"\binject\b", text.text) and "injection" not in found:
        found.add("subcutaneous")
    if re.search(r"\bpatch", text.text):
        found = found - {"topical"} | {"transdermal"}
    if len(found - {"oral"} if "inhalation" in found else found) > 1:
        raise _NotParsed("the directions give more than one route")
    route = next(iter(found - {"oral"}), None) or next(iter(found), None)

    text.text = re.sub(rf"({NUM}) ?({ANY_UNIT}) ?({NUM}) ?(ml)\b", _same_volume, text.text)

    # Bare numbers: "take 1 daily", "1 tablet in the morning and 2 at bedtime".
    after = (
        r"(?=\s*(?:~|,|$|q\d|\d+ times"
        r"|(?:at|in|every|daily|bid|tid|qid|qd|qday|qhs|qam|qpm|qod|with|prn|before|nightly|weekly"
        r"|once|by mouth|po|orally)\b))"
    )
    text.text = re.sub(
        rf"^((?:take |give |use |chew |swallow )?){RANGE}{after}", r"\1\2-\3 same", text.text
    )
    text.text = re.sub(r"(\d)- same", r"\1 same", text.text)
    text.text = re.sub(rf"\band (?:take )?({NUM}){after}", r"and \1 same", text.text)

    phases: list[Phase] = []
    steps = re.split(r"\bthen\b|\bfollowed by\b", text.text)
    for step in steps:
        as_needed_step = "prn" in step.split()
        later = re.fullmatch(
            rf"\s*(?:take )?({NUM}) ({SOLID}) {RANGE} {HOURS} (?:later|after(?: the)? first dose)"
            r"[\s,]*(?:for 1 dose|1 times)?[\s,]*",
            step,
        )
        if later and len(phases) == 1 and phases[0].units and phases[0].unit == "solid":
            if phases[0].doses_per_day is None or phases[0].one_time:  # a gout flare: 2, then 1
                phases = [_one_more(phases[0], float(later[1]))]
                continue
        step = _Text(step)
        _pull_reasons(step)
        if len(steps) > 1 and step.leftover() in ("", "stop"):
            if as_needed_step and phases:  # "... for 3 days, then as needed" has no end date
                if phases[-1].days is None:
                    raise _NotParsed("the directions are both scheduled and as needed")
                phases[-1] = phases[-1].model_copy(update={"days": None})
            continue
        starts = [
            m.start() for m in re.finditer(rf"(?<![\w.]){RANGE}\s*(?:{ANY_UNIT})\b", step.text)
        ]
        cuts = [0, *starts[1:], len(step.text)]
        parts = [step.text[a:b] for a, b in zip(cuts, cuts[1:], strict=False)]
        parsed = [_parse_phase(part, caps, prn) for part in parts]
        if len(parsed) > 1 and not _in_sequence(parts, parsed):
            if caps.units or caps.doses:
                raise _NotParsed("the directions combine several doses with a limit")
            parsed = [_merge_split_doses(parsed)]
        phases += parsed
    if not phases:
        raise _NotParsed("no dose amount is written")
    if both_nostrils:
        if caps.units:
            raise _NotParsed("the limit does not say whether it is for one nostril or both")
        phases = [_doubled(p) for p in phases]
    return dict(phases=phases, route=route, prn=prn, max_daily_mg=caps.mg)


def _one_more(first: Phase, units: float) -> Phase:
    """The first dose and a second one hours later, on one day."""
    return Phase(
        units=max(first.units, units),
        units_min=min(first.units, units),
        unit=first.unit,
        stated_mg=first.stated_mg,
        tablet_mg=first.tablet_mg,
        doses_per_day=2,
        doses_per_day_min=1,
        daily_units=first.units + units,
        days=1.0,
    )


def _doubled(phase: Phase) -> Phase:
    """ "2 sprays in each nostril" is four sprays."""
    fields = ("units", "units_min", "daily_units")
    twice = {f: 2 * v if (v := getattr(phase, f)) else v for f in fields}
    return phase.model_copy(update=twice)


def _in_sequence(parts: list[str], parsed: list[Phase]) -> bool:
    """True for a taper written with commas: every step has its own days and none has a time
    of day. "1 tablet in the morning, 2 at bedtime" is one day, not a sequence."""
    if all(re.search(r"\bdays? \d", part) for part in parts):
        return True
    timed = any(_Text(part).pull(p) for part in parts for p in TIMES_OF_DAY.values())
    return not timed and all(p.days for p in parsed)


def _pull_reasons(text: _Text) -> None:
    """Remove what the drug is for ("for back pain", "prn wheezing"), up to the next timing
    word, unless a word in it could change the dose. "For 10 days" is not touched."""
    timing = (
        r"(?=\s(?:every|q\d\w*|daily|bid|tid|qid|qhs|at|in|by|and|max|up|for|on|or|x)\b"
        r"|\s*[~,\d]|\s*$)"
    )
    phrase = rf"{WORD}(?: {WORD}){{0,3}}?"
    more = rf"(?:((?:\s*, {phrase})*(?:\s*,)?\s+(?:and|or) {phrase}){timing})?"
    for lead in (
        r"\bprn(?: for)?",
        r"\bfor",
        r"\bto (?:help |treat |control |lower |prevent |relieve )",
    ):
        text.text = re.sub(
            rf"{lead}((?:\s*{WORD}){{1,8}}?){timing}{more}",
            lambda m: m[0] if DOSE_WORDS & set(f"{m[1]} {m[2] or ''}".split()) else " ~ ",
            text.text,
        )
    text.text = re.sub(r"\bprn\b", " ~ ", text.text)


def parse_directions(text: str) -> Directions:
    try:
        return Directions(text=text, status="parsed", **_parse(text))
    except _NotParsed as problem:
        return Directions(text=text, status="not_parsed", reason=str(problem))
