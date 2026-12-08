"""Pure planning logic (no Home Assistant imports, easy to test)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
import math
from typing import Any


@dataclass
class PriceSlot:
    """One price period (15 min or 60 min)."""

    start: datetime
    end: datetime
    price: float


@dataclass
class PlanResult:
    """Result of one planning run."""

    status: str  # ok | no_fit | no_load | no_prices
    window_start: datetime | None = None
    window_end: datetime | None = None
    duration_min: int = 0
    energy_kwh: float = 0.0
    best_start: datetime | None = None
    best_end: datetime | None = None
    best_cost: float | None = None
    earliest_cost: float | None = None
    worst_cost: float | None = None
    savings: float | None = None
    prices_complete: bool = True
    price_until: datetime | None = None
    alternatives: list[dict[str, Any]] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        """Serialisable dict (for service responses)."""
        out: dict[str, Any] = {}
        for key, val in self.__dict__.items():
            out[key] = val.isoformat() if isinstance(val, datetime) else val
        return out


def _to_dt(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value
    if isinstance(value, str):
        try:
            return datetime.fromisoformat(value)
        except ValueError:
            return None
    return None


def parse_prices(attrs: dict[str, Any]) -> list[PriceSlot]:
    """Read raw_today / raw_tomorrow from a Nordpool (HACS) sensor."""
    slots: dict[datetime, PriceSlot] = {}
    for key in ("raw_today", "raw_tomorrow"):
        for item in attrs.get(key) or []:
            if not isinstance(item, dict):
                continue
            start = _to_dt(item.get("start"))
            end = _to_dt(item.get("end"))
            value = item.get("value")
            if start is None or end is None or value is None:
                continue
            try:
                price = float(value)
            except (TypeError, ValueError):
                continue
            if math.isnan(price) or end <= start:
                continue
            slots[start] = PriceSlot(start, end, price)
    return [slots[k] for k in sorted(slots)]


def build_load(
    power_profile: list[float] | None,
    interval_min: float | None,
    duration_min: float | None,
    energy_kwh: float | None,
) -> list[float]:
    """Return the program's power use in watts, one value per minute."""
    if power_profile:
        step = max(1, int(round(float(interval_min or 15))))
        watts: list[float] = []
        for w in power_profile:
            try:
                val = max(0.0, float(w))
            except (TypeError, ValueError):
                val = 0.0
            watts.extend([val] * step)
        if duration_min and 0 < duration_min < len(watts):
            watts = watts[: int(math.ceil(duration_min))]
        # Scale so the curve's energy matches the learned average energy.
        if energy_kwh and energy_kwh > 0:
            curve_kwh = sum(watts) / 60000.0
            if curve_kwh > 0:
                factor = energy_kwh / curve_kwh
                watts = [w * factor for w in watts]
        return watts
    if duration_min and duration_min > 0 and energy_kwh and energy_kwh > 0:
        minutes = int(math.ceil(duration_min))
        avg_w = energy_kwh * 60000.0 / minutes
        return [avg_w] * minutes
    return []


def resolve_window(now: datetime, earliest: time, latest: time) -> tuple[datetime, datetime]:
    """Next (or current) occurrence of the daily window earliest -> latest finish.

    If latest <= earliest the window runs over midnight (e.g. 22:00 -> 07:00).
    """
    tz = now.tzinfo
    today: date = now.date()
    start = datetime.combine(today, earliest, tzinfo=tz)
    end = datetime.combine(today, latest, tzinfo=tz)
    if end <= start:
        end += timedelta(days=1)
    if start - timedelta(days=1) <= now < end - timedelta(days=1):
        return start - timedelta(days=1), end - timedelta(days=1)
    if now >= end:
        return start + timedelta(days=1), end + timedelta(days=1)
    return start, end


def _floor_minute(dt: datetime) -> datetime:
    return dt.replace(second=0, microsecond=0)


def plan(
    slots: list[PriceSlot],
    load_w: list[float],
    window_start: datetime,
    window_end: datetime,
    now: datetime,
    step_min: int = 5,
    alternatives: int = 3,
) -> PlanResult:
    """Find the start time with the lowest cost that finishes inside the window."""
    duration = len(load_w)
    energy = round(sum(load_w) / 60000.0, 3)
    res = PlanResult(
        status="ok",
        window_start=window_start,
        window_end=window_end,
        duration_min=duration,
        energy_kwh=energy,
    )
    if not duration:
        res.status = "no_load"
        return res
    if not slots:
        res.status = "no_prices"
        return res

    price_until = slots[-1].end
    res.price_until = price_until
    res.prices_complete = price_until >= window_end
    end_limit = min(window_end, price_until)
    first = _floor_minute(max(window_start, now))
    t0 = first
    total_min = int((end_limit - t0).total_seconds() // 60)
    if total_min < duration:
        res.status = "no_fit"
        return res

    # Price for every minute from t0 (None where no price is known).
    minute_price: list[float | None] = [None] * total_min
    for slot in slots:
        a = int(math.ceil((slot.start - t0).total_seconds() / 60))
        b = int(math.ceil((slot.end - t0).total_seconds() / 60))
        for i in range(max(a, 0), min(b, total_min)):
            minute_price[i] = slot.price

    kw_per_min = [w / 60000.0 for w in load_w]  # kWh used in each minute

    def cost_at(offset: int) -> float | None:
        total = 0.0
        for i, kwh in enumerate(kw_per_min):
            p = minute_price[offset + i]
            if p is None:
                return None
            total += kwh * p
        return total

    # Candidate offsets: the first possible minute, then every step on a clean grid.
    step = max(1, int(step_min))
    offsets = [0]
    minute_of_day = t0.hour * 60 + t0.minute
    nxt = (step - minute_of_day % step) % step or step
    while nxt + duration <= total_min:
        offsets.append(nxt)
        nxt += step

    results: list[tuple[float, int]] = []
    for off in offsets:
        if off + duration > total_min:
            continue
        c = cost_at(off)
        if c is not None:
            results.append((c, off))
    if not results:
        res.status = "no_fit"
        return res

    earliest = next((c for c, o in results if o == 0), results[0][0])
    best_cost, best_off = min(results, key=lambda r: (round(r[0], 9), r[1]))
    res.best_start = t0 + timedelta(minutes=best_off)
    res.best_end = res.best_start + timedelta(minutes=duration)
    res.best_cost = round(best_cost, 4)
    res.earliest_cost = round(earliest, 4)
    res.worst_cost = round(max(c for c, _ in results), 4)
    res.savings = round(earliest - best_cost, 4)

    # A few clearly different alternatives (at least 30 min apart).
    picked: list[int] = []
    for c, off in sorted(results, key=lambda r: (r[0], r[1])):
        if all(abs(off - p) >= 30 for p in picked):
            picked.append(off)
            res.alternatives.append(
                {
                    "start": (t0 + timedelta(minutes=off)).isoformat(),
                    "end": (t0 + timedelta(minutes=off + duration)).isoformat(),
                    "cost": round(c, 4),
                }
            )
        if len(picked) >= alternatives:
            break
    return res
