from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo
from custom_components.appliance_price_planner.planner import (
    PriceSlot, build_load, plan, resolve_window, parse_prices)

TZ = ZoneInfo("Europe/Helsinki")

def slots(start, prices, minutes=15):
    out = []
    for i, p in enumerate(prices):
        s = start + timedelta(minutes=minutes * i)
        out.append(PriceSlot(s, s + timedelta(minutes=minutes), p))
    return out

def test_window_over_midnight():
    now = datetime(2026, 12, 8, 16, 0, tzinfo=TZ)
    s, e = resolve_window(now, time(22), time(7))
    assert s == datetime(2026, 12, 8, 22, tzinfo=TZ) and e == datetime(2026, 12, 9, 7, tzinfo=TZ)
    now = datetime(2026, 12, 9, 3, 0, tzinfo=TZ)  # inside last night's window
    s, e = resolve_window(now, time(22), time(7))
    assert s == datetime(2026, 12, 8, 22, tzinfo=TZ)
    now = datetime(2026, 12, 9, 8, 0, tzinfo=TZ)
    s, e = resolve_window(now, time(22), time(7))
    assert s == datetime(2026, 12, 9, 22, tzinfo=TZ)

def test_same_day_window():
    now = datetime(2026, 12, 8, 9, 0, tzinfo=TZ)
    s, e = resolve_window(now, time(8), time(17))
    assert s.hour == 8 and e.hour == 17 and s.date() == now.date()

def test_profile_weighting_prefers_cheap_heater_slot():
    # Program: 2 kW for the first 30 min (heating), 100 W for 60 min.
    load = build_load([2000, 2000, 100, 100, 100, 100], 15, 90, None)
    assert len(load) == 90
    t0 = datetime(2026, 12, 8, 0, 0, tzinfo=TZ)
    # cheap only 01:00-01:30, very expensive after
    prices = [0.20] * 4 + [0.01] * 2 + [0.30] * 10 + [0.05] * 8
    r = plan(slots(t0, prices), load, t0, t0 + timedelta(hours=6), t0, step_min=15)
    assert r.status == "ok"
    assert r.best_start == t0 + timedelta(hours=1)  # heating in cheapest slot
    assert r.savings > 0

def test_flat_load_and_energy_scaling():
    load = build_load([1000, 1000], 15, 30, 1.0)  # curve 0.5 kWh scaled to 1.0
    assert abs(sum(load) / 60000 - 1.0) < 1e-9
    flat = build_load(None, None, 60, 0.6)
    assert len(flat) == 60 and abs(flat[0] - 600) < 1e-9

def test_no_fit_and_incomplete_prices():
    t0 = datetime(2026, 12, 8, 20, 0, tzinfo=TZ)
    p = slots(t0, [0.1] * 8)  # prices only until 22:00
    load = build_load(None, None, 180, 1.0)
    r = plan(p, load, t0, t0 + timedelta(hours=10), t0)
    assert r.status == "no_fit" and r.prices_complete is False
    load = build_load(None, None, 60, 1.0)
    r = plan(p, load, t0, t0 + timedelta(hours=10), t0)
    assert r.status == "ok" and r.prices_complete is False and r.best_end <= t0 + timedelta(hours=2)

def test_now_not_on_grid_and_hourly_prices():
    t0 = datetime(2026, 12, 8, 0, 0, tzinfo=TZ)
    p = slots(t0, [0.3, 0.2, 0.1, 0.4], minutes=60)
    now = t0 + timedelta(minutes=7, seconds=30)
    load = build_load(None, None, 60, 1.0)
    r = plan(p, load, t0, t0 + timedelta(hours=4), now, step_min=5)
    assert r.best_start == t0 + timedelta(hours=2)
    assert abs(r.best_cost - 0.1) < 1e-6
    assert abs(r.earliest_cost - (53/60*0.3 + 7/60*0.2)) < 1e-3  # started 00:07

def test_parse_strings_and_dupes():
    attrs = {"raw_today": [{"start": "2026-12-08T00:00:00+02:00", "end": "2026-12-08T00:15:00+02:00", "value": 0.1},
                           {"start": "bad", "end": None, "value": 1}],
             "raw_tomorrow": [{"start": "2026-12-08T00:00:00+02:00", "end": "2026-12-08T00:15:00+02:00", "value": 0.2},
                              {"start": "2026-12-09T00:00:00+02:00", "end": "2026-12-09T00:15:00+02:00", "value": None}]}
    s = parse_prices(attrs)
    assert len(s) == 1
