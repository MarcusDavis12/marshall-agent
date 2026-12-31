"""Check a dose against curated label limits."""

from math import isfinite
from typing import Any, Literal

from core.records import Record
from core.schemas import Strict
from tools.store import clean, policy, store

ROUTES = {
    **dict.fromkeys(("oral", "po", "by mouth", "mouth"), "oral"),
    **dict.fromkeys(("inhalation", "inhaled", "inhale"), "inhalation"),
    **dict.fromkeys(("sublingual", "sl", "under the tongue"), "sublingual"),
    **dict.fromkeys(("nasal", "intranasal", "in the nose"), "nasal"),
    **dict.fromkeys(("subcutaneous", "subcut", "sc", "sq", "injection"), "subcutaneous"),
    **dict.fromkeys(("transdermal", "patch"), "transdermal"),
    **dict.fromkeys(("topical",), "topical"),
    **dict.fromkeys(("vaginal",), "vaginal"),
}
# The product form decides the route when it names one, whatever `route` says.
FORM_ROUTES = {
    "nasal": "nasal",
    "inhal": "inhalation",
    "inject": "subcutaneous",
    "cartridge": "subcutaneous",
    "syringe": "subcutaneous",
    "transdermal": "transdermal",
    "patch": "transdermal",
    "topical": "topical",
    "vaginal": "vaginal",
    "rectal": "rectal",
}

DoseStatus = Literal[
    "over_maximum", "under_minimum", "within_range", "not_recommended", "cannot_check"
]


class DoseCheck(Strict):
    """Result of `check_dose`.

    - over_maximum: above a dose or frequency limit. See `exceeded` and `ratio_to_max`.
    - not_recommended: the label says not to use the drug at this kidney function.
    - under_minimum: below the lowest effective daily dose in the table.
    - within_range: within every recorded limit. Also read `above_usual_range` and `unchecked`,
      which lists anything that could have lowered the limit but was not recorded.
    - cannot_check: `reason` says why. This is not a pass.

    `ratio_to_max` is the largest of dose/limit across single dose, daily dose and frequency, so
    a tenfold error shows as about 10 or more.
    """

    status: DoseStatus
    ingredient: str
    dose_mg: float
    daily_dose_mg: float
    message: str
    reason: (
        Literal[
            "invalid_input",
            "ingredient_not_in_table",
            "route_or_form_not_covered",
            "age_not_covered",
            "missing_age",
            "missing_weight",
            "weight_not_covered",
            "no_labeled_maximum",
        ]
        | None
    ) = None
    exceeded: list[Literal["single_dose", "daily_dose", "frequency"]] = []
    ratio_to_max: float | None = None
    max_single_mg: float | None = None
    max_daily_mg: float | None = None
    max_doses_per_day: float | None = None
    min_daily_mg: float | None = None
    above_usual_range: bool | None = None  # None: no usual range recorded
    ratio_to_usual: float | None = None
    limit_basis: str | None = None
    unchecked: list[str] = []
    notes: list[str] = []
    record_ids: list[str] = []


class _Limits(Strict):
    max_single: float | None = None
    max_daily: float | None = None
    max_doses: float | None = None
    min_daily: float | None = None
    usual_single: float | None = None
    usual_daily: float | None = None
    weight_based_single: bool = False
    weight_based_daily: bool = False

    def ratios(self, dose: float, per_day: float) -> dict[str, float]:
        pairs = {
            "single_dose": (dose, self.max_single),
            "daily_dose": (dose * per_day, self.max_daily),
            "frequency": (per_day, self.max_doses),
        }
        return {name: value / limit for name, (value, limit) in pairs.items() if limit}


def _within(value: float | None, low: float | None, high: float | None) -> bool | None:
    """Half-open range check. None means the value is unknown and the range needs it."""
    if low is None and high is None:
        return True
    if value is None:
        return None
    return (low is None or value >= low) and (high is None or value < high)


def _smallest(absolute: float | None, scaled: float | None) -> tuple[float | None, bool]:
    """The lower of two limits, and whether it came from body weight."""
    if scaled is not None and (absolute is None or scaled < absolute):
        return scaled, True
    return absolute, False


def _band(data: dict[str, Any], age: float | None, weight: float | None) -> dict[str, Any] | None:
    """Pick the dose band by weight, or by age if there is no weight and the label allows it."""
    bands = data["dose_bands"]
    if weight is None:
        by_age = [b for b in bands if "age_min_years" in b and age is not None]
        return next((b for b in by_age if b["age_min_years"] <= age < b["age_max_years"]), None)
    hits = [b for b in bands if _within(weight, b.get("weight_min_kg"), b.get("weight_max_kg"))]
    if hits:
        return hits[0]
    return bands[-1] if weight >= bands[-1]["weight_min_kg"] else None


def _limits(data: dict[str, Any], weight: float | None) -> _Limits:
    """Limits for one row. With no weight, a row's upper weight bound gives a ceiling."""

    def scaled(field: str, kg: float | None) -> float | None:
        value = data.get(field)
        return value * kg if value is not None and kg is not None else None

    def top(field: str) -> float | None:
        absolute = (data.get(f"{field}_mg") or [None, None])[1]
        per_kg = (data.get(f"{field}_mg_per_kg") or [None, None])[1]
        return _smallest(absolute, per_kg * weight if per_kg and weight else None)[0]

    ceiling = weight or data["population"].get("weight_max_kg")
    max_single, single_by_weight = _smallest(
        data.get("max_single_mg"), scaled("max_single_mg_per_kg", ceiling)
    )
    max_daily, daily_by_weight = _smallest(
        data.get("max_daily_mg"), scaled("max_daily_mg_per_kg", ceiling)
    )
    return _Limits(
        max_single=max_single,
        max_daily=max_daily,
        max_doses=data.get("max_doses_per_day"),
        min_daily=_smallest(data.get("min_daily_mg"), scaled("min_daily_mg_per_kg", weight))[0],
        usual_single=top("usual_single"),
        usual_daily=top("usual_daily"),
        weight_based_single=single_by_weight,
        weight_based_daily=daily_by_weight,
    )


def _needs_weight(data: dict[str, Any]) -> bool:
    return any(key.endswith("_per_kg") and key.startswith("max") for key in data)


def check_dose(
    ingredient: str,
    dose_mg: float,
    doses_per_day: float,
    age: float | None,
    weight_kg: float | None = None,
    crcl_ml_min: float | None = None,
    route: str = "oral",
    form: str | None = None,
) -> DoseCheck:
    """Check one ingredient's dose against the label limits for this patient.

    `dose_mg` is the ingredient amount per dose, so multiply `amount_mg_per_unit` by the units
    per dose. For combination products check each of `dose_basis_ingredients`. `doses_per_day`
    may be a fraction: once weekly is 1/7. `form` is the product form from `lookup_drug`; words
    such as "Extended Release" pick the matching limits, and otherwise immediate release is
    assumed. A form that names a route, such as "Nasal Spray", overrides `route`. Weight-based
    limits allow the tolerance set in policy:weight-dose-rounding.
    """
    name = clean(ingredient)
    numbers = (dose_mg, doses_per_day)
    bad = any(n is None or not isfinite(n) or n <= 0 for n in numbers) or any(
        n is not None and (not isfinite(n) or n < 0) for n in (age, weight_kg, crcl_ml_min)
    )
    daily = 0.0 if bad else dose_mg * doses_per_day

    def cannot(reason: str, message: str, **extra: Any) -> DoseCheck:
        return DoseCheck(
            status="cannot_check",
            ingredient=name,
            dose_mg=dose_mg if not bad else 0.0,
            daily_dose_mg=daily,
            reason=reason,
            message=message,
            **extra,
        )

    if bad or weight_kg == 0:
        return cannot("invalid_input", "Dose, frequency or a patient value is missing or invalid.")

    rows = [r for r in store().table("dose_limits") if r.data["ingredient"] == name]
    if not rows:
        return cannot("ingredient_not_in_table", f"No dose limits are recorded for {name}.")

    words = (form or "").lower()
    release = "extended" if "extended" in words else "immediate"
    named = next((r for word, r in FORM_ROUTES.items() if word in words), None)
    route = named or ROUTES.get(clean(route)) or route
    rows = [r for r in rows if r.data["route"] == route and r.data["release"] in (release, "any")]
    if any("form_contains" in r.data for r in rows):  # products of one drug with different doses
        rows = [r for r in rows if any(f.lower() in words for f in r.data["form_contains"])]
    if not rows:
        return cannot(
            "route_or_form_not_covered",
            f"No limits are recorded for {name} by this route and form ({release} release).",
        )

    people = [(r, r.data["population"]) for r in rows]
    rows = [
        r
        for r, p in people
        if _within(age, p.get("age_min_years"), p.get("age_max_years")) is not False
    ]
    if not rows:
        return cannot("age_not_covered", f"No limits are recorded for {name} at age {age:g}.")
    people = [(r, r.data["population"]) for r in rows]
    rows = [
        r
        for r, p in people
        if _within(weight_kg, p.get("weight_min_kg"), p.get("weight_max_kg")) is not False
    ]
    if not rows:
        return cannot("weight_not_covered", f"No limits are recorded for {name} at this weight.")

    age_unknown = any(
        _within(age, p.get("age_min_years"), p.get("age_max_years")) is None
        for p in (r.data["population"] for r in rows)
    )
    weight_unknown = weight_kg is None and (
        len(rows) > 1
        or any(
            _needs_weight(r.data) or {"weight_min_kg", "weight_max_kg"} & set(r.data["population"])
            for r in rows
        )
    )
    if age_unknown or weight_unknown:
        return _without_patient_details(
            cannot, rows, name, dose_mg, doses_per_day, "missing_age" if age_unknown else None
        )
    return _check_row(cannot, rows[0], name, dose_mg, doses_per_day, age, weight_kg, crcl_ml_min)


def _without_patient_details(
    cannot: Any, rows: list[Record], name: str, dose: float, per_day: float, reason: str | None
) -> DoseCheck:
    """Age or weight is missing: only a dose too high for every possible patient is a finding."""
    reason = reason or "missing_weight"
    missing = reason.removeprefix("missing_")
    ids = [r.id for r in rows]
    options = []
    for row in rows:
        data = row.data
        if "dose_bands" in data:
            data = {**data, "max_single_mg": max(b["max_single_mg"] for b in data["dose_bands"])}
        options.append((_limits(data, None), row))
    # The most lenient row decides, so the ratio is never overstated.
    ratios = [(max(lim.ratios(dose, per_day).values(), default=0.0), lim) for lim, _ in options]
    ratio, limits = min(ratios, key=lambda pair: pair[0])
    tolerance = 1 + policy("weight-dose-rounding").data["tolerance_fraction"]
    if ratio <= tolerance:
        return cannot(
            f"missing_{missing}",
            f"The {name} limit depends on {missing}, which is not recorded.",
            record_ids=ids,
        )
    return DoseCheck(
        status="over_maximum",
        ingredient=name,
        dose_mg=dose,
        daily_dose_mg=dose * per_day,
        message=f"{ratio:.1f} times the highest limit for any patient, even without {missing}.",
        exceeded=[k for k, v in limits.ratios(dose, per_day).items() if v > 1],
        ratio_to_max=round(ratio, 3),
        max_single_mg=limits.max_single,
        max_daily_mg=limits.max_daily,
        max_doses_per_day=limits.max_doses,
        unchecked=[f"{missing} not recorded"],
        record_ids=ids,
    )


def _check_row(
    cannot: Any,
    row: Record,
    name: str,
    dose: float,
    per_day: float,
    age: float | None,
    weight: float | None,
    crcl: float | None,
) -> DoseCheck:
    data = row.data
    notes: list[str] = []
    unchecked: list[str] = []
    ids = [row.id]
    daily = dose * per_day

    if "dose_bands" in data:
        band = _band(data, age, weight)
        if band is None:
            reason = "missing_weight" if weight is None else "weight_not_covered"
            return cannot(reason, f"The {name} dose chart does not cover this.", record_ids=ids)
        if weight is None:
            notes.append("Weight not recorded; the label's age column was used.")
        single = band["max_single_mg"]
        data = {**data, "max_single_mg": single, "max_daily_mg": single * data["max_doses_per_day"]}

    limits = _limits(data, weight)
    not_recommended = False
    if data.get("renal"):
        if crcl is None:
            unchecked.append("kidney function not recorded; this drug has a kidney limit")
        for band in data["renal"]:
            if crcl is None or not _within(crcl, band.get("crcl_min"), band.get("crcl_max")):
                continue
            not_recommended = band.get("not_recommended", False)
            factor = band.get("daily_factor", 1)
            caps = {
                "max_single": (limits.max_single, band.get("max_single_mg")),
                "max_daily": (
                    limits.max_daily and limits.max_daily * factor,
                    band.get("max_daily_mg"),
                ),
                "max_doses": (limits.max_doses, band.get("max_doses_per_day")),
            }
            lowest = {k: min((v for v in pair if v), default=None) for k, pair in caps.items()}
            # Usual and minimum doses assume normal kidneys.
            limits = limits.model_copy(
                update={**lowest, "min_daily": None, "usual_single": None, "usual_daily": None}
            )
            notes.append("Limits adjusted for kidney function.")

    ratios = limits.ratios(dose, per_day)
    ratio = round(max(ratios.values()), 3) if ratios else None
    tolerance = 1 + policy("weight-dose-rounding").data["tolerance_fraction"]
    allowed = {
        "single_dose": tolerance if limits.weight_based_single else 1.0,
        "daily_dose": tolerance if limits.weight_based_daily else 1.0,
        "frequency": 1.0,
    }
    exceeded = [k for k, value in ratios.items() if value > allowed[k] + 1e-4]
    if limits.weight_based_single or limits.weight_based_daily:
        ids.append("policy:weight-dose-rounding")

    usual = [
        value / top
        for value, top in ((dose, limits.usual_single), (daily, limits.usual_daily))
        if top
    ]
    ratio_to_usual = round(max(usual), 3) if usual else None
    above_usual = ratio_to_usual > 1.0001 if ratio_to_usual else None

    common: dict[str, Any] = dict(
        ratio_to_max=ratio,
        max_single_mg=limits.max_single,
        max_daily_mg=limits.max_daily,
        max_doses_per_day=limits.max_doses,
        min_daily_mg=limits.min_daily,
        above_usual_range=above_usual,
        ratio_to_usual=ratio_to_usual,
        limit_basis=data["limit_basis"],
        unchecked=unchecked,
        notes=notes + ([data["review_note"]] if data.get("review_note") else []),
        record_ids=ids,
    )
    if not ratios and above_usual:
        return cannot(
            "no_labeled_maximum",
            f"{ratio_to_usual:g} times the usual {name} dose, but the label states no maximum.",
            **common,
        )
    if not_recommended:
        status, message = "not_recommended", f"{name} is not recommended at this kidney function."
    elif exceeded:
        status = "over_maximum"
        message = f"{ratio:g} times the maximum ({', '.join(exceeded).replace('_', ' ')})."
    elif limits.min_daily and daily < limits.min_daily / tolerance - 1e-6:
        status = "under_minimum"
        message = f"{daily:g} mg a day is below the minimum of {limits.min_daily:g} mg."
    else:
        status = "within_range"
        message = "Within the recorded limits" + (
            ", but above the usual range." if above_usual else "."
        )
    return DoseCheck(
        status=status,
        ingredient=name,
        dose_mg=dose,
        daily_dose_mg=daily,
        message=message,
        exceeded=exceeded,
        **common,
    )
