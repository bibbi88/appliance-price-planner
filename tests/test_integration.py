from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from custom_components.appliance_price_planner.const import DOMAIN

TZ = ZoneInfo("Europe/Helsinki")
PRICE = "sensor.nordpool_kwh_fi_eur_3_10_0255"


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    yield


def _prices(day0):
    raw_today, raw_tomorrow = [], []
    for d, target in ((0, raw_today), (1, raw_tomorrow)):
        for q in range(96):
            s = day0 + timedelta(days=d, minutes=15 * q)
            hour = s.hour
            v = 0.02 if (d == 1 and 3 <= hour < 5) else 0.15  # cheap 03-05 tomorrow
            target.append({"start": s, "end": s + timedelta(minutes=15), "value": v})
    return {"raw_today": raw_today, "raw_tomorrow": raw_tomorrow, "tomorrow_valid": True,
            "unit_of_measurement": "EUR/kWh"}


async def _setup_world(hass, freezer):
    await hass.config.async_set_time_zone("Europe/Helsinki")
    now = datetime(2026, 12, 8, 16, 0, tzinfo=TZ)
    freezer.move_to(now)
    day0 = datetime(2026, 12, 8, tzinfo=TZ)
    hass.states.async_set(PRICE, "0.15", _prices(day0))
    # Fake WashData device + one program sensor
    wd_entry = MockConfigEntry(domain="ha_washdata", title="Tvättmaskin")
    wd_entry.add_to_hass(hass)
    dev = dr.async_get(hass).async_get_or_create(
        config_entry_id=wd_entry.entry_id, identifiers={("ha_washdata", "x")}, name="Tvättmaskin")
    ent = er.async_get(hass).async_get_or_create(
        "sensor", "ha_washdata", f"{wd_entry.entry_id}_profile_count_abcd1234",
        device_id=dev.id, config_entry=wd_entry, suggested_object_id="tvattmaskin_profile_cotton_60_count")
    hass.states.async_set(ent.entity_id, "12", {
        "friendly_name": "Tvättmaskin Antal cykler för profil Bomull 60",
        "power_profile": [2000, 2000, 300, 300, 300, 300, 100, 100],
        "power_profile_interval_min": 15, "average_length_min": 115,
        "average_consumption_kwh": 1.4})
    return dev, ent


async def test_full_flow(hass: HomeAssistant, freezer):
    dev, prof = await _setup_world(hass, freezer)
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {
        "name": "Tvättmaskin plan", "price_entity": PRICE, "washdata_device": dev.id,
        "earliest_start": "22:00:00", "latest_finish": "07:00:00", "step_minutes": 5})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()

    states = {s.entity_id: s for s in hass.states.async_all() if "plan" in s.entity_id}
    for s in sorted(states): print(s, states[s].state)
    sel = states["select.tvattmaskin_plan_program"]
    print(sel.attributes["options"])
    assert "Bomull 60" in sel.attributes["options"]
    # program auto-selected (first WashData program)
    assert sel.state == "Bomull 60"
    best = hass.states.get("sensor.tvattmaskin_plan_best_start")
    print(best.state, dict(best.attributes))
    # heating (first 30 min) should land in 03:00-05:00 cheap slot; program 115 min ends <= 05:00 ideally
    start = datetime.fromisoformat(best.state).astimezone(TZ)
    assert start.date().day == 9 and 3 <= start.hour < 5
    cost = hass.states.get("sensor.tvattmaskin_plan_estimated_cost")
    assert cost.attributes["unit_of_measurement"] == "EUR"
    assert abs(float(cost.state) - 1.4 * 0.02) < 1e-3
    assert hass.states.get("binary_sensor.tvattmaskin_plan_start_now").state == "off"

    # Switch to manual + change window via services
    await hass.services.async_call("select", "select_option",
        {"entity_id": "select.tvattmaskin_plan_program", "option": "Manual"}, blocking=True)
    await hass.services.async_call("time", "set_value",
        {"entity_id": "time.tvattmaskin_plan_latest_finish", "time": "02:00:00"}, blocking=True)
    best = hass.states.get("sensor.tvattmaskin_plan_best_start")
    print("manual", best.state, best.attributes["status"], best.attributes["window_end"])
    assert best.attributes["status"] == "ok"
    assert datetime.fromisoformat(best.attributes["window_end"]).hour == 2

    # Move time to the best start -> start_now on
    await hass.services.async_call("time", "set_value",
        {"entity_id": "time.tvattmaskin_plan_latest_finish", "time": "07:00:00"}, blocking=True)
    await hass.services.async_call("select", "select_option",
        {"entity_id": "select.tvattmaskin_plan_program", "option": "Bomull 60"}, blocking=True)
    best_dt = datetime.fromisoformat(hass.states.get("sensor.tvattmaskin_plan_best_start").state)
    freezer.move_to(best_dt + timedelta(seconds=5))
    async_fire_time_changed(hass, best_dt + timedelta(seconds=5))
    await hass.async_block_till_done()
    assert hass.states.get("binary_sensor.tvattmaskin_plan_start_now").state == "on"

    # Service with response
    resp = await hass.services.async_call(DOMAIN, "find_best_start",
        {"price_entity": PRICE, "program_entity": prof.entity_id,
         "earliest_start": "16:00", "latest_finish": "23:00"}, blocking=True, return_response=True)
    print(resp)
    assert resp["status"] == "ok" and resp["cost_unit"] == "EUR"

    # Options flow + reload keeps working
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    r = await hass.config_entries.options.async_init(entry.entry_id)
    r = await hass.config_entries.options.async_configure(r["flow_id"], {"price_entity": PRICE, "step_minutes": 15})
    assert r["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    st = hass.states.get("sensor.tvattmaskin_plan_best_start")
    assert st.attributes["status"] == "program_not_found"  # WashData device removed
    r = await hass.config_entries.options.async_init(entry.entry_id)
    r = await hass.config_entries.options.async_configure(r["flow_id"], {"price_entity": PRICE, "washdata_device": dev.id, "step_minutes": 15})
    await hass.async_block_till_done()
    assert hass.states.get("select.tvattmaskin_plan_program").state == "Bomull 60"
    assert hass.states.get("sensor.tvattmaskin_plan_best_start").state not in ("unavailable", "unknown")


async def test_restore_after_restart(hass: HomeAssistant, freezer):
    from homeassistant.core import State
    from pytest_homeassistant_custom_component.common import mock_restore_cache
    dev, prof = await _setup_world(hass, freezer)
    mock_restore_cache(hass, [
        State("select.tvattmaskin_plan_program", "Manual"),
        State("time.tvattmaskin_plan_latest_finish", "06:00:00"),
        State("number.tvattmaskin_plan_manual_program_length", "90"),
    ])
    entry = MockConfigEntry(domain=DOMAIN, title="Tvättmaskin plan", data={
        "price_entity": PRICE, "washdata_device": dev.id, "earliest_start": "22:00:00",
        "latest_finish": "07:00:00", "step_minutes": 5})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    st = hass.states.get("sensor.tvattmaskin_plan_best_start")
    assert st.attributes["program"] == "Manual" and st.attributes["duration_min"] == 90
    assert st.attributes["window_end"].startswith("2026-12-09T06:00")
