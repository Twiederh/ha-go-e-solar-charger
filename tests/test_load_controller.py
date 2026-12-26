"""Lastverteilung im Ganzen, gegen eine nachgebaute go-e (frc, amp, nrg)."""
import time
from unittest.mock import patch

import pytest

from custom_components.go_e_solar_charger.const import DOMAIN

from .test_integration import (
    PV_BATTERY_ENTITY, PV_GRID_ENTITY, PV_SOC_ENTITY, PV_SOLAR_ENTITY,
    ZOE_CHARGING_ENTITY, ZOE_CONNECTED_ENTITY, ZOE_SOC_ENTITY, _make_entry, _state,
)

CLIENT = "custom_components.go_e_solar_charger.goe_client.GoEClient"
SWITCH = "switch.go_e_solar_charger_lastverteilung_aktiviert"
STATUS = "sensor.go_e_solar_charger_lastverteilung_status"
TESLA_W, TESLA_A = "sensor.twc_leistung", "number.tesla_ampere"
NEUTRAL, OFF, ON = 0, 1, 2
pytestmark = pytest.mark.usefixtures("enable_custom_integrations")


class Charger:
    def __init__(self):
        self.values = {"frc": NEUTRAL, "amp": 16, "mca": 6}
        self.draw_amp = 0
        self.log = []
        self.offline = False


@pytest.fixture
def goe():
    c = Charger()

    async def _set(self, key, value):
        if c.offline:
            raise RuntimeError("offline")
        c.log.append((key, value))
        c.values[key] = value

    async def status(self):
        if c.offline:
            raise RuntimeError("offline")
        a = c.draw_amp
        return {**c.values, "nrg": [230] * 3 + [0] + [a] * 3 + [a * 230] * 3 + [0, a * 690]}

    async def push(self, values):
        pass

    with patch(f"{CLIENT}._set", _set), patch(f"{CLIENT}.get_load_status", status), patch(
            f"{CLIENT}.push_pv_values", push):
        yield c


async def _setup(hass, tesla_kw="0", tesla_a="16", **config):
    for e, v in {ZOE_SOC_ENTITY: "50", ZOE_CHARGING_ENTITY: "off", ZOE_CONNECTED_ENTITY: "on",
                 PV_SOC_ENTITY: "10", PV_SOLAR_ENTITY: "0", PV_GRID_ENTITY: "0",
                 PV_BATTERY_ENTITY: "0", TESLA_A: tesla_a}.items():
        hass.states.async_set(e, v)
    hass.states.async_set(TESLA_W, tesla_kw, {"unit_of_measurement": "kW"})

    async def set_value(call):
        hass.states.async_set(call.data["entity_id"], str(call.data["value"]))

    hass.services.async_register("number", "set_value", set_value)
    entry = await _make_entry(hass, load_other_power_entity_ids=[TESLA_W],
                              load_other_amp_entity_id=TESLA_A, **config)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    # Die Zahlen-Plattform hat den Dienst ueberschrieben.
    hass.services.async_register("number", "set_value", set_value)
    return entry, hass.data[DOMAIN][entry.entry_id]["load"]


async def _switch(hass, on):
    await hass.services.async_call("switch", "turn_on" if on else "turn_off",
                                   {"entity_id": SWITCH}, blocking=True)
    await hass.async_block_till_done()


async def _tesla(hass, kw):
    hass.states.async_set(TESLA_W, str(kw), {"unit_of_measurement": "kW"})
    await hass.async_block_till_done()


def _wait(load, seconds=200):
    for key in ("_changed_at", "_other_changed_at", "_missing_since", "_overdraw_since"):
        if getattr(load, key) is not None:
            setattr(load, key, time.monotonic() - seconds)


def _amps(hass, goe):
    return goe.values["amp"], int(float(_state(hass, TESLA_A)))


async def test_off_by_default_and_silent(hass, goe):
    await _setup(hass, tesla_kw="11")
    assert _state(hass, SWITCH) == "off" and _state(hass, STATUS) == "Deaktiviert"
    assert goe.log == []


async def test_sharing_like_the_automation(hass, goe):
    _, load = await _setup(hass)
    hass.states.async_set(PV_GRID_ENTITY, "22080")  # alles aus dem Netz
    goe.draw_amp = 16
    await _switch(hass, True)
    assert _amps(hass, goe) == (16, 16)
    await _tesla(hass, 11)
    assert _amps(hass, goe) == (10, 8)
    goe.draw_amp = 10  # haelt sich an die Vorgabe
    # Tesla fertig: beide zurueck auf 16, die go-e nach der Wartezeit.
    await _tesla(hass, 0)
    assert _amps(hass, goe) == (10, 16)
    _wait(load)
    await load.async_evaluate()
    assert _amps(hass, goe) == (16, 16)


async def test_more_with_pv_and_down_again_at_once(hass, goe):
    _, load = await _setup(hass)
    goe.draw_amp = 10
    await _switch(hass, True)
    await _tesla(hass, 5.52)
    assert _amps(hass, goe) == (10, 8)
    hass.states.async_set(PV_GRID_ENTITY, "-9660")  # 14 A je Phase zusaetzlich
    await hass.async_block_till_done()
    assert _amps(hass, goe) == (10, 8)
    _wait(load)
    await load.async_evaluate()
    assert _amps(hass, goe) == (16, 16)
    hass.states.async_set(PV_GRID_ENTITY, "0")
    hass.states.async_set(PV_BATTERY_ENTITY, "9000")
    await hass.async_block_till_done()
    assert _amps(hass, goe) == (10, 8)


async def test_drivers_lower_current_stays(hass, goe):
    await _setup(hass, tesla_a="6")
    goe.draw_amp = 16
    await _switch(hass, True)
    await _tesla(hass, 4)
    await _tesla(hass, 0)
    assert _amps(hass, goe)[1] == 6


async def test_switching_off_restores_everything(hass, goe):
    _, load = await _setup(hass)
    goe.draw_amp = 16
    await _switch(hass, True)
    await _tesla(hass, 11)
    await _switch(hass, False)
    assert _amps(hass, goe) == (16, 16)
    assert load.gate.cap is None


async def test_forced_charging_cannot_bypass_a_block(hass, goe):
    entry, load = await _setup(hass)
    load.limit_amp = 35
    goe.draw_amp = 16
    hass.states.async_set(PV_GRID_ENTITY, "30000")
    await _switch(hass, True)
    assert goe.values["frc"] == OFF
    goe.draw_amp = 0
    cheap = hass.data[DOMAIN][entry.entry_id]["cheap"]._goe
    await cheap.force_charging_on()
    assert goe.values["frc"] == OFF
    # Platz da: erst nach der Wartezeit, dann mit dem letzten Wunsch.
    hass.states.async_set(PV_GRID_ENTITY, "0")
    await hass.async_block_till_done()
    assert goe.values["frc"] == OFF
    _wait(load)
    await load.async_evaluate()
    assert goe.values["frc"] == ON


async def test_block_survives_restart_and_wish_is_kept(hass, goe):
    entry, load = await _setup(hass)
    load.limit_amp = 35
    goe.values["frc"] = ON
    hass.states.async_set(PV_GRID_ENTITY, "30000")
    await _switch(hass, True)
    assert goe.values["frc"] == OFF
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.data[DOMAIN][entry.entry_id]["load"].gate.want_frc == ON
    await _switch(hass, False)
    assert goe.values["frc"] == ON


async def test_removing_the_entry_releases_the_charger(hass, goe):
    entry, load = await _setup(hass)
    load.limit_amp = 35
    hass.states.async_set(PV_GRID_ENTITY, "30000")
    await _switch(hass, True)
    assert goe.values["frc"] == OFF
    await hass.config_entries.async_remove(entry.entry_id)
    assert goe.values["frc"] == NEUTRAL


async def test_change_in_the_app_is_the_new_wish(hass, goe):
    _, load = await _setup(hass)
    await _switch(hass, True)
    goe.values["frc"] = OFF
    await load.async_evaluate()
    assert goe.values["frc"] == OFF
    assert "steht auf Laden aus" in _state(hass, STATUS)


async def test_ignored_current_leads_to_a_stop(hass, goe):
    _, load = await _setup(hass)
    goe.draw_amp = 16
    await _switch(hass, True)
    await _tesla(hass, 5.52)
    await load.async_evaluate()  # go-e zieht weiter 16 statt 10 A
    assert goe.values["frc"] != OFF
    _wait(load, 40)
    await load.async_evaluate()
    assert goe.values["frc"] == OFF


async def test_lost_command_to_the_tesla_is_repeated(hass, goe):
    _, load = await _setup(hass)
    hass.states.async_set(PV_GRID_ENTITY, "22080")
    goe.draw_amp = 16
    await _switch(hass, True)
    await _tesla(hass, 11)
    lost = []

    async def swallow(call):
        lost.append(call.data["value"])

    hass.services.async_register("number", "set_value", swallow)
    await _tesla(hass, 0)
    assert lost == [16] and _amps(hass, goe)[1] == 8
    await load.async_evaluate()
    assert lost == [16]  # nicht bei jedem Takt
    _wait(load)
    await load.async_evaluate()
    assert lost == [16, 16]


async def test_offline_is_retried(hass, goe):
    _, load = await _setup(hass)
    hass.states.async_set(PV_GRID_ENTITY, "22080")
    goe.draw_amp = 16
    await _switch(hass, True)
    goe.offline = True
    await _tesla(hass, 11)
    assert "fehlgeschlagen" in _state(hass, STATUS)
    goe.offline = False
    await load.async_evaluate()
    assert _amps(hass, goe) == (10, 8)


async def test_readings_do_not_flood_the_database(hass, goe):
    _, load = await _setup(hass)
    await _switch(hass, True)
    assert "kein Auto laedt" in _state(hass, STATUS)
    first = hass.states.get(STATUS)
    for watt in ("100", "200", "300"):
        hass.states.async_set(PV_GRID_ENTITY, watt)
        await hass.async_block_till_done()
    assert hass.states.get(STATUS) is first
    load._shown_at = time.monotonic() - 61
    await load.async_evaluate()
    assert hass.states.get(STATUS).attributes["netz_w"] == 300
    # Eine neue Entscheidung erscheint sofort.
    goe.draw_amp = 10
    await _tesla(hass, 5)
    assert "beide laden" in _state(hass, STATUS)
