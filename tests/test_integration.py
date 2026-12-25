"""End-to-end test of the integration against a real (test-mode) Home
Assistant core: sets up the config entry, lets all entities register, then
drives the source sensors and checks both features call a mocked go-e
correctly and update their status sensors.

Not part of the shipped custom_component - a development-time check.
"""
from datetime import timedelta
from unittest.mock import AsyncMock, patch

import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

from homeassistant.util import dt as dt_util

from custom_components.go_e_solar_charger.const import (
    CAR_STATE_COMPLETE,
    CHEAP_FORECAST_EVAL_HOUR,
    CHEAP_FORECAST_EVAL_MINUTE,
    CHEAP_PRIORITY_AUTO_FIRST,
    CHEAP_PRIORITY_TESLA_FIRST,
    DOMAIN,
    PSM_AUTO,
    PSM_FORCE_1_PHASE,
    PSM_FORCE_3_PHASE,
    PV_PUSH_KEEPALIVE_INTERVAL_SECONDS,
)

ZOE_SOC_ENTITY = "sensor.zoe_batterie_soc"
ZOE_CHARGING_ENTITY = "binary_sensor.goe_charging"
ZOE_CONNECTED_ENTITY = "binary_sensor.goe_car_connected"

PV_SOLAR_ENTITY = "sensor.powerwall_solar_power"
PV_GRID_ENTITY = "sensor.powerwall_grid_power"
PV_BATTERY_ENTITY = "sensor.powerwall_battery_power"
PV_SOC_ENTITY = "sensor.powerwall_soc"

CHEAP_FORECAST_ENTITY = "sensor.solar_forecast_tomorrow"
CHEAP_PRICE_ENTITY = "sensor.octopus_a_eff1657d_electricity_price"
CHEAP_GOE_PV_SWITCH_ENTITY = "switch.goe_wan_213832_fup"
CHEAP_PRICE_EXPENSIVE = "26.667"
CHEAP_PRICE_CHEAP = "16.667"

TESLA_SWITCH_ENTITY = "switch.tesla_aufladung"

DEVICE_SLUG = "go_e_solar_charger"


async def _make_entry(hass, **overrides):
    data = {
        "goe_host": "127.0.0.1:1",  # unused when go-e calls are mocked
        "goe_api_key": "",
        "zoe_soc_entity_id": ZOE_SOC_ENTITY,
        "zoe_charging_entity_id": ZOE_CHARGING_ENTITY,
        "zoe_charging_on_state": "on",
        "zoe_car_connected_entity_id": ZOE_CONNECTED_ENTITY,
        "zoe_car_connected_on_state": "on",
        "zoe_default_limit": 80,
        "pv_solar_entity_id": PV_SOLAR_ENTITY,
        "pv_grid_entity_id": PV_GRID_ENTITY,
        "pv_battery_entity_id": PV_BATTERY_ENTITY,
        "pv_soc_entity_id": PV_SOC_ENTITY,
        "pv_default_threshold": 50,
        "pv_export_override_threshold_w": 3100,
        "cheap_forecast_entity_id": CHEAP_FORECAST_ENTITY,
        "cheap_price_entity_id": CHEAP_PRICE_ENTITY,
        "cheap_goe_pv_switch_entity_id": CHEAP_GOE_PV_SWITCH_ENTITY,
        "cheap_forecast_threshold_kwh": 30,
        "cheap_price_threshold_ct": 20,
        "tesla_switch_entity_id": TESLA_SWITCH_ENTITY,
        "tesla_grid_release_threshold_w": 1400,
    }
    data.update(overrides)
    entry = MockConfigEntry(domain=DOMAIN, data=data, title="go-e Solar Charger")
    entry.add_to_hass(hass)
    return entry


def _state(hass, entity_id):
    s = hass.states.get(entity_id)
    return s.state if s else None


def _fire_evening_eval(hass, day_offset=0):
    """`async_track_time_change` schedules its *next* occurrence relative to
    real wall-clock time at registration - today's eval time if that's
    still ahead of now, otherwise tomorrow's. Compute the same way here
    (instead of always assuming "today"), or this flakes depending on what
    time of day the test happens to run. `async_track_time_change` then
    schedules its following occurrence 24h after whatever actually fired,
    so each subsequent call in a test needs its own day_offset to land on
    the occurrence the tracker is now waiting for."""
    now = dt_util.now()
    target = now.replace(
        hour=CHEAP_FORECAST_EVAL_HOUR, minute=CHEAP_FORECAST_EVAL_MINUTE, second=0, microsecond=0
    )
    if target <= now:
        target += timedelta(days=1)
    target += timedelta(days=day_offset)
    async_fire_time_changed(hass, target)


@pytest.mark.asyncio
async def test_zoe_charge_limit_flow(hass, enable_custom_integrations):
    hass.states.async_set(ZOE_SOC_ENTITY, "50")
    hass.states.async_set(ZOE_CHARGING_ENTITY, "on")
    hass.states.async_set(ZOE_CONNECTED_ENTITY, "on")
    hass.states.async_set(PV_SOC_ENTITY, "10")  # keep PV feature quiet (zeros) for this test
    hass.states.async_set(PV_SOLAR_ENTITY, "0")
    hass.states.async_set(PV_GRID_ENTITY, "0")
    hass.states.async_set(PV_BATTERY_ENTITY, "0")

    with patch(
        "custom_components.go_e_solar_charger.goe_client.GoEClient.stop_charging",
        new=AsyncMock(),
    ) as mock_stop, patch(
        "custom_components.go_e_solar_charger.goe_client.GoEClient.release",
        new=AsyncMock(),
    ) as mock_release, patch(
        "custom_components.go_e_solar_charger.goe_client.GoEClient.push_pv_values",
        new=AsyncMock(),
    ):
        entry = await _make_entry(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

        assert hass.states.get(f"number.{DEVICE_SLUG}_auto_ladelimit") is not None
        assert hass.states.get(f"switch.{DEVICE_SLUG}_auto_ladelimit_aktiviert") is not None
        assert hass.states.get(f"sensor.{DEVICE_SLUG}_auto_ladelimit_status") is not None
        assert hass.states.get(f"button.{DEVICE_SLUG}_laden_jetzt_stoppen") is not None

        assert "Laedt" in _state(hass, f"sensor.{DEVICE_SLUG}_auto_ladelimit_status")
        assert mock_stop.call_count == 0

        hass.states.async_set(ZOE_SOC_ENTITY, "80")
        await hass.async_block_till_done()
        assert mock_stop.call_count == 1
        assert "gestoppt" in _state(hass, f"sensor.{DEVICE_SLUG}_auto_ladelimit_status")

        hass.states.async_set(ZOE_SOC_ENTITY, "81")
        await hass.async_block_till_done()
        assert mock_stop.call_count == 1  # no repeat while still above limit

        await hass.services.async_call(
            "number",
            "set_value",
            {"entity_id": f"number.{DEVICE_SLUG}_auto_ladelimit", "value": 90},
            blocking=True,
        )
        await hass.async_block_till_done()
        assert mock_release.call_count == 1

        await hass.services.async_call(
            "button",
            "press",
            {"entity_id": f"button.{DEVICE_SLUG}_laden_jetzt_stoppen"},
            blocking=True,
        )
        await hass.async_block_till_done()
        assert mock_stop.call_count == 2
        assert _state(hass, f"sensor.{DEVICE_SLUG}_auto_ladelimit_status") == "Manuell gestoppt"


@pytest.mark.asyncio
async def test_pv_surplus_push_flow(hass, enable_custom_integrations):
    hass.states.async_set(ZOE_SOC_ENTITY, "50")
    hass.states.async_set(ZOE_CHARGING_ENTITY, "off")
    hass.states.async_set(ZOE_CONNECTED_ENTITY, "off")

    hass.states.async_set(PV_SOC_ENTITY, "30")  # below the 50% threshold
    hass.states.async_set(PV_SOLAR_ENTITY, "3000")
    hass.states.async_set(PV_GRID_ENTITY, "-200")
    hass.states.async_set(PV_BATTERY_ENTITY, "-500")

    with patch(
        "custom_components.go_e_solar_charger.goe_client.GoEClient.stop_charging",
        new=AsyncMock(),
    ), patch(
        "custom_components.go_e_solar_charger.goe_client.GoEClient.release",
        new=AsyncMock(),
    ), patch(
        "custom_components.go_e_solar_charger.goe_client.GoEClient.push_pv_values",
        new=AsyncMock(),
    ) as mock_push:
        entry = await _make_entry(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

        assert hass.states.get(f"number.{DEVICE_SLUG}_pv_freigabe_ab_akkustand") is not None
        assert hass.states.get(f"switch.{DEVICE_SLUG}_pv_freigabe_aktiviert") is not None
        assert hass.states.get(f"sensor.{DEVICE_SLUG}_pv_freigabe_status") is not None
        assert hass.states.get(f"button.{DEVICE_SLUG}_pv_jetzt_senden") is not None

        # below threshold -> nothing pushed at all, not the real
        # 3000/-200/-500 and not an explicit zeroed push either (see
        # pv_logic.py's module docstring - go-e's own ids-staleness safety
        # pause is what's relied on to actually stop a charge here).
        assert mock_push.call_count == 0
        assert "keine PV-Freigabe" in _state(hass, f"sensor.{DEVICE_SLUG}_pv_freigabe_status")

        # the sensor's attributes must show both what was actually read
        # from the source sensors (the real 3000/-200/-500/30) and that
        # nothing was actually sent - so a mismatch between "what go-e
        # should be getting" and "what it's really getting" can be checked
        # directly in the UI instead of just trusting the status text.
        attrs = hass.states.get(f"sensor.{DEVICE_SLUG}_pv_freigabe_status").attributes
        assert attrs["gelesen_solar_w"] == 3000.0
        assert attrs["gelesen_netz_w"] == -200.0
        assert attrs["gelesen_akku_w"] == -500.0
        assert attrs["gelesen_powerwall_soc"] == 30.0
        assert attrs["gesendet_pPv"] is None
        assert attrs["gesendet_pGrid"] is None
        assert attrs["gesendet_pAkku"] is None

        # cross the threshold, but export is still only 200 W - far below
        # the 1380 W (6 A / 230 V) minimum go-e can do anything useful
        # with. Reported in practice: this used to forward the real (tiny)
        # values regardless, and go-e started charging on essentially no
        # surplus at all - nothing must still be sent here, just like below
        # the SoC threshold.
        hass.states.async_set(PV_SOC_ENTITY, "70")
        await hass.async_block_till_done()
        await hass.services.async_call(
            "button",
            "press",
            {"entity_id": f"button.{DEVICE_SLUG}_pv_jetzt_senden"},
            blocking=True,
        )
        await hass.async_block_till_done()
        assert mock_push.call_count == 0
        assert "keine PV-Freigabe" in _state(hass, f"sensor.{DEVICE_SLUG}_pv_freigabe_status")

        # export rises well above the minimum -> real values now pushed,
        # for the first time in this test (both the sensor-change event and
        # the button press below each trigger their own evaluation, so two
        # calls are expected here, not one).
        hass.states.async_set(PV_GRID_ENTITY, "-2000")
        await hass.async_block_till_done()
        await hass.services.async_call(
            "button",
            "press",
            {"entity_id": f"button.{DEVICE_SLUG}_pv_jetzt_senden"},
            blocking=True,
        )
        await hass.async_block_till_done()
        assert mock_push.call_count > 0
        assert mock_push.call_args.args[0] == {"pPv": 3000.0, "pGrid": -2000.0, "pAkku": -500.0}
        assert "PV-Werte gesendet" in _state(hass, f"sensor.{DEVICE_SLUG}_pv_freigabe_status")

        attrs = hass.states.get(f"sensor.{DEVICE_SLUG}_pv_freigabe_status").attributes
        assert attrs["gesendet_pPv"] == 3000.0
        assert attrs["gesendet_pGrid"] == -2000.0
        assert attrs["gesendet_pAkku"] == -500.0
        assert attrs["letzte_uebertragung"] is not None

        # lower the threshold above the current SoC again via the number
        # entity -> back to sending nothing (not a fresh call at all - the
        # stale call_args above is still from the last real push).
        calls_before = mock_push.call_count
        await hass.services.async_call(
            "number",
            "set_value",
            {"entity_id": f"number.{DEVICE_SLUG}_pv_freigabe_ab_akkustand", "value": 90},
            blocking=True,
        )
        await hass.async_block_till_done()
        assert mock_push.call_count == calls_before
        attrs = hass.states.get(f"sensor.{DEVICE_SLUG}_pv_freigabe_status").attributes
        assert attrs["gesendet_pPv"] is None

        # disabling the switch stops pushing anything at all
        await hass.services.async_call(
            "switch",
            "turn_off",
            {"entity_id": f"switch.{DEVICE_SLUG}_pv_freigabe_aktiviert"},
            blocking=True,
        )
        await hass.async_block_till_done()
        assert _state(hass, f"sensor.{DEVICE_SLUG}_pv_freigabe_status") == "Deaktiviert"
        calls_before = mock_push.call_count
        hass.states.async_set(PV_SOLAR_ENTITY, "5000")
        await hass.async_block_till_done()
        assert mock_push.call_count == calls_before


@pytest.mark.asyncio
async def test_restores_state_after_reload(hass, enable_custom_integrations):
    hass.states.async_set(ZOE_SOC_ENTITY, "50")
    hass.states.async_set(ZOE_CHARGING_ENTITY, "on")
    hass.states.async_set(ZOE_CONNECTED_ENTITY, "on")
    hass.states.async_set(PV_SOC_ENTITY, "10")
    hass.states.async_set(PV_SOLAR_ENTITY, "0")
    hass.states.async_set(PV_GRID_ENTITY, "0")
    hass.states.async_set(PV_BATTERY_ENTITY, "0")

    with patch(
        "custom_components.go_e_solar_charger.goe_client.GoEClient.stop_charging",
        new=AsyncMock(),
    ), patch(
        "custom_components.go_e_solar_charger.goe_client.GoEClient.release",
        new=AsyncMock(),
    ), patch(
        "custom_components.go_e_solar_charger.goe_client.GoEClient.push_pv_values",
        new=AsyncMock(),
    ):
        entry = await _make_entry(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

        await hass.services.async_call(
            "number",
            "set_value",
            {"entity_id": f"number.{DEVICE_SLUG}_auto_ladelimit", "value": 65},
            blocking=True,
        )
        await hass.services.async_call(
            "number",
            "set_value",
            {"entity_id": f"number.{DEVICE_SLUG}_pv_freigabe_ab_akkustand", "value": 40},
            blocking=True,
        )
        await hass.services.async_call(
            "switch",
            "turn_off",
            {"entity_id": f"switch.{DEVICE_SLUG}_auto_ladelimit_aktiviert"},
            blocking=True,
        )
        await hass.async_block_till_done()

        assert await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

        assert float(_state(hass, f"number.{DEVICE_SLUG}_auto_ladelimit")) == 65
        assert float(_state(hass, f"number.{DEVICE_SLUG}_pv_freigabe_ab_akkustand")) == 40
        assert _state(hass, f"switch.{DEVICE_SLUG}_auto_ladelimit_aktiviert") == "off"


@pytest.mark.asyncio
async def test_pv_keepalive_resends_without_sensor_change(hass, enable_custom_integrations):
    """go-e pauses charging if pPv/pGrid/pAkku aren't refreshed for a few
    seconds - so the controller must keep re-sending on a timer even when
    none of the source sensors change at all."""
    hass.states.async_set(ZOE_SOC_ENTITY, "50")
    hass.states.async_set(ZOE_CHARGING_ENTITY, "off")
    hass.states.async_set(ZOE_CONNECTED_ENTITY, "off")

    hass.states.async_set(PV_SOC_ENTITY, "70")  # above the 50 % threshold
    hass.states.async_set(PV_SOLAR_ENTITY, "3000")
    hass.states.async_set(PV_GRID_ENTITY, "-2000")  # comfortably above the 1380 W minimum
    hass.states.async_set(PV_BATTERY_ENTITY, "-500")

    with patch(
        "custom_components.go_e_solar_charger.goe_client.GoEClient.stop_charging",
        new=AsyncMock(),
    ), patch(
        "custom_components.go_e_solar_charger.goe_client.GoEClient.release",
        new=AsyncMock(),
    ), patch(
        "custom_components.go_e_solar_charger.goe_client.GoEClient.push_pv_values",
        new=AsyncMock(),
    ) as mock_push:
        entry = await _make_entry(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

        calls_after_setup = mock_push.call_count
        assert calls_after_setup >= 1
        assert mock_push.call_args.args[0] == {"pPv": 3000.0, "pGrid": -2000.0, "pAkku": -500.0}

        # No sensor changes at all - just let the keep-alive timer fire.
        async_fire_time_changed(
            hass, dt_util.utcnow() + timedelta(seconds=PV_PUSH_KEEPALIVE_INTERVAL_SECONDS + 1)
        )
        await hass.async_block_till_done()

        assert mock_push.call_count > calls_after_setup
        assert mock_push.call_args.args[0] == {"pPv": 3000.0, "pGrid": -2000.0, "pAkku": -500.0}


@pytest.mark.asyncio
async def test_cheap_daily_cycle_and_pv_suppression(hass, enable_custom_integrations):
    """Full day-ahead cycle: a poor forecast for "tomorrow" gets latched in
    the evening, rolls over into "today" right as the price window opens at
    midnight (switch off, PV push suppressed, charge forced on while a car
    is connected), forced charging stops again when the window closes but
    the switch/suppression stay off for the rest of that day, and finally
    lift again at the *next* midnight once a fresh (good) forecast rolls
    over."""
    hass.states.async_set(ZOE_SOC_ENTITY, "50")
    hass.states.async_set(ZOE_CHARGING_ENTITY, "off")
    hass.states.async_set(ZOE_CONNECTED_ENTITY, "on")
    hass.states.async_set(PV_SOC_ENTITY, "70")  # would normally be actively pushing
    hass.states.async_set(PV_SOLAR_ENTITY, "3000")
    hass.states.async_set(PV_GRID_ENTITY, "-200")
    hass.states.async_set(PV_BATTERY_ENTITY, "-500")

    hass.states.async_set(CHEAP_FORECAST_ENTITY, "18")  # below the 30 kWh threshold
    hass.states.async_set(CHEAP_PRICE_ENTITY, CHEAP_PRICE_EXPENSIVE)
    hass.states.async_set(CHEAP_GOE_PV_SWITCH_ENTITY, "on")

    with patch(
        "custom_components.go_e_solar_charger.goe_client.GoEClient.stop_charging",
        new=AsyncMock(),
    ), patch(
        "custom_components.go_e_solar_charger.goe_client.GoEClient.release",
        new=AsyncMock(),
    ) as mock_release, patch(
        "custom_components.go_e_solar_charger.goe_client.GoEClient.force_charging_on",
        new=AsyncMock(),
    ) as mock_force_on, patch(
        "custom_components.go_e_solar_charger.goe_client.GoEClient.push_pv_values",
        new=AsyncMock(),
    ) as mock_push, patch(
        "custom_components.go_e_solar_charger.cheap_controller.CheapGridChargingController._set_goe_pv_switch",
        new=AsyncMock(),
    ) as mock_set_switch:
        entry = await _make_entry(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

        controllers = hass.data[DOMAIN][entry.entry_id]
        pv_controller = controllers["pv"]

        assert hass.states.get(f"number.{DEVICE_SLUG}_guenstigstrom_solar_schwelle") is not None
        assert hass.states.get(f"number.{DEVICE_SLUG}_guenstigstrom_preis_schwelle") is not None
        assert hass.states.get(f"switch.{DEVICE_SLUG}_guenstigstrom_aktiviert") is not None
        assert hass.states.get(f"sensor.{DEVICE_SLUG}_guenstigstrom_status") is not None
        assert hass.states.get(f"button.{DEVICE_SLUG}_guenstigstrom_jetzt_testen") is not None

        # A forecast for "tomorrow" was already available before setup even
        # ran (the normal case after a restart/reload, or simply because
        # the forecast sensor already had data at install time) - today's
        # low-solar decision, and the suppression that goes with it, must
        # already be in effect right away rather than waiting for the
        # scheduled evening evaluation.
        assert mock_set_switch.call_args.args == (False,)
        assert "wartet auf Guenstigfenster" in _state(
            hass, f"sensor.{DEVICE_SLUG}_guenstigstrom_status"
        )

        # Evening: re-latches tomorrow's decision from the (unchanged)
        # forecast - today's was already latched at setup, so nothing
        # changes yet.
        _fire_evening_eval(hass)
        await hass.async_block_till_done()
        assert "wartet auf Guenstigfenster" in _state(
            hass, f"sensor.{DEVICE_SLUG}_guenstigstrom_status"
        )

        # Midnight: price drops -> forced charge starts (the switch/
        # suppression were already applied at setup, so no new switch call
        # happens here, only the forced charge).
        hass.states.async_set(CHEAP_PRICE_ENTITY, CHEAP_PRICE_CHEAP)
        await hass.async_block_till_done()

        assert mock_set_switch.call_args.args == (False,)
        assert mock_force_on.call_count == 1
        assert "erzwungen" in _state(hass, f"sensor.{DEVICE_SLUG}_guenstigstrom_status")

        # PV-surplus push must be fully suppressed now, even though its own
        # sensors would normally have it actively pushing real values -
        # calls before this point (from setup, with PV_SOC already above
        # its own threshold) don't count, only that no *new* ones happen.
        pushes_before_suppression = mock_push.call_count
        await pv_controller.async_evaluate()
        assert mock_push.call_count == pushes_before_suppression
        assert "Pausiert" in pv_controller.status_text

        # 05:00: price rises again -> forced charge stops, but the switch
        # and PV suppression stay off for the rest of this (low-solar) day.
        hass.states.async_set(CHEAP_PRICE_ENTITY, CHEAP_PRICE_EXPENSIVE)
        await hass.async_block_till_done()
        assert mock_release.call_count >= 1
        assert mock_set_switch.call_args.args == (False,)

        await pv_controller.async_evaluate()
        assert mock_push.call_count == pushes_before_suppression

        # Next evening: a good forecast for the day after.
        hass.states.async_set(CHEAP_FORECAST_ENTITY, "45")
        _fire_evening_eval(hass, day_offset=1)
        await hass.async_block_till_done()

        # Next midnight: rollover the other way -> switch back on, PV
        # suppression lifts, and charging is not forced (no low-solar day).
        hass.states.async_set(CHEAP_PRICE_ENTITY, CHEAP_PRICE_CHEAP)
        await hass.async_block_till_done()

        assert mock_set_switch.call_args.args == (True,)
        assert mock_force_on.call_count == 1  # unchanged - not forced again

        # No longer suppressed - back to its own normal gating (still
        # nothing actually pushed here, since this test's PV_GRID_ENTITY
        # stays at only -200 W throughout, well below the 1380 W minimum -
        # the point is just that it's evaluating its own decision again
        # rather than being force-paused by cheap-grid-charging).
        await pv_controller.async_evaluate()
        assert "Pausiert" not in pv_controller.status_text
        assert mock_push.call_count == pushes_before_suppression

        # Raising the export comfortably above the minimum confirms PV
        # pushing has genuinely resumed, not just that the status text
        # changed wording.
        hass.states.async_set(PV_GRID_ENTITY, "-2000")
        await hass.async_block_till_done()
        assert mock_push.call_count > pushes_before_suppression


@pytest.mark.asyncio
async def test_cheap_disable_restores_immediately(hass, enable_custom_integrations):
    """Turning the feature off mid-window must hand control back right
    away, not leave the go-e stuck force-charging or the switch off with
    nothing left to ever turn it back on."""
    hass.states.async_set(ZOE_SOC_ENTITY, "50")
    hass.states.async_set(ZOE_CHARGING_ENTITY, "off")
    hass.states.async_set(ZOE_CONNECTED_ENTITY, "on")
    hass.states.async_set(PV_SOC_ENTITY, "10")
    hass.states.async_set(PV_SOLAR_ENTITY, "0")
    hass.states.async_set(PV_GRID_ENTITY, "0")
    hass.states.async_set(PV_BATTERY_ENTITY, "0")

    hass.states.async_set(CHEAP_FORECAST_ENTITY, "18")
    hass.states.async_set(CHEAP_PRICE_ENTITY, CHEAP_PRICE_EXPENSIVE)
    hass.states.async_set(CHEAP_GOE_PV_SWITCH_ENTITY, "on")

    with patch(
        "custom_components.go_e_solar_charger.goe_client.GoEClient.stop_charging",
        new=AsyncMock(),
    ), patch(
        "custom_components.go_e_solar_charger.goe_client.GoEClient.release",
        new=AsyncMock(),
    ) as mock_release, patch(
        "custom_components.go_e_solar_charger.goe_client.GoEClient.force_charging_on",
        new=AsyncMock(),
    ), patch(
        "custom_components.go_e_solar_charger.goe_client.GoEClient.push_pv_values",
        new=AsyncMock(),
    ), patch(
        "custom_components.go_e_solar_charger.cheap_controller.CheapGridChargingController._set_goe_pv_switch",
        new=AsyncMock(),
    ) as mock_set_switch:
        entry = await _make_entry(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

        _fire_evening_eval(hass)
        await hass.async_block_till_done()
        hass.states.async_set(CHEAP_PRICE_ENTITY, CHEAP_PRICE_CHEAP)
        await hass.async_block_till_done()
        assert mock_set_switch.call_args.args == (False,)

        await hass.services.async_call(
            "switch",
            "turn_off",
            {"entity_id": f"switch.{DEVICE_SLUG}_guenstigstrom_aktiviert"},
            blocking=True,
        )
        await hass.async_block_till_done()

        assert mock_release.call_count >= 1
        assert mock_set_switch.call_args.args == (True,)
        assert _state(hass, f"sensor.{DEVICE_SLUG}_guenstigstrom_status") == "Deaktiviert"


@pytest.mark.asyncio
async def test_cheap_not_configured_is_inert(hass, enable_custom_integrations):
    """An entry created before this feature existed won't have the new
    cheap_* keys at all - setup must not crash, the feature just stays
    inert until the user reconfigures it."""
    hass.states.async_set(ZOE_SOC_ENTITY, "50")
    hass.states.async_set(ZOE_CHARGING_ENTITY, "off")
    hass.states.async_set(ZOE_CONNECTED_ENTITY, "off")
    hass.states.async_set(PV_SOC_ENTITY, "10")
    hass.states.async_set(PV_SOLAR_ENTITY, "0")
    hass.states.async_set(PV_GRID_ENTITY, "0")
    hass.states.async_set(PV_BATTERY_ENTITY, "0")

    with patch(
        "custom_components.go_e_solar_charger.goe_client.GoEClient.stop_charging",
        new=AsyncMock(),
    ), patch(
        "custom_components.go_e_solar_charger.goe_client.GoEClient.release",
        new=AsyncMock(),
    ), patch(
        "custom_components.go_e_solar_charger.goe_client.GoEClient.push_pv_values",
        new=AsyncMock(),
    ):
        entry = await _make_entry(
            hass,
            cheap_forecast_entity_id=None,
            cheap_price_entity_id=None,
            cheap_goe_pv_switch_entity_id=None,
        )
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

        assert _state(hass, f"sensor.{DEVICE_SLUG}_guenstigstrom_status") == (
            'Nicht konfiguriert - bitte unter "Konfigurieren" Solar-Vorhersage, '
            "Strompreis und go-e-PV-Schalter angeben."
        )


@pytest.mark.asyncio
async def test_pv_export_override_pushes_despite_low_soc(hass, enable_custom_integrations):
    """The Powerwall itself sometimes exports a lot even while below its
    own SoC threshold (e.g. around midday in summer) - once that export
    crosses the override threshold, real values must go to go-e anyway
    instead of the zeroed safety values."""
    hass.states.async_set(ZOE_SOC_ENTITY, "50")
    hass.states.async_set(ZOE_CHARGING_ENTITY, "off")
    hass.states.async_set(ZOE_CONNECTED_ENTITY, "off")

    hass.states.async_set(PV_SOC_ENTITY, "30")  # below the 50 % threshold
    hass.states.async_set(PV_SOLAR_ENTITY, "3500")
    hass.states.async_set(PV_GRID_ENTITY, "-3500")  # exporting 3500 W > 3100 W override
    hass.states.async_set(PV_BATTERY_ENTITY, "-500")

    with patch(
        "custom_components.go_e_solar_charger.goe_client.GoEClient.stop_charging",
        new=AsyncMock(),
    ), patch(
        "custom_components.go_e_solar_charger.goe_client.GoEClient.release",
        new=AsyncMock(),
    ), patch(
        "custom_components.go_e_solar_charger.goe_client.GoEClient.push_pv_values",
        new=AsyncMock(),
    ) as mock_push, patch(
        "custom_components.go_e_solar_charger.tesla_controller.TeslaChargingController._set_tesla_switch",
        new=AsyncMock(),
    ):
        entry = await _make_entry(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

        assert (
            hass.states.get(f"number.{DEVICE_SLUG}_pv_sofort_freigabe_ab_einspeisung")
            is not None
        )

        # below threshold, but exporting well above the override -> real
        # values sent anyway.
        assert mock_push.call_count == 1
        assert mock_push.call_args.args[0] == {"pPv": 3500.0, "pGrid": -3500.0, "pAkku": -500.0}
        assert "trotzdem gesendet" in _state(hass, f"sensor.{DEVICE_SLUG}_pv_freigabe_status")

        # export drops back below the override, still below SoC threshold
        # -> back to sending nothing at all (see pv_logic.py's module
        # docstring for why this is no longer an explicit zeroed push) -
        # call_count must not move, and the sensor attribute must now read
        # None rather than the stale real values still sitting in
        # call_args from the call above.
        calls_before = mock_push.call_count
        hass.states.async_set(PV_GRID_ENTITY, "-1000")
        await hass.async_block_till_done()
        assert mock_push.call_count == calls_before
        attrs = hass.states.get(f"sensor.{DEVICE_SLUG}_pv_freigabe_status").attributes
        assert attrs["gesendet_pPv"] is None

        # raising the override threshold itself also takes effect
        # immediately, same as the other number entities.
        hass.states.async_set(PV_GRID_ENTITY, "-3500")
        await hass.async_block_till_done()
        assert mock_push.call_args.args[0] == {"pPv": 3500.0, "pGrid": -3500.0, "pAkku": -500.0}

        calls_before = mock_push.call_count
        await hass.services.async_call(
            "number",
            "set_value",
            {
                "entity_id": f"number.{DEVICE_SLUG}_pv_sofort_freigabe_ab_einspeisung",
                "value": 4000,
            },
            blocking=True,
        )
        await hass.async_block_till_done()
        assert mock_push.call_count == calls_before
        attrs = hass.states.get(f"sensor.{DEVICE_SLUG}_pv_freigabe_status").attributes
        assert attrs["gesendet_pPv"] is None


@pytest.mark.asyncio
async def test_tesla_charging_follows_powerwall_soc_and_grid_export(
    hass, enable_custom_integrations
):
    """The Tesla's own charging switch should stay off while the Powerwall
    is below its (shared, live) SoC threshold, unless enough power is
    already going into the grid to be worth using regardless - and come
    back on once the Powerwall itself reaches that threshold.

    This whole daytime PV/SoC-based gating is disabled by default for now
    (see tesla_controller.DAYTIME_GATING_ENABLED - it caused real
    start/stop cycling of the Tesla's actual charging, not just a status
    text flicker) - this test patches the flag back on to keep the
    underlying mechanism verified for whenever it's re-enabled."""
    hass.states.async_set(ZOE_SOC_ENTITY, "50")
    hass.states.async_set(ZOE_CHARGING_ENTITY, "off")
    hass.states.async_set(ZOE_CONNECTED_ENTITY, "off")

    hass.states.async_set(PV_SOC_ENTITY, "30")  # below the 50 % threshold
    hass.states.async_set(PV_SOLAR_ENTITY, "0")
    hass.states.async_set(PV_GRID_ENTITY, "-200")  # exporting, but below the 1400 W release
    hass.states.async_set(PV_BATTERY_ENTITY, "0")

    with patch(
        "custom_components.go_e_solar_charger.goe_client.GoEClient.stop_charging",
        new=AsyncMock(),
    ), patch(
        "custom_components.go_e_solar_charger.goe_client.GoEClient.release",
        new=AsyncMock(),
    ), patch(
        "custom_components.go_e_solar_charger.goe_client.GoEClient.push_pv_values",
        new=AsyncMock(),
    ), patch(
        "custom_components.go_e_solar_charger.tesla_controller.TeslaChargingController._set_tesla_switch",
        new=AsyncMock(),
    ) as mock_set_tesla, patch(
        "custom_components.go_e_solar_charger.tesla_controller.DAYTIME_GATING_ENABLED", True
    ):
        entry = await _make_entry(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

        assert hass.states.get(f"number.{DEVICE_SLUG}_tesla_netz_freigabe") is not None
        assert (
            hass.states.get(f"switch.{DEVICE_SLUG}_tesla_ladesteuerung_aktiviert") is not None
        )
        assert hass.states.get(f"sensor.{DEVICE_SLUG}_tesla_ladesteuerung_status") is not None
        assert hass.states.get(f"button.{DEVICE_SLUG}_tesla_jetzt_pruefen") is not None

        # below SoC threshold, not enough export -> stopped.
        assert mock_set_tesla.call_args.args == (False,)
        assert "gestoppt" in _state(hass, f"sensor.{DEVICE_SLUG}_tesla_ladesteuerung_status")

        # export rises above the 1400 W release threshold -> released,
        # even though the Powerwall SoC is still below its own threshold.
        hass.states.async_set(PV_GRID_ENTITY, "-1500")
        await hass.async_block_till_done()
        assert mock_set_tesla.call_args.args == (True,)
        assert "freigegeben" in _state(hass, f"sensor.{DEVICE_SLUG}_tesla_ladesteuerung_status")

        # export drops again, but the Powerwall itself now reached the
        # threshold -> stays released via the SoC condition instead.
        calls_before = mock_set_tesla.call_count
        hass.states.async_set(PV_SOC_ENTITY, "60")
        hass.states.async_set(PV_GRID_ENTITY, "-200")
        await hass.async_block_till_done()
        assert mock_set_tesla.call_args.args == (True,)
        assert mock_set_tesla.call_count == calls_before  # no redundant call, already True

        # SoC drops back below threshold with low export -> stopped again.
        hass.states.async_set(PV_SOC_ENTITY, "30")
        await hass.async_block_till_done()
        assert mock_set_tesla.call_args.args == (False,)

        # disabling the feature while it has the Tesla stopped hands
        # control back immediately instead of leaving it stuck off.
        await hass.services.async_call(
            "switch",
            "turn_off",
            {"entity_id": f"switch.{DEVICE_SLUG}_tesla_ladesteuerung_aktiviert"},
            blocking=True,
        )
        await hass.async_block_till_done()
        assert mock_set_tesla.call_args.args == (True,)
        assert _state(hass, f"sensor.{DEVICE_SLUG}_tesla_ladesteuerung_status") == "Deaktiviert"


@pytest.mark.asyncio
async def test_tesla_reasserts_stop_periodically(hass, enable_custom_integrations):
    """The Tesla's own charging logic can decide on its own to resume
    charging while plugged in (observed in practice: it kept restarting
    for hours while the SoC-gate decision stayed "gestoppt" the whole
    time) - so a one-shot switch.turn_off isn't enough. As long as the
    decision hasn't changed, the switch call must still be repeated once
    REASSERT_INTERVAL_SECONDS has passed, but not on every single
    evaluation in between (that would spam the Tesla API).

    This whole daytime gating (reassertion included) is disabled by
    default for now: it turned out to cause real, repeated start/stop
    cycling of the actual charging session, which is worse than the
    original cosmetic-looking symptom. Patches the flag back on to keep
    this mechanism verified for whenever it's revisited."""
    hass.states.async_set(ZOE_SOC_ENTITY, "50")
    hass.states.async_set(ZOE_CHARGING_ENTITY, "off")
    hass.states.async_set(ZOE_CONNECTED_ENTITY, "off")

    hass.states.async_set(PV_SOC_ENTITY, "30")  # below the 50 % threshold
    hass.states.async_set(PV_SOLAR_ENTITY, "0")
    hass.states.async_set(PV_GRID_ENTITY, "-200")  # exporting, but below the 1400 W release
    hass.states.async_set(PV_BATTERY_ENTITY, "0")

    fake_now = [1000.0]

    with patch(
        "custom_components.go_e_solar_charger.goe_client.GoEClient.stop_charging",
        new=AsyncMock(),
    ), patch(
        "custom_components.go_e_solar_charger.goe_client.GoEClient.release",
        new=AsyncMock(),
    ), patch(
        "custom_components.go_e_solar_charger.goe_client.GoEClient.push_pv_values",
        new=AsyncMock(),
    ), patch(
        "custom_components.go_e_solar_charger.tesla_controller.TeslaChargingController._set_tesla_switch",
        new=AsyncMock(),
    ) as mock_set_tesla, patch(
        "custom_components.go_e_solar_charger.tesla_controller.time.monotonic",
        new=lambda: fake_now[0],
    ), patch(
        "custom_components.go_e_solar_charger.tesla_controller.DAYTIME_GATING_ENABLED", True
    ):
        entry = await _make_entry(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

        assert mock_set_tesla.call_args.args == (False,)
        calls_after_setup = mock_set_tesla.call_count

        # A little later, still stopped - the decision hasn't changed and
        # the reassert interval hasn't elapsed yet, so no new call.
        fake_now[0] += 30
        hass.states.async_set(PV_GRID_ENTITY, "-210")
        await hass.async_block_till_done()
        assert mock_set_tesla.call_count == calls_after_setup

        # Past the reassert interval, still stopped - must re-apply "off"
        # again even though nothing about the decision itself changed, to
        # override the Tesla resuming charging on its own.
        fake_now[0] += 300
        hass.states.async_set(PV_GRID_ENTITY, "-220")
        await hass.async_block_till_done()
        assert mock_set_tesla.call_args.args == (False,)
        assert mock_set_tesla.call_count == calls_after_setup + 1


@pytest.mark.asyncio
async def test_tesla_daytime_gating_disabled_by_default(hass, enable_custom_integrations):
    """The daytime PV/SoC-based gating is switched off by default (see
    tesla_controller.DAYTIME_GATING_ENABLED) - the Tesla's own charging
    logic runs unmanaged during the day regardless of how wildly the
    Powerwall SoC/grid sensors swing, and the status sensor says so."""
    hass.states.async_set(ZOE_SOC_ENTITY, "50")
    hass.states.async_set(ZOE_CHARGING_ENTITY, "off")
    hass.states.async_set(ZOE_CONNECTED_ENTITY, "off")

    hass.states.async_set(PV_SOC_ENTITY, "30")  # would be well below the 50 % threshold
    hass.states.async_set(PV_SOLAR_ENTITY, "0")
    hass.states.async_set(PV_GRID_ENTITY, "-200")
    hass.states.async_set(PV_BATTERY_ENTITY, "0")

    with patch(
        "custom_components.go_e_solar_charger.goe_client.GoEClient.stop_charging",
        new=AsyncMock(),
    ), patch(
        "custom_components.go_e_solar_charger.goe_client.GoEClient.release",
        new=AsyncMock(),
    ), patch(
        "custom_components.go_e_solar_charger.goe_client.GoEClient.push_pv_values",
        new=AsyncMock(),
    ), patch(
        "custom_components.go_e_solar_charger.tesla_controller.TeslaChargingController._set_tesla_switch",
        new=AsyncMock(),
    ) as mock_set_tesla:
        entry = await _make_entry(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

        assert mock_set_tesla.call_count == 0
        assert "vorerst deaktiviert" in _state(
            hass, f"sensor.{DEVICE_SLUG}_tesla_ladesteuerung_status"
        )

        # Even a swing that would normally flip the gating decision (SoC
        # above threshold, high export) must not touch the switch at all.
        hass.states.async_set(PV_SOC_ENTITY, "95")
        hass.states.async_set(PV_GRID_ENTITY, "-5000")
        await hass.async_block_till_done()
        assert mock_set_tesla.call_count == 0


@pytest.mark.asyncio
async def test_tesla_not_configured_is_inert(hass, enable_custom_integrations):
    """An entry created before this feature existed (or one where it was
    deliberately left blank) won't have tesla_switch_entity_id - setup
    must not crash, the feature just stays inert."""
    hass.states.async_set(ZOE_SOC_ENTITY, "50")
    hass.states.async_set(ZOE_CHARGING_ENTITY, "off")
    hass.states.async_set(ZOE_CONNECTED_ENTITY, "off")
    hass.states.async_set(PV_SOC_ENTITY, "10")
    hass.states.async_set(PV_SOLAR_ENTITY, "0")
    hass.states.async_set(PV_GRID_ENTITY, "0")
    hass.states.async_set(PV_BATTERY_ENTITY, "0")

    with patch(
        "custom_components.go_e_solar_charger.goe_client.GoEClient.stop_charging",
        new=AsyncMock(),
    ), patch(
        "custom_components.go_e_solar_charger.goe_client.GoEClient.release",
        new=AsyncMock(),
    ), patch(
        "custom_components.go_e_solar_charger.goe_client.GoEClient.push_pv_values",
        new=AsyncMock(),
    ):
        entry = await _make_entry(hass, tesla_switch_entity_id=None)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

        assert _state(hass, f"sensor.{DEVICE_SLUG}_tesla_ladesteuerung_status") == (
            'Nicht konfiguriert - bitte unter "Konfigurieren" den Tesla-Lade-Schalter angeben.'
        )


@pytest.mark.asyncio
async def test_cheap_window_forces_both_cars_and_suppresses_tesla_own_logic(
    hass, enable_custom_integrations
):
    """On a low-solar day, once the cheap window opens, both the go-e car
    and the Tesla must be force-charged (when the Powerwall itself isn't
    charging) - and while that suppression is active, the Tesla's own PV/
    export-based gating must stay completely inert, even if its own
    sensors change in a way that would otherwise flip its decision."""
    hass.states.async_set(ZOE_SOC_ENTITY, "50")
    hass.states.async_set(ZOE_CHARGING_ENTITY, "off")
    hass.states.async_set(ZOE_CONNECTED_ENTITY, "on")
    hass.states.async_set(PV_SOC_ENTITY, "10")  # below Tesla's own threshold
    hass.states.async_set(PV_SOLAR_ENTITY, "0")
    hass.states.async_set(PV_GRID_ENTITY, "0")
    hass.states.async_set(PV_BATTERY_ENTITY, "0")  # Powerwall not charging itself

    hass.states.async_set(CHEAP_FORECAST_ENTITY, "18")  # below the 30 kWh threshold
    hass.states.async_set(CHEAP_PRICE_ENTITY, CHEAP_PRICE_EXPENSIVE)
    hass.states.async_set(CHEAP_GOE_PV_SWITCH_ENTITY, "on")

    with patch(
        "custom_components.go_e_solar_charger.goe_client.GoEClient.stop_charging",
        new=AsyncMock(),
    ), patch(
        "custom_components.go_e_solar_charger.goe_client.GoEClient.release",
        new=AsyncMock(),
    ), patch(
        "custom_components.go_e_solar_charger.goe_client.GoEClient.force_charging_on",
        new=AsyncMock(),
    ) as mock_force_on, patch(
        "custom_components.go_e_solar_charger.goe_client.GoEClient.push_pv_values",
        new=AsyncMock(),
    ), patch(
        "custom_components.go_e_solar_charger.cheap_controller.CheapGridChargingController._set_goe_pv_switch",
        new=AsyncMock(),
    ), patch(
        "custom_components.go_e_solar_charger.tesla_controller.TeslaChargingController._set_tesla_switch",
        new=AsyncMock(),
    ) as mock_set_tesla:
        entry = await _make_entry(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

        # A poor forecast was already available before setup - today's
        # low-solar decision is already latched right away, so Tesla's own
        # PV/export-based gating is suppressed from the start instead of
        # running normally until the price window opens.
        assert mock_set_tesla.call_args is None
        assert "Pausiert" in _state(hass, f"sensor.{DEVICE_SLUG}_tesla_ladesteuerung_status")

        _fire_evening_eval(hass)
        await hass.async_block_till_done()
        hass.states.async_set(CHEAP_PRICE_ENTITY, CHEAP_PRICE_CHEAP)
        await hass.async_block_till_done()

        assert mock_force_on.call_count == 1
        assert mock_set_tesla.call_args.args == (True,)
        assert "Auto Ladelimit" in _state(hass, f"sensor.{DEVICE_SLUG}_guenstigstrom_status")
        assert "Tesla" in _state(hass, f"sensor.{DEVICE_SLUG}_guenstigstrom_status")
        assert "Erzwungen" in _state(hass, f"sensor.{DEVICE_SLUG}_tesla_ladesteuerung_status")

        # Change a sensor that would normally flip the Tesla's own PV/
        # export-based gating (SoC now above its threshold) - while
        # suppressed, this must not touch the Tesla switch at all.
        calls_before = mock_set_tesla.call_count
        hass.states.async_set(PV_SOC_ENTITY, "90")
        await hass.async_block_till_done()
        assert mock_set_tesla.call_count == calls_before


@pytest.mark.asyncio
async def test_cheap_powerwall_arbitration_and_priority_select(hass, enable_custom_integrations):
    """While the Powerwall itself charges from the grid (above the
    configured threshold), only one of the two cars may draw power at a
    time - decided by the live-adjustable priority select entity - and
    both resume once the Powerwall stops charging itself."""
    hass.states.async_set(ZOE_SOC_ENTITY, "50")
    hass.states.async_set(ZOE_CHARGING_ENTITY, "off")
    hass.states.async_set(ZOE_CONNECTED_ENTITY, "on")
    hass.states.async_set(PV_SOC_ENTITY, "10")
    hass.states.async_set(PV_SOLAR_ENTITY, "0")
    hass.states.async_set(PV_GRID_ENTITY, "0")
    hass.states.async_set(PV_BATTERY_ENTITY, "0")  # Powerwall not charging itself yet

    hass.states.async_set(CHEAP_FORECAST_ENTITY, "18")
    hass.states.async_set(CHEAP_PRICE_ENTITY, CHEAP_PRICE_EXPENSIVE)
    hass.states.async_set(CHEAP_GOE_PV_SWITCH_ENTITY, "on")

    with patch(
        "custom_components.go_e_solar_charger.goe_client.GoEClient.stop_charging",
        new=AsyncMock(),
    ) as mock_stop, patch(
        "custom_components.go_e_solar_charger.goe_client.GoEClient.release",
        new=AsyncMock(),
    ), patch(
        "custom_components.go_e_solar_charger.goe_client.GoEClient.force_charging_on",
        new=AsyncMock(),
    ) as mock_force_on, patch(
        "custom_components.go_e_solar_charger.goe_client.GoEClient.push_pv_values",
        new=AsyncMock(),
    ), patch(
        "custom_components.go_e_solar_charger.cheap_controller.CheapGridChargingController._set_goe_pv_switch",
        new=AsyncMock(),
    ), patch(
        "custom_components.go_e_solar_charger.tesla_controller.TeslaChargingController._set_tesla_switch",
        new=AsyncMock(),
    ) as mock_set_tesla:
        entry = await _make_entry(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

        priority_entity = f"select.{DEVICE_SLUG}_guenstigstrom_ladeprioritaet"
        assert hass.states.get(priority_entity) is not None
        assert _state(hass, priority_entity) == CHEAP_PRIORITY_AUTO_FIRST

        _fire_evening_eval(hass)
        await hass.async_block_till_done()
        hass.states.async_set(CHEAP_PRICE_ENTITY, CHEAP_PRICE_CHEAP)
        await hass.async_block_till_done()

        # Both charging, Powerwall not yet charging itself.
        assert mock_force_on.call_count == 1
        assert mock_set_tesla.call_args.args == (True,)

        # Powerwall starts charging itself above the 200 W default
        # threshold -> Auto Ladelimit (default priority) keeps going, the
        # Tesla gets paused.
        hass.states.async_set(PV_BATTERY_ENTITY, "-500")
        await hass.async_block_till_done()
        assert mock_set_tesla.call_args.args == (False,)
        assert mock_stop.call_count == 0  # Zoe never actually stopped
        assert "Tesla pausiert" in _state(hass, f"sensor.{DEVICE_SLUG}_guenstigstrom_status")

        # Powerwall stops charging itself again -> both resume.
        hass.states.async_set(PV_BATTERY_ENTITY, "0")
        await hass.async_block_till_done()
        assert mock_set_tesla.call_args.args == (True,)

        # Switch priority to "Tesla zuerst" live, while the Powerwall is
        # charging itself -> now Auto Ladelimit gets paused instead.
        hass.states.async_set(PV_BATTERY_ENTITY, "-500")
        await hass.async_block_till_done()
        assert mock_set_tesla.call_args.args == (False,)  # still paused (Auto has priority)

        await hass.services.async_call(
            "select",
            "select_option",
            {"entity_id": priority_entity, "option": CHEAP_PRIORITY_TESLA_FIRST},
            blocking=True,
        )
        await hass.async_block_till_done()
        assert _state(hass, priority_entity) == CHEAP_PRIORITY_TESLA_FIRST
        assert mock_set_tesla.call_args.args == (True,)  # Tesla now has priority
        assert mock_stop.call_count == 1  # Auto Ladelimit got paused (force-off, not neutral)


@pytest.mark.asyncio
async def test_cheap_disable_hands_back_both_cars(hass, enable_custom_integrations):
    """Disabling the feature mid-window with both cars forced must hand
    control back to each car's own logic immediately - the go-e via
    release() (neutral), the Tesla via its own controller's evaluate()."""
    hass.states.async_set(ZOE_SOC_ENTITY, "50")
    hass.states.async_set(ZOE_CHARGING_ENTITY, "off")
    hass.states.async_set(ZOE_CONNECTED_ENTITY, "on")
    hass.states.async_set(PV_SOC_ENTITY, "10")
    hass.states.async_set(PV_SOLAR_ENTITY, "0")
    hass.states.async_set(PV_GRID_ENTITY, "0")
    hass.states.async_set(PV_BATTERY_ENTITY, "0")

    hass.states.async_set(CHEAP_FORECAST_ENTITY, "18")
    hass.states.async_set(CHEAP_PRICE_ENTITY, CHEAP_PRICE_EXPENSIVE)
    hass.states.async_set(CHEAP_GOE_PV_SWITCH_ENTITY, "on")

    with patch(
        "custom_components.go_e_solar_charger.goe_client.GoEClient.stop_charging",
        new=AsyncMock(),
    ), patch(
        "custom_components.go_e_solar_charger.goe_client.GoEClient.release",
        new=AsyncMock(),
    ) as mock_release, patch(
        "custom_components.go_e_solar_charger.goe_client.GoEClient.force_charging_on",
        new=AsyncMock(),
    ) as mock_force_on, patch(
        "custom_components.go_e_solar_charger.goe_client.GoEClient.push_pv_values",
        new=AsyncMock(),
    ), patch(
        "custom_components.go_e_solar_charger.cheap_controller.CheapGridChargingController._set_goe_pv_switch",
        new=AsyncMock(),
    ) as mock_set_switch, patch(
        "custom_components.go_e_solar_charger.tesla_controller.TeslaChargingController._set_tesla_switch",
        new=AsyncMock(),
    ) as mock_set_tesla:
        entry = await _make_entry(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

        _fire_evening_eval(hass)
        await hass.async_block_till_done()
        hass.states.async_set(CHEAP_PRICE_ENTITY, CHEAP_PRICE_CHEAP)
        await hass.async_block_till_done()

        assert mock_set_tesla.call_args.args == (True,)

        await hass.services.async_call(
            "switch",
            "turn_off",
            {"entity_id": f"switch.{DEVICE_SLUG}_guenstigstrom_aktiviert"},
            blocking=True,
        )
        await hass.async_block_till_done()

        assert mock_release.call_count >= 1  # go-e handed back (neutral), not force-off
        assert mock_set_switch.call_args.args == (True,)  # go-e's own PV switch back on
        # Tesla's daytime PV/SoC gating is disabled for now (see
        # tesla_controller.DAYTIME_GATING_ENABLED), so re-evaluating it is
        # a no-op - the switch is simply left as the cheap window last
        # forced it (still charging) rather than being taken over again.
        assert mock_set_tesla.call_args.args == (True,)
        assert _state(hass, f"sensor.{DEVICE_SLUG}_guenstigstrom_status") == "Deaktiviert"


@pytest.mark.asyncio
async def test_custom_car_names_appear_everywhere(hass, enable_custom_integrations):
    """Both cars can be freely renamed (zoe_car_name/tesla_car_name) - the
    custom names must show up in their own entities' friendly names, in
    the priority select's options, and in the cheap-grid-charging status
    text, instead of the hardcoded "Auto Ladelimit"/"Tesla" defaults."""
    hass.states.async_set(ZOE_SOC_ENTITY, "50")
    hass.states.async_set(ZOE_CHARGING_ENTITY, "off")
    hass.states.async_set(ZOE_CONNECTED_ENTITY, "on")
    hass.states.async_set(PV_SOC_ENTITY, "10")
    hass.states.async_set(PV_SOLAR_ENTITY, "0")
    hass.states.async_set(PV_GRID_ENTITY, "0")
    hass.states.async_set(PV_BATTERY_ENTITY, "0")  # Powerwall not charging itself

    hass.states.async_set(CHEAP_FORECAST_ENTITY, "18")
    hass.states.async_set(CHEAP_PRICE_ENTITY, CHEAP_PRICE_EXPENSIVE)
    hass.states.async_set(CHEAP_GOE_PV_SWITCH_ENTITY, "on")

    with patch(
        "custom_components.go_e_solar_charger.goe_client.GoEClient.stop_charging",
        new=AsyncMock(),
    ), patch(
        "custom_components.go_e_solar_charger.goe_client.GoEClient.release",
        new=AsyncMock(),
    ), patch(
        "custom_components.go_e_solar_charger.goe_client.GoEClient.force_charging_on",
        new=AsyncMock(),
    ), patch(
        "custom_components.go_e_solar_charger.goe_client.GoEClient.push_pv_values",
        new=AsyncMock(),
    ), patch(
        "custom_components.go_e_solar_charger.cheap_controller.CheapGridChargingController._set_goe_pv_switch",
        new=AsyncMock(),
    ), patch(
        "custom_components.go_e_solar_charger.tesla_controller.TeslaChargingController._set_tesla_switch",
        new=AsyncMock(),
    ):
        entry = await _make_entry(hass, zoe_car_name="Zoe", tesla_car_name="Model 3")
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

        # Zoe's own entities carry the custom name.
        assert hass.states.get(f"number.{DEVICE_SLUG}_zoe_ladelimit") is not None
        assert hass.states.get(f"switch.{DEVICE_SLUG}_zoe_ladelimit_aktiviert") is not None
        assert hass.states.get(f"sensor.{DEVICE_SLUG}_zoe_ladelimit_status") is not None

        # Tesla's (here "Model 3") own entities carry the custom name too.
        assert hass.states.get(f"number.{DEVICE_SLUG}_model_3_netz_freigabe") is not None
        assert (
            hass.states.get(f"switch.{DEVICE_SLUG}_model_3_ladesteuerung_aktiviert") is not None
        )
        assert hass.states.get(f"sensor.{DEVICE_SLUG}_model_3_ladesteuerung_status") is not None
        assert hass.states.get(f"button.{DEVICE_SLUG}_model_3_jetzt_pruefen") is not None

        # The priority select's options/default reflect the custom names.
        priority_entity = f"select.{DEVICE_SLUG}_guenstigstrom_ladeprioritaet"
        priority_state = hass.states.get(priority_entity)
        assert priority_state is not None
        assert priority_state.attributes["options"] == ["Zoe zuerst", "Model 3 zuerst"]
        assert priority_state.state == "Zoe zuerst"

        # The cheap-grid-charging status text uses the custom names too.
        _fire_evening_eval(hass)
        await hass.async_block_till_done()
        hass.states.async_set(CHEAP_PRICE_ENTITY, CHEAP_PRICE_CHEAP)
        await hass.async_block_till_done()

        status = _state(hass, f"sensor.{DEVICE_SLUG}_guenstigstrom_status")
        assert "Zoe Ladelimit" in status
        assert "Model 3" in status


@pytest.mark.asyncio
async def test_pv_direct_control_mode_switch(hass, enable_custom_integrations):
    """The direct-control feature is the switchable alternative to the
    ids-push feature (PvControlModeSelect) - only one of the two may
    actually drive the charger, and switching between them must hand off
    immediately rather than waiting for the next sensor change."""
    hass.states.async_set(ZOE_SOC_ENTITY, "50")
    hass.states.async_set(ZOE_CHARGING_ENTITY, "off")
    hass.states.async_set(ZOE_CONNECTED_ENTITY, "off")

    hass.states.async_set(PV_SOC_ENTITY, "70")  # above the 50 % threshold
    hass.states.async_set(PV_SOLAR_ENTITY, "6000")
    hass.states.async_set(PV_GRID_ENTITY, "-6000")  # exporting 6000 W - plenty for 3 phases
    hass.states.async_set(PV_BATTERY_ENTITY, "0")

    with patch(
        "custom_components.go_e_solar_charger.goe_client.GoEClient.stop_charging",
        new=AsyncMock(),
    ), patch(
        "custom_components.go_e_solar_charger.goe_client.GoEClient.release",
        new=AsyncMock(),
    ) as mock_release, patch(
        "custom_components.go_e_solar_charger.goe_client.GoEClient.push_pv_values",
        new=AsyncMock(),
    ) as mock_push, patch(
        "custom_components.go_e_solar_charger.goe_client.GoEClient.force_charging_on",
        new=AsyncMock(),
    ) as mock_on, patch(
        "custom_components.go_e_solar_charger.goe_client.GoEClient.set_amp",
        new=AsyncMock(),
    ) as mock_amp, patch(
        "custom_components.go_e_solar_charger.goe_client.GoEClient.set_phase_mode",
        new=AsyncMock(),
    ) as mock_psm, patch(
        "custom_components.go_e_solar_charger.pv_controller.PvSurplusController._set_goe_pv_switch",
        new=AsyncMock(),
    ) as mock_goe_pv_switch:
        entry = await _make_entry(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

        mode_entity = f"select.{DEVICE_SLUG}_pv_steuerungsmodus"
        status_entity = f"sensor.{DEVICE_SLUG}_pv_direktsteuerung_status"
        assert hass.states.get(mode_entity) is not None
        assert hass.states.get(f"number.{DEVICE_SLUG}_direkte_steuerung_max_ladestrom") is not None
        assert hass.states.get(f"button.{DEVICE_SLUG}_direkte_steuerung_jetzt_anwenden") is not None

        # Default mode is still "send values" - existing installs must not
        # change behaviour on update.
        assert hass.states.get(mode_entity).state == "Werte senden (go-e entscheidet)"
        assert mock_push.call_count >= 1
        assert mock_on.call_count == 0
        assert _state(hass, status_entity) == "Inaktiv (Werte senden aktiv)"

        # Switch to direct control - takes effect immediately.
        await hass.services.async_call(
            "select",
            "select_option",
            {
                "entity_id": mode_entity,
                "option": "Direkte Steuerung (Ampere/Phase)",
            },
            blocking=True,
        )
        await hass.async_block_till_done()

        assert "Laedt direkt" in _state(hass, status_entity)
        assert mock_psm.call_args.args[0] == PSM_FORCE_3_PHASE
        # 6000 W / (3 * 230 V) = 8.7 A, rounded down to 8 A - well under the
        # configured 16 A max, so no clamping kicks in here.
        assert mock_amp.call_args.args[0] == 8
        assert mock_on.call_count == 1
        assert _state(hass, f"sensor.{DEVICE_SLUG}_pv_freigabe_status") == "Inaktiv (Direkte Steuerung aktiv)"

        # go-e's *own* native PV-surplus switch must be turned off too -
        # otherwise it keeps waiting for ids updates that direct control
        # never sends, and can start fighting the amp/frc set directly.
        assert mock_goe_pv_switch.call_args.args[0] is False

        attrs = hass.states.get(status_entity).attributes
        assert attrs["gelesen_solar_w"] == 6000.0
        assert attrs["berechneter_ueberschuss_w"] == 6000.0
        assert attrs["ziel_ampere"] == 8
        assert attrs["ziel_phasen"] == 3

        # Switch back to "send values" - hands go-e back (release + psm
        # Auto) and the push feature resumes on its own.
        push_calls_before = mock_push.call_count
        await hass.services.async_call(
            "select",
            "select_option",
            {
                "entity_id": mode_entity,
                "option": "Werte senden (go-e entscheidet)",
            },
            blocking=True,
        )
        await hass.async_block_till_done()

        assert mock_release.call_count == 1
        assert mock_psm.call_args.args[0] == PSM_AUTO
        assert _state(hass, status_entity) == "Inaktiv (Werte senden aktiv)"
        assert mock_push.call_count > push_calls_before
        # ... and go-e's own PV switch is handed back too.
        assert mock_goe_pv_switch.call_args.args[0] is True


@pytest.mark.asyncio
async def test_pv_direct_defers_to_zoe_charge_limit(hass, enable_custom_integrations):
    """The direct-control feature must never start (or keep) charging a
    car the Auto charge limit feature has independently stopped because it
    hit its SoC limit - that stop always wins, regardless of PV surplus."""
    hass.states.async_set(ZOE_SOC_ENTITY, "90")  # already at/above its 80 % limit
    hass.states.async_set(ZOE_CHARGING_ENTITY, "on")
    hass.states.async_set(ZOE_CONNECTED_ENTITY, "on")

    hass.states.async_set(PV_SOC_ENTITY, "70")
    hass.states.async_set(PV_SOLAR_ENTITY, "6000")
    hass.states.async_set(PV_GRID_ENTITY, "-6000")
    hass.states.async_set(PV_BATTERY_ENTITY, "0")

    with patch(
        "custom_components.go_e_solar_charger.goe_client.GoEClient.stop_charging",
        new=AsyncMock(),
    ) as mock_stop, patch(
        "custom_components.go_e_solar_charger.goe_client.GoEClient.release",
        new=AsyncMock(),
    ), patch(
        "custom_components.go_e_solar_charger.goe_client.GoEClient.push_pv_values",
        new=AsyncMock(),
    ), patch(
        "custom_components.go_e_solar_charger.goe_client.GoEClient.force_charging_on",
        new=AsyncMock(),
    ) as mock_on, patch(
        "custom_components.go_e_solar_charger.goe_client.GoEClient.set_amp",
        new=AsyncMock(),
    ), patch(
        "custom_components.go_e_solar_charger.goe_client.GoEClient.set_phase_mode",
        new=AsyncMock(),
    ):
        entry = await _make_entry(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

        assert mock_stop.call_count == 1  # the Auto charge limit stopped it already

        await hass.services.async_call(
            "select",
            "select_option",
            {
                "entity_id": f"select.{DEVICE_SLUG}_pv_steuerungsmodus",
                "option": "Direkte Steuerung (Ampere/Phase)",
            },
            blocking=True,
        )
        await hass.async_block_till_done()

        # Plenty of PV surplus, but the car's own limit takes priority -
        # direct control must not try to start charging it.
        assert mock_on.call_count == 0
        assert "Ladelimit des Fahrzeugs aktiv" in _state(
            hass, f"sensor.{DEVICE_SLUG}_pv_direktsteuerung_status"
        )


@pytest.mark.asyncio
async def test_cheap_exit_does_not_reenable_goe_pv_switch_in_direct_mode(
    hass, enable_custom_integrations
):
    """Cheap-grid-charging turns go-e's own PV switch back on when a
    low-solar day ends - but only if the ids-push method actually owns
    that switch. While direct control is the active mode, that hand-back
    would immediately fight pv_controller.py's own management of the same
    switch (which wants it kept off - see pv_direct_controller.py)."""
    hass.states.async_set(ZOE_SOC_ENTITY, "50")
    hass.states.async_set(ZOE_CHARGING_ENTITY, "off")
    hass.states.async_set(ZOE_CONNECTED_ENTITY, "off")
    hass.states.async_set(PV_SOC_ENTITY, "70")
    hass.states.async_set(PV_SOLAR_ENTITY, "6000")
    hass.states.async_set(PV_GRID_ENTITY, "-6000")
    hass.states.async_set(PV_BATTERY_ENTITY, "0")

    hass.states.async_set(CHEAP_FORECAST_ENTITY, "18")  # below the 30 kWh threshold
    hass.states.async_set(CHEAP_PRICE_ENTITY, CHEAP_PRICE_EXPENSIVE)
    hass.states.async_set(CHEAP_GOE_PV_SWITCH_ENTITY, "on")

    with patch(
        "custom_components.go_e_solar_charger.goe_client.GoEClient.stop_charging",
        new=AsyncMock(),
    ), patch(
        "custom_components.go_e_solar_charger.goe_client.GoEClient.release",
        new=AsyncMock(),
    ), patch(
        "custom_components.go_e_solar_charger.goe_client.GoEClient.force_charging_on",
        new=AsyncMock(),
    ), patch(
        "custom_components.go_e_solar_charger.goe_client.GoEClient.push_pv_values",
        new=AsyncMock(),
    ), patch(
        "custom_components.go_e_solar_charger.goe_client.GoEClient.set_amp",
        new=AsyncMock(),
    ), patch(
        "custom_components.go_e_solar_charger.goe_client.GoEClient.set_phase_mode",
        new=AsyncMock(),
    ), patch(
        "custom_components.go_e_solar_charger.cheap_controller.CheapGridChargingController._set_goe_pv_switch",
        new=AsyncMock(),
    ) as mock_cheap_switch, patch(
        "custom_components.go_e_solar_charger.pv_controller.PvSurplusController._set_goe_pv_switch",
        new=AsyncMock(),
    ) as mock_pv_switch:
        entry = await _make_entry(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

        # Already a low-solar day at setup - the switch is off, owned by
        # cheap-grid-charging for the day. (pv_controller.py's own startup
        # sync may have already fired once before cheap-grid-charging's
        # own async_setup() latched today's suppression a moment later -
        # a harmless startup-ordering quirk also already present in the
        # existing PV-push feature; only calls from here on matter.)
        assert mock_cheap_switch.call_args.args == (False,)
        pv_switch_calls_after_setup = mock_pv_switch.call_count

        # Switch to direct control while still suppressed - the actual
        # go-e switch call is deferred to cheap-grid-charging's exit
        # rather than fought over immediately (see
        # PvSurplusController.async_set_control_mode's suppression guard).
        await hass.services.async_call(
            "select",
            "select_option",
            {
                "entity_id": f"select.{DEVICE_SLUG}_pv_steuerungsmodus",
                "option": "Direkte Steuerung (Ampere/Phase)",
            },
            blocking=True,
        )
        await hass.async_block_till_done()
        assert mock_pv_switch.call_count == pv_switch_calls_after_setup

        # Next evening: good forecast -> next midnight rolls the
        # suppression back off.
        hass.states.async_set(CHEAP_FORECAST_ENTITY, "45")
        _fire_evening_eval(hass)
        await hass.async_block_till_done()
        hass.states.async_set(CHEAP_PRICE_ENTITY, CHEAP_PRICE_CHEAP)
        await hass.async_block_till_done()

        # Cheap-grid-charging must NOT turn the switch back on - direct
        # control is still the active mode and wants it kept off.
        assert mock_cheap_switch.call_args.args != (True,)
        assert mock_pv_switch.call_count == pv_switch_calls_after_setup

        # And direct control actually resumed (rather than staying stuck
        # "Pausiert" from the suppression that just ended).
        assert "Laedt direkt" in _state(hass, f"sensor.{DEVICE_SLUG}_pv_direktsteuerung_status")


@pytest.mark.asyncio
async def test_pv_direct_corrects_surplus_once_goe_confirms_not_charging(
    hass, enable_custom_integrations
):
    """Reported in practice: after go-e stops actually drawing current for
    any reason the integration didn't request (finished, unplugged, or the
    amp/psm commands simply not landing), the "assumed car draw" feedback
    kept adding the old (now bogus) commanded power into the computed
    surplus forever, showing an impossibly large number and pushing the
    amp setting further up instead of correcting it."""
    hass.states.async_set(ZOE_SOC_ENTITY, "50")
    hass.states.async_set(ZOE_CHARGING_ENTITY, "off")
    hass.states.async_set(ZOE_CONNECTED_ENTITY, "off")

    hass.states.async_set(PV_SOC_ENTITY, "70")
    hass.states.async_set(PV_SOLAR_ENTITY, "6000")
    hass.states.async_set(PV_GRID_ENTITY, "-6000")  # exporting 6000 W, unchanged throughout
    hass.states.async_set(PV_BATTERY_ENTITY, "0")

    with patch(
        "custom_components.go_e_solar_charger.goe_client.GoEClient.stop_charging",
        new=AsyncMock(),
    ), patch(
        "custom_components.go_e_solar_charger.goe_client.GoEClient.release",
        new=AsyncMock(),
    ), patch(
        "custom_components.go_e_solar_charger.goe_client.GoEClient.push_pv_values",
        new=AsyncMock(),
    ), patch(
        "custom_components.go_e_solar_charger.goe_client.GoEClient.force_charging_on",
        new=AsyncMock(),
    ) as mock_on, patch(
        "custom_components.go_e_solar_charger.goe_client.GoEClient.set_amp",
        new=AsyncMock(),
    ) as mock_amp, patch(
        "custom_components.go_e_solar_charger.goe_client.GoEClient.set_phase_mode",
        new=AsyncMock(),
    ), patch(
        "custom_components.go_e_solar_charger.pv_controller.PvSurplusController._set_goe_pv_switch",
        new=AsyncMock(),
    ), patch(
        "custom_components.go_e_solar_charger.goe_client.GoEClient.get_car_state",
        new=AsyncMock(return_value=None),
    ) as mock_car_state, patch(
        # Not exercised by this test (see test_pv_direct_prefers_real_
        # measured_draw_over_the_amp_phase_guess below for that) - mocked
        # to None purely so this test's amp math keeps using the plain
        # amp/phase guess deterministically, without a real (if harmless)
        # network call to the fake go-e host on every evaluation.
        "custom_components.go_e_solar_charger.goe_client.GoEClient.get_total_power_w",
        new=AsyncMock(return_value=None),
    ):
        entry = await _make_entry(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

        await hass.services.async_call(
            "select",
            "select_option",
            {
                "entity_id": f"select.{DEVICE_SLUG}_pv_steuerungsmodus",
                "option": "Direkte Steuerung (Ampere/Phase)",
            },
            blocking=True,
        )
        await hass.async_block_till_done()

        status_entity = f"sensor.{DEVICE_SLUG}_pv_direktsteuerung_status"
        # go-e's car status is now read on every evaluation while this
        # feature is enabled and not deferring to the Auto charge limit -
        # not just while already charging - so it can also catch a stop
        # that silently didn't take effect (see the v0.8.4 bugfix below).
        assert mock_car_state.call_count == 1
        # 6000 W / (3 * 230 V) = 8.7 A, rounded down to 8 A.
        assert mock_amp.call_args.args[0] == 8
        assert hass.states.get(status_entity).attributes["berechneter_ueberschuss_w"] == 6000.0
        assert mock_on.call_count == 1  # the initial ACTION_START

        button_entity = f"button.{DEVICE_SLUG}_direkte_steuerung_jetzt_anwenden"

        # go-e confirms the car is actually charging - the assumed 8 A / 3-
        # phase (5520 W) is added back on top of the unchanged 6000 W
        # export, same as before the fix (this is the intended feedback
        # behaviour when the assumption is confirmed correct).
        mock_car_state.return_value = 2  # CAR_STATE_CHARGING
        await hass.services.async_call(
            "button", "press", {"entity_id": button_entity}, blocking=True
        )
        await hass.async_block_till_done()
        assert mock_car_state.call_count == 2
        attrs = hass.states.get(status_entity).attributes
        assert attrs["berechneter_ueberschuss_w"] == 6000.0 + 8 * 3 * 230
        assert attrs["auto_laedt_wirklich"] is True
        assert mock_on.call_count == 1  # confirmed fine - no need to re-send frc=On

        # go-e now confirms the car is NOT actually charging (e.g.
        # finished) - the assumed draw must drop out entirely, correcting
        # the surplus back down to the real 6000 W rather than continuing
        # to inflate it, and the amp is NOT bumped up to the (bogus) max.
        # Also reported in practice: with this same fix, the status text
        # up to now still just kept saying "Laedt direkt" while go-e's own
        # frc had e.g. silently reverted, so nothing was actually flowing -
        # this must both surface that mismatch in the status text AND
        # re-send frc=On once to try to actually recover the charge.
        mock_car_state.return_value = CAR_STATE_COMPLETE
        await hass.services.async_call(
            "button", "press", {"entity_id": button_entity}, blocking=True
        )
        await hass.async_block_till_done()
        attrs = hass.states.get(status_entity).attributes
        assert attrs["berechneter_ueberschuss_w"] == 6000.0
        assert attrs["auto_laedt_wirklich"] is False
        assert attrs["gelesener_goe_ladezustand"] == CAR_STATE_COMPLETE
        assert mock_amp.call_args.args[0] != 16
        status_text = _state(hass, status_entity)
        assert "Laedt direkt: 8 A" in status_text
        assert "Auto laedt laut go-e-Status nicht" in status_text
        assert mock_on.call_count == 2  # frc=On re-sent once to try to recover

        # Pressing again while go-e still reports the car as not actually
        # charging must NOT keep re-sending frc=On on every single
        # evaluation - a genuinely unplugged/broken car would otherwise be
        # spammed with "start" commands forever. Only the much slower
        # periodic PV_DIRECT_REASSERT_INTERVAL_SECONDS timer retries again
        # after that (not exercised here).
        await hass.services.async_call(
            "button", "press", {"entity_id": button_entity}, blocking=True
        )
        await hass.async_block_till_done()
        assert mock_on.call_count == 2

        # Once go-e confirms charging resumed, the "already retried" guard
        # resets - so a *later*, separate stall gets its own fresh retry.
        mock_car_state.return_value = 2  # CAR_STATE_CHARGING
        await hass.services.async_call(
            "button", "press", {"entity_id": button_entity}, blocking=True
        )
        await hass.async_block_till_done()
        assert mock_on.call_count == 2

        mock_car_state.return_value = CAR_STATE_COMPLETE
        await hass.services.async_call(
            "button", "press", {"entity_id": button_entity}, blocking=True
        )
        await hass.async_block_till_done()
        assert mock_on.call_count == 3


@pytest.mark.asyncio
async def test_pv_direct_does_not_resend_psm_on_a_bare_amp_update(
    hass, enable_custom_integrations
):
    """Reported in practice: charging via go-e's own logic starts right
    away, but via this feature it never actually settles into charging,
    even though every individual go-e command is accepted. Before this
    fix, "psm" was resent on *every* update, including a bare amp change
    with no phase switch at all - the working theory is that go-e treats
    any psm write as a manual mode override and re-arms its own app-side
    "tap to continue" confirmation, which would explain both the repeated
    prompts and why a charge could never survive past the next
    evaluation. "psm" must now only be sent on an actual start, or when
    the phase count is actually changing - never on a bare amp
    adjustment (also kinder to the physical phase-switch relay)."""
    hass.states.async_set(ZOE_SOC_ENTITY, "50")
    hass.states.async_set(ZOE_CHARGING_ENTITY, "off")
    hass.states.async_set(ZOE_CONNECTED_ENTITY, "off")

    hass.states.async_set(PV_SOC_ENTITY, "70")
    hass.states.async_set(PV_SOLAR_ENTITY, "6000")
    hass.states.async_set(PV_GRID_ENTITY, "-6210")  # starts on 3 phases
    hass.states.async_set(PV_BATTERY_ENTITY, "0")

    with patch(
        "custom_components.go_e_solar_charger.goe_client.GoEClient.stop_charging",
        new=AsyncMock(),
    ), patch(
        "custom_components.go_e_solar_charger.goe_client.GoEClient.release",
        new=AsyncMock(),
    ), patch(
        "custom_components.go_e_solar_charger.goe_client.GoEClient.push_pv_values",
        new=AsyncMock(),
    ), patch(
        "custom_components.go_e_solar_charger.goe_client.GoEClient.force_charging_on",
        new=AsyncMock(),
    ), patch(
        "custom_components.go_e_solar_charger.goe_client.GoEClient.set_amp",
        new=AsyncMock(),
    ) as mock_amp, patch(
        "custom_components.go_e_solar_charger.goe_client.GoEClient.set_phase_mode",
        new=AsyncMock(),
    ) as mock_psm, patch(
        "custom_components.go_e_solar_charger.pv_controller.PvSurplusController._set_goe_pv_switch",
        new=AsyncMock(),
    ), patch(
        "custom_components.go_e_solar_charger.goe_client.GoEClient.get_car_state",
        new=AsyncMock(return_value=None),
    ), patch(
        # Kept as the plain amp/phase guess for this test's exact amp math -
        # see the comment on the same patch further up.
        "custom_components.go_e_solar_charger.goe_client.GoEClient.get_total_power_w",
        new=AsyncMock(return_value=None),
    ):
        entry = await _make_entry(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

        await hass.services.async_call(
            "select",
            "select_option",
            {
                "entity_id": f"select.{DEVICE_SLUG}_pv_steuerungsmodus",
                "option": "Direkte Steuerung (Ampere/Phase)",
            },
            blocking=True,
        )
        await hass.async_block_till_done()

        # Initial start: psm IS sent (3-phase), amp = 9 A.
        assert mock_psm.call_count == 1
        assert mock_psm.call_args.args[0] == PSM_FORCE_3_PHASE
        assert mock_amp.call_args.args[0] == 9

        # Export rises a bit, still comfortably on 3 phases - only the amp
        # target changes (9 A -> 10 A), the phase stays the same. Note the
        # "assumed car draw" feedback (see pv_direct_logic.py): available
        # power = export + the 9 A/3-phase already assumed to be flowing
        # (6210 W), so -690 W of further export (690 + 6210 = 6900 W,
        # exactly 10 A) gets there without a huge swing.
        psm_calls_after_start = mock_psm.call_count
        hass.states.async_set(PV_GRID_ENTITY, "-690")
        await hass.async_block_till_done()
        assert mock_amp.call_args.args[0] == 10
        assert mock_psm.call_count == psm_calls_after_start  # NOT resent

        # Export drops enough (here: briefly net-importing, on top of the
        # assumed 10 A/3-phase = 6900 W) to actually cross back down to 1
        # phase - this time psm legitimately needs to be (and is) resent.
        hass.states.async_set(PV_GRID_ENTITY, "3200")
        await hass.async_block_till_done()
        assert mock_psm.call_count == psm_calls_after_start + 1
        assert mock_psm.call_args.args[0] == PSM_FORCE_1_PHASE
        assert mock_amp.call_args.args[0] == 16

        # Another bare amp-only change while staying on 1 phase (assumed
        # 16 A/1-phase = 3680 W now) - again must not resend psm.
        psm_calls_after_switch = mock_psm.call_count
        hass.states.async_set(PV_GRID_ENTITY, "920")
        await hass.async_block_till_done()
        assert mock_amp.call_args.args[0] == 12
        assert mock_psm.call_count == psm_calls_after_switch


@pytest.mark.asyncio
async def test_pv_direct_reasserts_stop_when_goe_never_actually_stopped(
    hass, enable_custom_integrations
):
    """Reported in practice: when the sun goes down and the surplus drops
    below the minimum, this feature correctly decides "keine Ladung" and
    sends frc=Off - but once it believes charging is already stopped, it
    never checked again whether go-e actually honoured that, so a stop
    that silently didn't take effect (same family of issue as frc
    apparently not sticking on start) pulled grid power indefinitely with
    nothing ever re-sending "stop". Must retry periodically (much faster
    than the frc=On stall guard, since this actively costs money) for as
    long as go-e's own carState keeps confirming it's still charging."""
    hass.states.async_set(ZOE_SOC_ENTITY, "50")
    hass.states.async_set(ZOE_CHARGING_ENTITY, "off")
    hass.states.async_set(ZOE_CONNECTED_ENTITY, "off")

    hass.states.async_set(PV_SOC_ENTITY, "70")
    hass.states.async_set(PV_SOLAR_ENTITY, "6000")
    hass.states.async_set(PV_GRID_ENTITY, "-6000")  # plenty of surplus to start
    hass.states.async_set(PV_BATTERY_ENTITY, "0")

    fake_now = [1000.0]

    with patch(
        "custom_components.go_e_solar_charger.goe_client.GoEClient.stop_charging",
        new=AsyncMock(),
    ) as mock_stop, patch(
        "custom_components.go_e_solar_charger.goe_client.GoEClient.release",
        new=AsyncMock(),
    ), patch(
        "custom_components.go_e_solar_charger.goe_client.GoEClient.push_pv_values",
        new=AsyncMock(),
    ), patch(
        "custom_components.go_e_solar_charger.goe_client.GoEClient.force_charging_on",
        new=AsyncMock(),
    ), patch(
        "custom_components.go_e_solar_charger.goe_client.GoEClient.set_amp",
        new=AsyncMock(),
    ), patch(
        "custom_components.go_e_solar_charger.goe_client.GoEClient.set_phase_mode",
        new=AsyncMock(),
    ), patch(
        "custom_components.go_e_solar_charger.pv_controller.PvSurplusController._set_goe_pv_switch",
        new=AsyncMock(),
    ), patch(
        "custom_components.go_e_solar_charger.goe_client.GoEClient.get_car_state",
        new=AsyncMock(return_value=2),  # CAR_STATE_CHARGING throughout
    ) as mock_car_state, patch(
        # Kept as the plain amp/phase guess for this test's exact
        # available-power math - see the comment on the same patch further
        # up in this file.
        "custom_components.go_e_solar_charger.goe_client.GoEClient.get_total_power_w",
        new=AsyncMock(return_value=None),
    ), patch(
        "custom_components.go_e_solar_charger.pv_direct_controller.time.monotonic",
        new=lambda: fake_now[0],
    ):
        entry = await _make_entry(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

        await hass.services.async_call(
            "select",
            "select_option",
            {
                "entity_id": f"select.{DEVICE_SLUG}_pv_steuerungsmodus",
                "option": "Direkte Steuerung (Ampere/Phase)",
            },
            blocking=True,
        )
        await hass.async_block_till_done()

        status_entity = f"sensor.{DEVICE_SLUG}_pv_direktsteuerung_status"
        assert "Laedt direkt" in _state(hass, status_entity)
        assert mock_stop.call_count == 0

        # The sun goes down: surplus drops well below the 1-phase minimum
        # (6 A * 230 V = 1380 W) - accounting for the "assumed car draw"
        # feedback (9 A/3-phase = 6210 W already assumed flowing, see
        # pv_direct_logic.py), a swing to importing 6000 W lands the
        # available power at 6210 - 6000 = 210 W, well under the minimum.
        # The natural first stop is sent...
        hass.states.async_set(PV_GRID_ENTITY, "6000")  # importing 6000 W
        await hass.async_block_till_done()
        assert "keine Ladung" in _state(hass, status_entity)
        assert mock_stop.call_count == 1

        # ...but go-e's own carState (mocked to always report "Charging")
        # never confirms the stop actually took effect. Well within the
        # 15 s stop-reassert cooldown, pressing again must NOT spam
        # another stop_charging() call yet.
        button_entity = f"button.{DEVICE_SLUG}_direkte_steuerung_jetzt_anwenden"
        fake_now[0] += 5
        await hass.services.async_call(
            "button", "press", {"entity_id": button_entity}, blocking=True
        )
        await hass.async_block_till_done()
        assert mock_car_state.call_count >= 1
        assert mock_stop.call_count == 1

        # Past PV_DIRECT_STOP_REASSERT_INTERVAL_SECONDS (15 s), still
        # confirmed charging despite the stop - must resend frc=Off again,
        # not just silently keep saying "keine Ladung" while grid power
        # keeps flowing.
        fake_now[0] += 15
        await hass.services.async_call(
            "button", "press", {"entity_id": button_entity}, blocking=True
        )
        await hass.async_block_till_done()
        assert mock_stop.call_count == 2

        # Once go-e finally confirms it actually stopped, no further
        # resends are needed.
        mock_car_state.return_value = CAR_STATE_COMPLETE
        fake_now[0] += 15
        await hass.services.async_call(
            "button", "press", {"entity_id": button_entity}, blocking=True
        )
        await hass.async_block_till_done()
        assert mock_stop.call_count == 2


@pytest.mark.asyncio
async def test_pv_direct_prefers_real_measured_draw_over_the_amp_phase_guess(
    hass, enable_custom_integrations
):
    """Reported in practice: charging pauses briefly and then resumes at a
    much higher amp/phase target than the real PV surplus (5.6 kW solar,
    1.8 kW consumption) justifies - "Laedt direkt: 13 A / 3-phasig
    (Ueberschuss 9124 W)" while the car itself can't have been pulling
    anywhere near that. Root cause: the "assumed car draw" feedback (see
    pv_direct_logic.py) keeps assuming the last *commanded* amp/phase is
    still flowing even once the car's own charge curve tapers off near
    full - a plain charging/not-charging check can't catch that, only a
    real power reading can. Once go-e's live "nrg" reading is available,
    it must be used instead of the stale amp*phase guess."""
    hass.states.async_set(ZOE_SOC_ENTITY, "50")
    hass.states.async_set(ZOE_CHARGING_ENTITY, "off")
    hass.states.async_set(ZOE_CONNECTED_ENTITY, "off")

    hass.states.async_set(PV_SOC_ENTITY, "70")
    hass.states.async_set(PV_SOLAR_ENTITY, "6000")
    hass.states.async_set(PV_GRID_ENTITY, "-6000")  # exporting 6000 W throughout
    hass.states.async_set(PV_BATTERY_ENTITY, "0")

    with patch(
        "custom_components.go_e_solar_charger.goe_client.GoEClient.stop_charging",
        new=AsyncMock(),
    ), patch(
        "custom_components.go_e_solar_charger.goe_client.GoEClient.release",
        new=AsyncMock(),
    ), patch(
        "custom_components.go_e_solar_charger.goe_client.GoEClient.push_pv_values",
        new=AsyncMock(),
    ), patch(
        "custom_components.go_e_solar_charger.goe_client.GoEClient.force_charging_on",
        new=AsyncMock(),
    ), patch(
        "custom_components.go_e_solar_charger.goe_client.GoEClient.set_amp",
        new=AsyncMock(),
    ) as mock_amp, patch(
        "custom_components.go_e_solar_charger.goe_client.GoEClient.set_phase_mode",
        new=AsyncMock(),
    ), patch(
        "custom_components.go_e_solar_charger.pv_controller.PvSurplusController._set_goe_pv_switch",
        new=AsyncMock(),
    ), patch(
        "custom_components.go_e_solar_charger.goe_client.GoEClient.get_car_state",
        new=AsyncMock(return_value=2),  # CAR_STATE_CHARGING
    ), patch(
        "custom_components.go_e_solar_charger.goe_client.GoEClient.get_total_power_w",
        new=AsyncMock(return_value=None),
    ) as mock_power:
        entry = await _make_entry(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

        await hass.services.async_call(
            "select",
            "select_option",
            {
                "entity_id": f"select.{DEVICE_SLUG}_pv_steuerungsmodus",
                "option": "Direkte Steuerung (Ampere/Phase)",
            },
            blocking=True,
        )
        await hass.async_block_till_done()

        # Initial start: no real power reading yet possible (wasn't
        # charging a moment ago), so it's still the plain guess -
        # 6000 W / (3 * 230 V) = 8.7 A, rounded down to 8 A.
        assert mock_amp.call_args.args[0] == 8
        assert mock_power.call_count == 0

        # Now go-e's own live measurement says the car is actually only
        # drawing 1000 W (charge curve tapering near full) - NOT the
        # 8 A * 3 * 230 V = 5520 W the plain guess would still assume.
        # The real reading must be used: 6000 (export) + 1000 (real draw)
        # = 7000 W available, i.e. 10 A - not the wildly overstated
        # 6000 + 5520 = 11520 W (which would clamp to the 16 A max).
        mock_power.return_value = 1000.0
        button_entity = f"button.{DEVICE_SLUG}_direkte_steuerung_jetzt_anwenden"
        await hass.services.async_call(
            "button", "press", {"entity_id": button_entity}, blocking=True
        )
        await hass.async_block_till_done()
        assert mock_power.call_count == 1
        assert mock_amp.call_args.args[0] == 10

        status_entity = f"sensor.{DEVICE_SLUG}_pv_direktsteuerung_status"
        attrs = hass.states.get(status_entity).attributes
        assert attrs["berechneter_ueberschuss_w"] == 7000.0
        assert attrs["echte_ladeleistung_w"] == 1000.0

        # go-e's live reading becomes unavailable again (network hiccup) -
        # must fall back to the plain guess rather than treating the read
        # failure as "drawing zero", which would wrongly stop the charge.
        mock_power.return_value = None
        await hass.services.async_call(
            "button", "press", {"entity_id": button_entity}, blocking=True
        )
        await hass.async_block_till_done()
        # Now assumes the last-applied 10 A / 3-phase = 6900 W is flowing:
        # 6000 + 6900 = 12900 W, clamped to the 16 A max.
        assert mock_amp.call_args.args[0] == 16
        attrs = hass.states.get(status_entity).attributes
        assert attrs["echte_ladeleistung_w"] is None
