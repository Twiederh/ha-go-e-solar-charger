"""Glue between Home Assistant state and the pure logic in cheap_logic.py.

The daily decision (_next_day_*, _today_*) is kept up to date regardless of
whether the feature is enabled, so a re-enable can catch up immediately
instead of waiting for the next evening/midnight cycle. It is also stored on
disk together with what was last sent to go-e: a restart in the middle of the
cheap window must neither re-decide "today" from a forecast that already
describes the next day, nor forget that charging is still being forced.

What both cars should be doing is derived from the current situation in
_reconcile(), which runs on every relevant change and once a minute. It only
sends something when that differs from what was last sent *successfully*, so a
failed command is retried and a car plugged in mid-window is picked up.
"""
import asyncio
import logging
from datetime import date, timedelta
from typing import Optional

from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.config_entries import ConfigEntry
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import (
    async_track_state_change_event,
    async_track_time_change,
    async_track_time_interval,
)
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .cheap_logic import (
    ACTION_ENTER_LOW_SOLAR_DAY,
    ACTION_EXIT_LOW_SOLAR_DAY,
    DailyRolloverInput,
    ForecastDecisionInput,
    PriceWindowInput,
    WindowEdgeInput,
    decide_daily_rollover,
    decide_window_edge,
    is_cheap_now,
    is_low_solar_day,
    status_text,
)
from .const import (
    CHEAP_FORECAST_EVAL_HOUR,
    CHEAP_FORECAST_EVAL_MINUTE,
    CONF_CHEAP_FORECAST_ENTITY,
    CONF_CHEAP_FORECAST_THRESHOLD,
    CONF_CHEAP_GOE_PV_SWITCH_ENTITY,
    CONF_CHEAP_POWERWALL_CHARGE_THRESHOLD,
    CONF_CHEAP_PRICE_ENTITY,
    CONF_CHEAP_PRICE_THRESHOLD,
    CONF_GOE_API_KEY,
    CONF_GOE_HOST,
    CONF_PV_BATTERY_ENTITY,
    CONF_ZOE_CAR_CONNECTED_ENTITY,
    CONF_ZOE_CAR_CONNECTED_ON_STATE,
    DEFAULT_CHEAP_FORECAST_THRESHOLD,
    DEFAULT_CHEAP_POWERWALL_CHARGE_THRESHOLD,
    DEFAULT_CHEAP_PRICE_THRESHOLD,
    DEFAULT_TESLA_CAR_NAME,
    DEFAULT_ZOE_CAR_CONNECTED_ON_STATE,
    DEFAULT_ZOE_CAR_NAME,
    DOMAIN,
    PV_CONTROL_MODE_DIRECT,
    SIGNAL_CHEAP_STATUS_UPDATE,
)
from .goe_client import GoEClient

_LOGGER = logging.getLogger(__name__)

RECONCILE_INTERVAL = timedelta(seconds=60)

# What this feature wants go-e's "frc" to be / last successfully set it to.
FORCE_NEUTRAL = "neutral"
FORCE_ON = "on"
FORCE_OFF = "off"
# After a restart: something was being forced, but whether it still is, is
# anyone's guess - so whatever is wanted now gets sent in any case.
FORCE_UNKNOWN = "unknown"


def cheap_store(hass: HomeAssistant, entry_id: str) -> Store:
    return Store(hass, 1, f"{DOMAIN}.{entry_id}.cheap")


NOT_CONFIGURED_TEXT = (
    'Nicht konfiguriert - bitte unter "Konfigurieren" Solar-Vorhersage, '
    "Strompreis und go-e-PV-Schalter angeben."
)


class CheapGridChargingController:
    """One instance per config entry. On days with a poor solar forecast,
    suppresses PV-surplus charging entirely (for the go-e car and, if
    configured, the Tesla's own PV/export-based gating) and instead
    force-charges both from the grid during the configured cheap price
    window - unless the Powerwall itself is charging from the grid, in
    which case only one of the two may charge at a time, per priority."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        on_frc_changed=None,
        tesla_controller=None,
        zoe_controller=None,
        pv_controller=None,
        pv_direct_controller=None,
    ) -> None:
        self.hass = hass
        self.entry = entry
        self._on_frc_changed = on_frc_changed
        self._tesla_controller = tesla_controller
        self._zoe_controller = zoe_controller
        # Only needed to avoid fighting pv_controller.py's own management
        # of the go-e PV switch while direct control (rather than the
        # ids-push method) is the active mode - see _apply_rollover_action
        # below and pv_controller.py's _sync_goe_pv_switch_for_mode.
        self._pv_controller = pv_controller
        self._pv_direct_controller = pv_direct_controller
        config = {**entry.data, **entry.options}
        self._forecast_entity = config.get(CONF_CHEAP_FORECAST_ENTITY)
        self._price_entity = config.get(CONF_CHEAP_PRICE_ENTITY)
        self._goe_pv_switch_entity = config.get(CONF_CHEAP_GOE_PV_SWITCH_ENTITY)
        self._car_connected_entity = config.get(CONF_ZOE_CAR_CONNECTED_ENTITY)
        self._car_connected_on_state = config.get(
            CONF_ZOE_CAR_CONNECTED_ON_STATE, DEFAULT_ZOE_CAR_CONNECTED_ON_STATE
        )
        self._battery_entity = config.get(CONF_PV_BATTERY_ENTITY)
        self._configured = bool(
            self._forecast_entity and self._price_entity and self._goe_pv_switch_entity
        )
        self._goe = GoEClient(
            async_get_clientsession(hass),
            config[CONF_GOE_HOST],
            config.get(CONF_GOE_API_KEY, ""),
        )

        # Set from restored entity state right after platform setup, before
        # async_setup() runs - see __init__.py.
        self.forecast_threshold: float = config.get(
            CONF_CHEAP_FORECAST_THRESHOLD, DEFAULT_CHEAP_FORECAST_THRESHOLD
        )
        self.price_threshold: float = config.get(
            CONF_CHEAP_PRICE_THRESHOLD, DEFAULT_CHEAP_PRICE_THRESHOLD
        )
        self.powerwall_charge_threshold: float = config.get(
            CONF_CHEAP_POWERWALL_CHARGE_THRESHOLD, DEFAULT_CHEAP_POWERWALL_CHARGE_THRESHOLD
        )
        # Display label for this car's own entities/status text - e.g.
        # "Zoe Ladelimit" if the go-e car was named "Zoe". Falls back to
        # the default name if the controller wasn't passed in (shouldn't
        # happen outside tests exercising this controller in isolation).
        self.zoe_car_label: str = (
            self._zoe_controller.car_label
            if self._zoe_controller is not None
            else f"{DEFAULT_ZOE_CAR_NAME} Ladelimit"
        )
        self.zoe_car_name: str = (
            self._zoe_controller.car_name
            if self._zoe_controller is not None
            else DEFAULT_ZOE_CAR_NAME
        )
        self.tesla_car_label: str = (
            self._tesla_controller.car_name
            if self._tesla_controller is not None
            else DEFAULT_TESLA_CAR_NAME
        )
        # Priority option labels use the plain car name (not the
        # "<name> Ladelimit" entity-label form) - "Zoe zuerst" reads better
        # than "Zoe Ladelimit zuerst" once the car has an actual name
        # rather than the generic default "Auto".
        self.priority_option_zoe_first: str = f"{self.zoe_car_name} zuerst"
        self.priority_option_tesla_first: str = f"{self.tesla_car_label} zuerst"
        # Live-adjustable via select.py, not part of the config flow.
        self.car_priority: str = self.priority_option_zoe_first
        self.enabled: bool = True
        self.status_text: str = "Initialisiere ..."

        # The *_date fields say whether there is a decision at all (None = no
        # usable forecast so far) and, after a restart, which day it is for.
        self._next_day_date: Optional[date] = None
        self._today_date: Optional[date] = None
        self._next_day_low_solar: bool = False
        self._next_day_forecast_kwh: Optional[float] = None
        self._today_low_solar: bool = False
        self._today_forecast_kwh: Optional[float] = None
        self._suppressing: bool = False
        self._zoe_applied: str = FORCE_NEUTRAL
        self._command_failed: bool = False
        # None = same meaning as FORCE_UNKNOWN
        self._tesla_charging: Optional[bool] = False
        self._was_cheap: Optional[bool] = None

        self._store = cheap_store(hass, entry.entry_id)
        self._saved: Optional[dict] = None
        # All handlers await go-e/services in the middle of changing the
        # state above, so they must not interleave.
        self._lock = asyncio.Lock()

        self._unsub_forecast = None
        self._unsub_connected = None
        self._unsub_reconcile = None
        self._unsub_price = None
        self._unsub_battery = None
        self._unsub_eval_timer = None

    @property
    def signal(self) -> str:
        return f"{SIGNAL_CHEAP_STATUS_UPDATE}_{self.entry.entry_id}"

    @property
    def suppress_pv(self) -> bool:
        """True while this feature has taken over for the day - the
        PV-surplus feature should not send anything at all while this is
        true, not even the zeroed safety values."""
        return self.enabled and self._suppressing

    @property
    def suppress_tesla(self) -> bool:
        """True while this feature has taken over for the day - the
        Tesla's own PV/export-based gating should stay inert while this is
        true, since this controller drives the Tesla switch directly."""
        return self.enabled and self._suppressing

    @property
    def _zoe_charging(self) -> bool:
        return self._zoe_applied == FORCE_ON

    async def async_setup(self) -> None:
        if not self._configured:
            self.status_text = NOT_CONFIGURED_TEXT
            async_dispatcher_send(self.hass, self.signal)
            return

        self._unsub_price = async_track_state_change_event(
            self.hass, [self._price_entity], self._handle_price_event
        )
        if self._battery_entity:
            self._unsub_battery = async_track_state_change_event(
                self.hass, [self._battery_entity], self._handle_reconcile
            )
        if self._car_connected_entity:
            self._unsub_connected = async_track_state_change_event(
                self.hass, [self._car_connected_entity], self._handle_reconcile
            )
        self._unsub_forecast = async_track_state_change_event(
            self.hass, [self._forecast_entity], self._handle_forecast_event
        )
        self._unsub_reconcile = async_track_time_interval(
            self.hass, self._handle_reconcile, RECONCILE_INTERVAL
        )
        self._unsub_eval_timer = async_track_time_change(
            self.hass,
            self._handle_evening_eval,
            hour=CHEAP_FORECAST_EVAL_HOUR,
            minute=CHEAP_FORECAST_EVAL_MINUTE,
            second=0,
        )
        async with self._lock:
            await self._async_restore()
            # Whatever could not be restored (fresh install, or Home
            # Assistant was off for longer) is sampled right now rather than
            # waiting for the next evening evaluation.
            self._adopt_missing_decisions()
            await self._async_resync()
            self._refresh_status()

    async def _async_restore(self) -> None:
        stored = await self._store.async_load()
        if not stored:
            return
        self._saved = stored
        if stored["zoe_applied"] != FORCE_NEUTRAL:
            self._zoe_applied = FORCE_UNKNOWN
        if stored["tesla_charging"]:
            self._tesla_charging = None
        today = dt_util.now().date()
        by_date = {
            stored[f"{slot}_date"]: (stored[f"{slot}_low_solar"], stored[f"{slot}_forecast_kwh"])
            # next_day last: if both name the same day it is the newer one
            for slot in ("today", "next_day")
            if stored[f"{slot}_date"]
        }
        if (decision := by_date.get(today.isoformat())) is not None:
            self._today_low_solar, self._today_forecast_kwh = decision
            self._today_date = today
        tomorrow = today + timedelta(days=1)
        if (decision := by_date.get(tomorrow.isoformat())) is not None:
            self._next_day_low_solar, self._next_day_forecast_kwh = decision
            self._next_day_date = tomorrow

    async def _async_save(self) -> None:
        data = {
            "today_date": self._today_date.isoformat() if self._today_date else None,
            "today_low_solar": self._today_low_solar,
            "today_forecast_kwh": self._today_forecast_kwh,
            "next_day_date": self._next_day_date.isoformat() if self._next_day_date else None,
            "next_day_low_solar": self._next_day_low_solar,
            "next_day_forecast_kwh": self._next_day_forecast_kwh,
            "zoe_applied": self._zoe_applied,
            "tesla_charging": self._tesla_charging is not False,
        }
        if data != self._saved:
            await self._store.async_save(data)
            self._saved = data

    def async_unload(self) -> None:
        if self._unsub_price:
            self._unsub_price()
            self._unsub_price = None
        if self._unsub_battery:
            self._unsub_battery()
            self._unsub_battery = None
        if self._unsub_eval_timer:
            self._unsub_eval_timer()
            self._unsub_eval_timer = None
        for name in ("_unsub_forecast", "_unsub_connected", "_unsub_reconcile"):
            if unsub := getattr(self, name):
                unsub()
                setattr(self, name, None)

    # --- sensor reads ----------------------------------------------------

    def _read_float(self, entity_id) -> Optional[float]:
        if not entity_id:
            return None
        state = self.hass.states.get(entity_id)
        if state is None or state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
            return None
        try:
            return float(state.state)
        except (TypeError, ValueError):
            return None

    def _read_car_connected(self) -> Optional[bool]:
        if not self._car_connected_entity:
            return None
        state = self.hass.states.get(self._car_connected_entity)
        if state is None or state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
            return None
        return state.state.strip().lower() == self._car_connected_on_state.strip().lower()

    def _read_price_input(self) -> PriceWindowInput:
        return PriceWindowInput(self._read_float(self._price_entity), self.price_threshold)

    def _read_powerwall_charging(self) -> bool:
        """True while the Powerwall itself is drawing more than the
        configured threshold from the grid/PV to charge itself. When the
        battery sensor is unavailable, conservatively assume it IS charging
        - risking an unnecessarily paused car is safer than risking an
        overload by letting both charge when we can't actually tell."""
        battery_w = self._read_float(self._battery_entity)
        if battery_w is None:
            return True
        charging_w = -battery_w
        return charging_w > self.powerwall_charge_threshold

    def _tesla_configured(self) -> bool:
        return self._tesla_controller is not None and self._tesla_controller.configured

    def _zoe_has_priority(self) -> bool:
        return self.car_priority != self.priority_option_tesla_first

    def _window_edge_input(self, *, entering: bool, leaving: bool) -> WindowEdgeInput:
        return WindowEdgeInput(
            entering=entering,
            leaving=leaving,
            low_solar_today=self._today_low_solar,
            car_connected=self._read_car_connected(),
            tesla_configured=self._tesla_configured(),
            powerwall_charging=self._read_powerwall_charging(),
            zoe_has_priority=self._zoe_has_priority(),
        )

    # --- event handlers ----------------------------------------------------

    def _sample_forecast(self, *, today: bool, next_day: bool) -> None:
        """Latches the forecast entity's current value as the decision for
        the given day(s); keeps the previous one if it is unavailable."""
        forecast_kwh = self._read_float(self._forecast_entity)
        decision = is_low_solar_day(ForecastDecisionInput(forecast_kwh, self.forecast_threshold))
        if decision is None:
            return
        date_now = dt_util.now().date()
        if next_day:
            self._next_day_low_solar = decision
            self._next_day_forecast_kwh = forecast_kwh
            self._next_day_date = date_now + timedelta(days=1)
        if today:
            self._today_low_solar = decision
            self._today_forecast_kwh = forecast_kwh
            self._today_date = date_now

    def _adopt_missing_decisions(self) -> None:
        self._sample_forecast(
            today=self._today_date is None, next_day=self._next_day_date is None
        )

    @callback
    def _handle_forecast_event(self, event: Event) -> None:
        # Only fills gaps (e.g. the forecast integration came up after this
        # one); an existing decision is changed by the evening evaluation.
        if self._today_date is None or self._next_day_date is None:
            self.hass.async_create_task(self._async_adopt_forecast())

    async def _async_adopt_forecast(self) -> None:
        async with self._lock:
            self._adopt_missing_decisions()
            await self._async_resync()
            self._refresh_status()

    @callback
    def _handle_evening_eval(self, now) -> None:
        self.hass.async_create_task(self._async_evening_eval())

    async def _async_evening_eval(self) -> None:
        async with self._lock:
            self._sample_forecast(today=False, next_day=True)
            await self._async_save()
            self._refresh_status()

    @callback
    def _handle_price_event(self, event: Event) -> None:
        self.hass.async_create_task(self._async_handle_price_change())

    async def _async_handle_price_change(self) -> None:
        async with self._lock:
            now_cheap = is_cheap_now(self._read_price_input())
            # The very first reading after a start is not an edge: the window
            # may have been open for hours already.
            if now_cheap and self._was_cheap is False:
                # The price window opens exactly at local midnight in this
                # setup, which conveniently is also the right moment to roll
                # yesterday evening's latched decision over into "today"'s.
                has_decision = self._next_day_date is not None
                self._today_low_solar = has_decision and self._next_day_low_solar
                self._today_forecast_kwh = self._next_day_forecast_kwh if has_decision else None
                self._today_date = dt_util.now().date() if has_decision else None
                self._next_day_date = None
                if not has_decision:
                    self._sample_forecast(today=True, next_day=False)
            await self._async_resync()
            self._refresh_status()

    @callback
    def _handle_reconcile(self, _event_or_now) -> None:
        self.hass.async_create_task(self._async_handle_reconcile())

    async def _async_handle_reconcile(self) -> None:
        async with self._lock:
            await self._reconcile()
            self._refresh_status()

    @callback
    def async_frc_overridden(self) -> None:
        """The Auto charge limit has just written "frc" itself, so whatever
        this feature had set there is gone."""
        if self._configured:
            self._zoe_applied = FORCE_NEUTRAL
            self._handle_reconcile(None)

    # --- action application ----------------------------------------------

    async def _apply_rollover_action(self, action) -> None:
        if action == ACTION_ENTER_LOW_SOLAR_DAY:
            self._suppressing = True
            if self.enabled:
                await self._set_goe_pv_switch(False)
        elif action is not None:  # ACTION_EXIT_LOW_SOLAR_DAY
            self._suppressing = False
            # Only hand the go-e PV switch back on if the ids-push method
            # is actually the one meant to own it right now - if direct
            # control is the active mode, pv_controller.py's own
            # _sync_goe_pv_switch_for_mode wants it kept off, and this
            # would otherwise fight that the moment suppression lifts.
            direct_mode_active = (
                self._pv_controller is not None
                and self._pv_controller.control_mode == PV_CONTROL_MODE_DIRECT
            )
            if self.enabled and not direct_mode_active:
                await self._set_goe_pv_switch(True)
        if action is not None and self._tesla_controller is not None:
            # Let the Tesla controller's own (suppression-aware) evaluate()
            # immediately reflect the new suppression state, rather than
            # waiting for its next sensor change.
            await self._tesla_controller.async_evaluate()
        if action is not None and self._pv_direct_controller is not None:
            # Same idea for direct control - its own re-evaluation would
            # otherwise only happen on its next sensor event or (up to
            # PV_DIRECT_REASSERT_INTERVAL_SECONDS later) its own timer.
            await self._pv_direct_controller.async_evaluate()

    async def _reconcile(self) -> None:
        """Brings both cars in line with the current situation - see the
        module docstring."""
        self._command_failed = False
        if self.enabled and self._today_low_solar and self._was_cheap:
            window = self._window_edge_input(entering=True, leaving=False)
            if window.car_connected is None and self._car_connected_entity:
                # Sensor dropout: keep an already forced charge going, but
                # don't start one - and don't hold up the other car.
                window.car_connected = self._zoe_applied != FORCE_NEUTRAL
            target = decide_window_edge(window)
            if target.zoe_should_charge:
                force = FORCE_ON
            elif window.car_connected:
                # Paused in favour of the other car: must actually stop.
                force = FORCE_OFF
            else:
                force = FORCE_NEUTRAL
            # Stop one car before starting the other.
            if not target.tesla_should_charge:
                await self._apply_tesla_charging(False)
            await self._apply_zoe_force(force)
            if target.tesla_should_charge:
                await self._apply_tesla_charging(True)
        else:
            await self._apply_zoe_force(FORCE_NEUTRAL)
            await self._apply_tesla_charging(False)
        await self._async_save()

    async def _apply_zoe_force(self, force: str) -> None:
        if self._zoe_controller is not None and self._zoe_controller.force_off_active:
            # The charge limit has priority and owns frc while it holds the
            # car stopped. Once it lets go, async_frc_overridden() brings us
            # back here.
            self._zoe_applied = FORCE_NEUTRAL
            return
        if force == self._zoe_applied:
            return
        try:
            if force == FORCE_ON:
                await self._goe.force_charging_on()
            elif force == FORCE_OFF:
                await self._goe.stop_charging()
            else:
                await self._goe.release()
        except Exception as exc:  # noqa: BLE001
            _LOGGER.warning(
                "Konnte Guenstigstrom-Laden (%s) nicht umschalten: %s", self.zoe_car_label, exc
            )
            self._command_failed = True
            return
        self._zoe_applied = force
        if self._on_frc_changed:
            await self._on_frc_changed()

    async def _apply_tesla_charging(self, should_charge: bool) -> None:
        if should_charge == self._tesla_charging or self._tesla_controller is None:
            return
        if await self._tesla_controller.async_force_charge(should_charge):
            self._tesla_charging = should_charge
        else:
            self._command_failed = True

    async def _set_goe_pv_switch(self, on: bool) -> None:
        try:
            await self.hass.services.async_call(
                "switch",
                "turn_on" if on else "turn_off",
                {"entity_id": self._goe_pv_switch_entity},
                blocking=True,
            )
        except Exception as exc:  # noqa: BLE001
            _LOGGER.warning(
                "Konnte %s nicht %s: %s",
                self._goe_pv_switch_entity,
                "einschalten" if on else "ausschalten",
                exc,
            )

    async def _async_resync(self) -> None:
        """Applies today's decision and the live price/car/Powerwall state."""
        now_cheap = is_cheap_now(self._read_price_input())
        if now_cheap is not None:
            self._was_cheap = now_cheap
        await self._apply_rollover_action(
            decide_daily_rollover(
                DailyRolloverInput(
                    was_suppressing=self._suppressing, low_solar_today=self._today_low_solar
                )
            )
        )
        if self._was_cheap is None:
            # Price not known yet (still starting up) - a charge that was
            # being forced before the restart simply continues until it is.
            await self._async_save()
            return
        await self._reconcile()

    def _refresh_status(self) -> None:
        self.status_text = status_text(
            enabled=self.enabled,
            forecast_kwh=self._today_forecast_kwh,
            threshold_kwh=self.forecast_threshold,
            low_solar_today=self._today_low_solar,
            cheap_now=bool(self._was_cheap),
            car_connected=self._read_car_connected(),
            tesla_configured=self._tesla_configured(),
            zoe_charging=self._zoe_charging,
            tesla_charging=bool(self._tesla_charging),
            powerwall_charging=self._read_powerwall_charging(),
            zoe_car_label=self.zoe_car_label,
            tesla_car_label=self.tesla_car_label,
        )
        if self._command_failed:
            self.status_text += " - Befehl fehlgeschlagen, versuche es weiter"
        async_dispatcher_send(self.hass, self.signal)

    # --- entity-facing API ----------------------------------------------

    async def async_set_forecast_threshold(self, value: float) -> None:
        self.forecast_threshold = value
        self._refresh_status()

    async def async_set_price_threshold(self, value: float) -> None:
        self.price_threshold = value
        self._refresh_status()

    async def async_set_powerwall_charge_threshold(self, value: float) -> None:
        self.powerwall_charge_threshold = value
        self._refresh_status()

    async def async_set_car_priority(self, value: str) -> None:
        self.car_priority = value
        if self._configured:
            await self._async_handle_reconcile()
        else:
            self._refresh_status()

    async def async_set_enabled(self, value: bool) -> None:
        if not self._configured:
            self.enabled = value
            self.status_text = NOT_CONFIGURED_TEXT
            async_dispatcher_send(self.hass, self.signal)
            return

        async with self._lock:
            if not value and self.enabled:
                # Hand control back immediately rather than leaving the go-e
                # mid-forced-charge or the PV switch off with nothing left to
                # ever turn it back on. The switch/suppression part only acts
                # while `self.enabled` is still true. The Tesla is not forced
                # off: its own logic takes over again.
                self._tesla_charging = False
                if self._suppressing:
                    await self._apply_rollover_action(ACTION_EXIT_LOW_SOLAR_DAY)
                self.enabled = False
                await self._reconcile()
            elif value and not self.enabled:
                self.enabled = True
                # The switch-off for the day was skipped while disabled.
                self._suppressing = False
                await self._async_resync()
            self._refresh_status()

    async def async_manual_test(self) -> None:
        """Re-samples the forecast right now (instead of waiting for the
        daily evaluation time) and re-applies the current window state -
        useful to verify the go-e/switch connections without waiting for
        the schedule."""
        if not self._configured:
            return
        async with self._lock:
            self._sample_forecast(today=True, next_day=True)
            await self._async_resync()
            self._refresh_status()
