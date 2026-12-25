"""Glue between Home Assistant state and the pure logic in zoe_logic.py."""
import asyncio
import logging
from datetime import timedelta

from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.config_entries import ConfigEntry
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import async_track_state_change_event, async_track_time_interval

from .const import (
    CONF_GOE_API_KEY,
    CONF_GOE_HOST,
    CONF_ZOE_CAR_CONNECTED_ENTITY,
    CONF_ZOE_CAR_CONNECTED_ON_STATE,
    CONF_ZOE_CAR_NAME,
    CONF_ZOE_CHARGING_ENTITY,
    CONF_ZOE_CHARGING_ON_STATE,
    CONF_ZOE_DEFAULT_LIMIT,
    CONF_ZOE_SOC_ENTITY,
    DEFAULT_ZOE_CAR_CONNECTED_ON_STATE,
    DEFAULT_ZOE_CAR_NAME,
    DEFAULT_ZOE_CHARGING_ON_STATE,
    DEFAULT_ZOE_LIMIT,
    SIGNAL_ZOE_STATUS_UPDATE,
)
from .goe_client import GoEClient
from .zoe_logic import ACTION_RESET, ACTION_STOP, ChargeLimitInput, evaluate

_LOGGER = logging.getLogger(__name__)

# How often a stop/release command that did not reach go-e is retried.
RETRY_INTERVAL = timedelta(seconds=30)


class ZoeChargeLimitController:
    """One instance per config entry. Owns the current limit/enabled state
    (kept in sync with the number/switch entities), listens for changes on
    the source sensors, and talks to go-e when the decision logic says to.
    """

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        config = {**entry.data, **entry.options}
        self._soc_entity = config[CONF_ZOE_SOC_ENTITY]
        self._charging_entity = config[CONF_ZOE_CHARGING_ENTITY]
        self._charging_on_state = config.get(
            CONF_ZOE_CHARGING_ON_STATE, DEFAULT_ZOE_CHARGING_ON_STATE
        )
        self._car_connected_entity = config.get(CONF_ZOE_CAR_CONNECTED_ENTITY)
        self._car_connected_on_state = config.get(
            CONF_ZOE_CAR_CONNECTED_ON_STATE, DEFAULT_ZOE_CAR_CONNECTED_ON_STATE
        )
        # Free-text name for this car - used in its own entity names and
        # wherever the cheap-grid-charging feature refers to it by name.
        self.car_name: str = config.get(CONF_ZOE_CAR_NAME) or DEFAULT_ZOE_CAR_NAME
        self._goe = GoEClient(
            async_get_clientsession(hass),
            config[CONF_GOE_HOST],
            config.get(CONF_GOE_API_KEY, ""),
        )

        # Set from restored entity state right after platform setup, before
        # async_setup() runs its first evaluation - see __init__.py.
        self.limit: float = config.get(CONF_ZOE_DEFAULT_LIMIT, DEFAULT_ZOE_LIMIT)
        self.enabled: bool = True
        self.force_off_active: bool = False
        self.status_text: str = "Initialisiere ..."

        # True while a stop still has to be (re-)sent: the last attempt failed,
        # or another feature has just written "frc" - see async_reassert().
        self._stop_pending: bool = False
        # True after any failed command, so the retry timer has work to do.
        self._retry_needed: bool = False
        # Evaluations await go-e in the middle of a read-decide-write cycle;
        # running two at once would act on stale state.
        self._lock = asyncio.Lock()
        # Told whenever this feature has written "frc" itself (see
        # cheap_controller.py), set by __init__.py.
        self._on_frc_written = None

        self._unsub_track = None
        self._unsub_retry = None

    def set_frc_listener(self, listener) -> None:
        self._on_frc_written = listener

    @property
    def signal(self) -> str:
        return f"{SIGNAL_ZOE_STATUS_UPDATE}_{self.entry.entry_id}"

    @property
    def car_label(self) -> str:
        """Display label used for this car's own entity names and by the
        cheap-grid-charging feature when referring to it - e.g. "Zoe
        Ladelimit" if the car was named "Zoe", or "Auto Ladelimit" with the
        default name."""
        return f"{self.car_name} Ladelimit"

    async def async_setup(self) -> None:
        entities = [self._soc_entity, self._charging_entity]
        if self._car_connected_entity:
            entities.append(self._car_connected_entity)
        self._unsub_track = async_track_state_change_event(self.hass, entities, self._handle_event)
        self._unsub_retry = async_track_time_interval(
            self.hass, self._handle_retry_tick, RETRY_INTERVAL
        )
        await self.async_evaluate()

    def async_unload(self) -> None:
        if self._unsub_track:
            self._unsub_track()
            self._unsub_track = None
        if self._unsub_retry:
            self._unsub_retry()
            self._unsub_retry = None

    @callback
    def _handle_retry_tick(self, now) -> None:
        if self._retry_needed:
            self.hass.async_create_task(self.async_evaluate())

    @callback
    def _handle_event(self, event: Event) -> None:
        self.hass.async_create_task(self.async_evaluate())

    def _read_float(self, entity_id: str):
        state = self.hass.states.get(entity_id)
        if state is None or state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
            return None
        try:
            return float(state.state)
        except (TypeError, ValueError):
            return None

    def _read_bool(self, entity_id, on_state: str) -> bool:
        if not entity_id:
            return False
        state = self.hass.states.get(entity_id)
        if state is None or state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
            return False
        return state.state.strip().lower() == on_state.strip().lower()

    def _is_available(self, entity_id: str) -> bool:
        state = self.hass.states.get(entity_id)
        return state is not None and state.state not in (STATE_UNAVAILABLE, STATE_UNKNOWN)

    async def async_reassert(self) -> None:
        """Called by the other features right after they wrote "frc". If the
        limit currently holds the car stopped, that write has just undone the
        stop on go-e's side, so it must be sent again even though nothing
        changed from this feature's own point of view."""
        if self.force_off_active:
            self._stop_pending = True
        await self.async_evaluate()

    async def async_evaluate(self) -> None:
        async with self._lock:
            await self._async_evaluate_locked()

    async def _async_evaluate_locked(self) -> None:
        soc = self._read_float(self._soc_entity)
        charging = self._read_bool(self._charging_entity, self._charging_on_state)
        car_connected = (
            self._read_bool(self._car_connected_entity, self._car_connected_on_state)
            if self._car_connected_entity
            else None
        )

        if self._car_connected_entity and not self._is_available(self._car_connected_entity):
            # A sensor dropout is not "unplugged" - it must not lift an
            # active stop. Otherwise fall back to the charging sensor.
            car_connected = True if self.force_off_active else None

        result = evaluate(
            ChargeLimitInput(
                enabled=self.enabled,
                charging=charging,
                car_connected=car_connected,
                soc=soc,
                limit=self.limit,
                force_off_active=self.force_off_active,
            )
        )

        action = result.action
        if action is None and result.force_off_active and self._stop_pending:
            action = ACTION_STOP

        self._retry_needed = False
        frc_written = False
        if action == ACTION_STOP:
            try:
                await self._goe.stop_charging()
                self._stop_pending = False
                frc_written = True
            except Exception as exc:  # noqa: BLE001
                _LOGGER.warning("Konnte go-e nicht stoppen: %s", exc)
                result.status_text += " - Befehl an go-e fehlgeschlagen, versuche es weiter"
                # force_off_active stays True (the limit *is* reached, so
                # nothing else may start charging); _stop_pending is what
                # makes the next evaluation send the stop again.
                self._stop_pending = True
                self._retry_needed = True
        elif action == ACTION_RESET:
            try:
                await self._goe.release()
                frc_written = True
            except Exception as exc:  # noqa: BLE001
                _LOGGER.warning("Konnte go-e nicht freigeben: %s", exc)
                result.status_text += " - Freigabe an go-e fehlgeschlagen, versuche es weiter"
                # better to assume it's still stopped than to silently think
                # charging resumed when the command never arrived
                result.force_off_active = True
                self._retry_needed = True
        if not result.force_off_active:
            self._stop_pending = False

        self.force_off_active = result.force_off_active
        self.status_text = result.status_text
        if frc_written and self._on_frc_written is not None:
            self._on_frc_written()
        async_dispatcher_send(self.hass, self.signal)

    async def async_set_limit(self, value: float) -> None:
        self.limit = value
        await self.async_evaluate()

    async def async_set_enabled(self, value: bool) -> None:
        self.enabled = value
        await self.async_evaluate()

    async def async_manual_stop(self) -> None:
        """Immediate stop regardless of SoC - used by the "Jetzt stoppen"
        button, mainly to test the go-e connection without waiting for the
        real limit to be reached."""
        try:
            await self._goe.stop_charging()
            self.force_off_active = True
            self.status_text = "Manuell gestoppt"
        except Exception as exc:  # noqa: BLE001
            _LOGGER.warning("Manueller Stopp fehlgeschlagen: %s", exc)
            self.status_text = f"Manueller Stopp fehlgeschlagen: {exc}"
        async_dispatcher_send(self.hass, self.signal)
