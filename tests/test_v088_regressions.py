"""Regression tests for the v0.8.8 fixes. Uses a small fake go-e that keeps
its own `frc`, so the tests check what the charger ends up doing."""
import asyncio
from datetime import datetime, timedelta
from unittest.mock import AsyncMock, patch

import pytest
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.go_e_solar_charger.const import DOMAIN
from custom_components.go_e_solar_charger.pv_direct_logic import evaluate as direct_evaluate
from homeassistant.util import dt as dt_util

from .test_integration import (
    CHEAP_FORECAST_ENTITY,
    CHEAP_PRICE_CHEAP,
    CHEAP_PRICE_ENTITY,
    CHEAP_PRICE_EXPENSIVE,
    PV_BATTERY_ENTITY,
    PV_GRID_ENTITY,
    PV_SOC_ENTITY,
    PV_SOLAR_ENTITY,
    ZOE_CHARGING_ENTITY,
    ZOE_CONNECTED_ENTITY,
    ZOE_SOC_ENTITY,
    _make_entry,
    _state,
)
from .test_pv_direct_logic import _base

CLIENT = "custom_components.go_e_solar_charger.goe_client.GoEClient"
PREFIX = "go_e_solar_charger"
CHEAP_STATUS = f"sensor.{PREFIX}_guenstigstrom_status"
NEUTRAL, OFF, ON = 0, 1, 2

pytestmark = pytest.mark.usefixtures("enable_custom_integrations")


class FakeGoE:
    def __init__(self):
        self.frc = NEUTRAL
        self.log = []
        self.offline = False
        self.power_w = None
        self.car = 1


@pytest.fixture
def goe():
    fake = FakeGoE()

    def command(name, frc=None):
        async def call(self, *args):
            await asyncio.sleep(0)  # like a real request: others get to run
            if fake.offline:
                raise RuntimeError("offline")
            fake.log.append(name)
            if frc is not None:
                fake.frc = frc

        return patch(f"{CLIENT}.{name}", call)

    async def power(self):
        return fake.power_w

    async def car(self):
        return fake.car

    with command("stop_charging", OFF), command("release", NEUTRAL), command(
        "force_charging_on", ON
    ), command("set_amp"), command("set_phase_mode"), command("push_pv_values"), patch(
        f"{CLIENT}.get_total_power_w", power
    ), patch(f"{CLIENT}.get_car_state", car):
        yield fake


async def _setup(hass, **states):
    defaults = {
        ZOE_SOC_ENTITY: "50",
        ZOE_CHARGING_ENTITY: "off",
        ZOE_CONNECTED_ENTITY: "on",
        PV_SOC_ENTITY: "10",
        PV_SOLAR_ENTITY: "0",
        PV_GRID_ENTITY: "0",
        PV_BATTERY_ENTITY: "0",
        CHEAP_FORECAST_ENTITY: "5",
        CHEAP_PRICE_ENTITY: CHEAP_PRICE_EXPENSIVE,
    }
    for entity_id, value in {**defaults, **states}.items():
        hass.states.async_set(entity_id, value)
    entry = await _make_entry(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def _set(hass, entity_id, value):
    hass.states.async_set(entity_id, value)
    await hass.async_block_till_done()


async def _tick(hass, seconds=61):
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=seconds))
    await hass.async_block_till_done()


async def _select_mode(hass, option):
    await hass.services.async_call(
        "select",
        "select_option",
        {"entity_id": f"select.{PREFIX}_pv_steuerungsmodus", "option": option},
        blocking=True,
    )
    await hass.async_block_till_done()


DIRECT = "Direkte Steuerung (Ampere/Phase)"
SEND = "Werte senden (go-e entscheidet)"


async def test_cheap_window_respects_reached_limit(hass, goe):
    await _setup(hass, **{ZOE_SOC_ENTITY: "85"})
    assert goe.frc == OFF
    await _set(hass, CHEAP_PRICE_ENTITY, CHEAP_PRICE_CHEAP)
    assert goe.frc == OFF
    assert "force_charging_on" not in goe.log
    await _set(hass, CHEAP_PRICE_ENTITY, CHEAP_PRICE_EXPENSIVE)
    assert goe.frc == OFF


async def test_limit_raised_or_reached_during_cheap_window(hass, goe):
    await _setup(hass)
    await _set(hass, CHEAP_PRICE_ENTITY, CHEAP_PRICE_CHEAP)
    assert goe.frc == ON
    await _set(hass, ZOE_SOC_ENTITY, "80")
    assert goe.frc == OFF
    await _tick(hass)
    assert goe.frc == OFF
    # Headroom again: the forced charge resumes, not just "neutral".
    await _set(hass, ZOE_SOC_ENTITY, "79")
    assert goe.frc == ON


async def test_failed_limit_stop_is_retried_without_sensor_change(hass, goe):
    await _setup(hass, **{ZOE_CHARGING_ENTITY: "on"})
    goe.offline = True
    await _set(hass, ZOE_SOC_ENTITY, "80")
    assert goe.frc == NEUTRAL
    goe.offline = False
    await _tick(hass, 31)
    assert goe.frc == OFF


async def test_connected_sensor_dropout_keeps_limit_stop(hass, goe):
    await _setup(hass, **{ZOE_SOC_ENTITY: "85"})
    await _set(hass, ZOE_CONNECTED_ENTITY, "unavailable")
    assert goe.frc == OFF
    await _set(hass, ZOE_CONNECTED_ENTITY, "off")
    assert goe.frc == NEUTRAL


async def test_failed_cheap_start_and_stop_are_retried(hass, goe):
    await _setup(hass)
    goe.offline = True
    await _set(hass, CHEAP_PRICE_ENTITY, CHEAP_PRICE_CHEAP)
    assert "Befehl fehlgeschlagen" in _state(hass, CHEAP_STATUS)
    goe.offline = False
    await _tick(hass)
    assert goe.frc == ON
    assert "fehlgeschlagen" not in _state(hass, CHEAP_STATUS)
    goe.offline = True
    await _set(hass, CHEAP_PRICE_ENTITY, CHEAP_PRICE_EXPENSIVE)
    goe.offline = False
    await _tick(hass)
    assert goe.frc == NEUTRAL


async def test_car_plugged_in_and_out_during_cheap_window(hass, goe):
    await _setup(hass, **{ZOE_CONNECTED_ENTITY: "off"})
    await _set(hass, CHEAP_PRICE_ENTITY, CHEAP_PRICE_CHEAP)
    assert goe.frc == NEUTRAL
    await _set(hass, ZOE_CONNECTED_ENTITY, "on")
    assert goe.frc == ON
    await _set(hass, ZOE_CONNECTED_ENTITY, "off")
    assert goe.frc == NEUTRAL


async def test_connected_sensor_dropout_in_cheap_window(hass, goe):
    entry = await _setup(hass, **{ZOE_CONNECTED_ENTITY: "unavailable"})
    cheap = hass.data[DOMAIN][entry.entry_id]["cheap"]
    await _set(hass, CHEAP_PRICE_ENTITY, CHEAP_PRICE_CHEAP)
    assert goe.frc == NEUTRAL
    assert cheap._tesla_charging  # not held up by the other car's sensor
    await _set(hass, ZOE_CONNECTED_ENTITY, "on")
    assert goe.frc == ON
    await _set(hass, ZOE_CONNECTED_ENTITY, "unavailable")
    assert goe.frc == ON


async def test_restart_in_cheap_window_keeps_decision_and_ends_charge(hass, goe):
    entry = await _setup(hass)
    await _set(hass, CHEAP_PRICE_ENTITY, CHEAP_PRICE_CHEAP)
    # The forecast sensor already describes the following (sunny) day, and
    # the price sensor is not up yet when we start.
    hass.states.async_set(CHEAP_FORECAST_ENTITY, "60")
    hass.states.async_set(CHEAP_PRICE_ENTITY, "unavailable")
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    await _set(hass, CHEAP_PRICE_ENTITY, CHEAP_PRICE_CHEAP)
    assert goe.frc == ON
    assert "erzwungen" in _state(hass, CHEAP_STATUS)
    await _set(hass, CHEAP_PRICE_ENTITY, CHEAP_PRICE_EXPENSIVE)
    assert goe.frc == NEUTRAL


async def test_window_ends_while_home_assistant_is_down(hass, goe):
    entry = await _setup(hass)
    await _set(hass, CHEAP_PRICE_ENTITY, CHEAP_PRICE_CHEAP)
    assert goe.frc == ON
    assert await hass.config_entries.async_unload(entry.entry_id)
    hass.states.async_set(CHEAP_PRICE_ENTITY, CHEAP_PRICE_EXPENSIVE)
    with patch(
        "custom_components.go_e_solar_charger.tesla_controller."
        "TeslaChargingController._set_tesla_switch",
        new=AsyncMock(return_value=True),
    ) as tesla_switch:
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    assert goe.frc == NEUTRAL
    tesla_switch.assert_awaited_once_with(False)


async def test_restart_across_midnight_uses_evening_decision(hass, goe, freezer):
    tz = dt_util.get_default_time_zone()
    freezer.move_to(datetime(2026, 12, 25, 21, 0, tzinfo=tz))
    entry = await _setup(hass, **{CHEAP_FORECAST_ENTITY: "5"})
    assert await hass.config_entries.async_unload(entry.entry_id)
    freezer.move_to(datetime(2026, 12, 26, 1, 0, tzinfo=tz))
    hass.states.async_set(CHEAP_FORECAST_ENTITY, "60")
    hass.states.async_set(CHEAP_PRICE_ENTITY, CHEAP_PRICE_CHEAP)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert goe.frc == ON


async def test_forecast_becoming_available_after_start(hass, goe):
    await _setup(hass, **{CHEAP_FORECAST_ENTITY: "unavailable"})
    await _set(hass, CHEAP_FORECAST_ENTITY, "5")
    await _set(hass, CHEAP_PRICE_ENTITY, CHEAP_PRICE_CHEAP)
    assert goe.frc == ON


async def test_removing_the_entry_deletes_stored_state(hass, goe, hass_storage):
    entry = await _setup(hass)
    key = f"{DOMAIN}.{entry.entry_id}.cheap"
    assert key in hass_storage
    await hass.config_entries.async_remove(entry.entry_id)
    assert key not in hass_storage


async def test_send_values_keeps_going_while_car_uses_the_surplus(hass, goe):
    await _setup(
        hass, **{CHEAP_FORECAST_ENTITY: "60", PV_SOC_ENTITY: "90", PV_SOLAR_ENTITY: "4500"}
    )

    async def pushed(grid, battery, car_w):
        hass.states.async_set(PV_BATTERY_ENTITY, battery)
        goe.power_w = car_w
        await _set(hass, PV_GRID_ENTITY, grid)
        goe.log.clear()
        await _tick(hass, 5)
        return "push_pv_values" in goe.log

    assert await pushed("-4000", "0", 0.0)
    assert await pushed("-100", "1", 3900.0)
    # Same grid reading, but now the Powerwall is feeding the car.
    assert not await pushed("-101", "3900", 3900.0)
    # Drawing from the grid without any surplus.
    assert not await pushed("1400", "0", 1400.0)


async def test_simultaneous_sensor_updates_start_only_once(hass, goe):
    await _setup(hass, **{CHEAP_FORECAST_ENTITY: "60", PV_SOC_ENTITY: "80"})
    await _select_mode(hass, DIRECT)
    goe.log.clear()
    goe.car = 2
    for entity_id, value in (
        (PV_GRID_ENTITY, "-6000"),
        (PV_SOLAR_ENTITY, "9000"),
        (PV_BATTERY_ENTITY, "-10"),
        (PV_SOC_ENTITY, "81"),
    ):
        hass.states.async_set(entity_id, value)
    await hass.async_block_till_done()
    assert goe.log.count("set_phase_mode") == 1
    assert goe.log.count("force_charging_on") == 1


async def test_leaving_direct_mode_after_a_stop_releases_the_charger(hass, goe):
    await _setup(
        hass, **{CHEAP_FORECAST_ENTITY: "60", PV_SOC_ENTITY: "80", PV_GRID_ENTITY: "-3000"}
    )
    await _select_mode(hass, DIRECT)
    assert goe.frc == ON
    await _set(hass, PV_GRID_ENTITY, "500")
    assert goe.frc == OFF
    await _select_mode(hass, SEND)
    assert goe.frc == NEUTRAL


def test_direct_control_does_not_drain_the_powerwall():
    charging = dict(
        charging_active=True, active_amp=10, active_phase=3, actual_car_draw_w=6900.0, grid_w=0.0
    )
    # No sun at all: house + car come from the battery -> stop.
    assert direct_evaluate(_base(**charging, solar_w=0.0, battery_w=7400.0)).action == "stop"
    # 5000 W sun, 500 W house -> only the remaining 4500 W may go to the car.
    result = direct_evaluate(_base(**charging, solar_w=5000.0, battery_w=2400.0))
    assert (result.available_power_w, result.target_amp) == (4500.0, 6)
    # A *charging* battery is not subtracted.
    result = direct_evaluate(_base(**charging, solar_w=9000.0, battery_w=-1000.0))
    assert result.available_power_w == 6900.0


async def test_optional_steps_can_be_left_empty_and_cleared(hass, goe):
    flow = hass.config_entries.flow
    zoe = {"zoe_soc_entity_id": ZOE_SOC_ENTITY, "zoe_charging_entity_id": ZOE_CHARGING_ENTITY}
    pv = {
        "pv_solar_entity_id": PV_SOLAR_ENTITY,
        "pv_grid_entity_id": PV_GRID_ENTITY,
        "pv_battery_entity_id": PV_BATTERY_ENTITY,
        "pv_soc_entity_id": PV_SOC_ENTITY,
    }
    result = await flow.async_init(DOMAIN, context={"source": "user"})
    for step in ({"goe_host": "1.2.3.4"}, zoe, pv, {}, {}):
        result = await flow.async_configure(result["flow_id"], step)
    assert result["type"] == "create_entry"
    await hass.async_block_till_done()
    assert "Nicht konfiguriert" in _state(hass, CHEAP_STATUS)

    entry = await _make_entry(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    options = hass.config_entries.options
    result = await options.async_init(entry.entry_id)
    for step in ({"goe_host": "1.2.3.4"}, zoe, pv, {}, {}):
        result = await options.async_configure(result["flow_id"], step)
    assert result["type"] == "create_entry"
    await hass.async_block_till_done()
    assert entry.options["tesla_switch_entity_id"] is None
    assert entry.options["cheap_price_entity_id"] is None
