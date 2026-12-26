"""Load balancing between the go-e and a second wallbox (Tesla), modelled on
the "Power Sharing" automation - the rules themselves are in load_logic.py.

For the go-e this controller decides only how much is *allowed*. What it
should do otherwise stays with the other features; their commands pass through
the LoadGate in goe_client.py, which remembers them and holds back the excess.

The other car's current is set through a number entity. Like in the
automation, it is only ever lowered to its share and only raised again from a
value that was set here - a current chosen by the driver stays untouched.

The limit is a comfort function, not a protective device: values arrive only
every ~10 s, commands can fail, and nothing is limited while Home Assistant
is down.
"""
import asyncio
import logging
import time
from datetime import timedelta
from typing import Optional

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import async_track_state_change_event, async_track_time_interval
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import (
    CONF_GOE_API_KEY,
    CONF_GOE_HOST,
    CONF_LOAD_OTHER_AMP_ENTITY,
    CONF_LOAD_OTHER_POWER_ENTITIES,
    CONF_PV_BATTERY_ENTITY,
    CONF_PV_GRID_ENTITY,
    DEFAULT_LOAD_GOE_SHARE_AMP,
    DEFAULT_LOAD_LIMIT_AMP,
    DEFAULT_LOAD_OTHER_SHARE_AMP,
    DEFAULT_LOAD_PHASE_MARGIN_AMP,
    DOMAIN,
    FRC_NEUTRAL,
    FRC_OFF,
    LOAD_CHARGING_W,
    LOAD_INTERVAL_SECONDS,
    LOAD_OVERDRAW_SECONDS,
    LOAD_RAISE_DELAY_SECONDS,
    LOAD_REFRESH_SECONDS,
    LOAD_RESEND_SECONDS,
    LOAD_RESUME_DELAY_SECONDS,
    SIGNAL_LOAD_STATUS_UPDATE,
)
from .goe_client import GoEClient, LoadGate
from .load_logic import MAX_AGE_S, MAX_AMP, MIN_AMP, ShareInput, share

_LOGGER = logging.getLogger(__name__)

_GATE_FIELDS = ("cap", "want_frc", "want_amp", "sent_frc", "sent_amp")
_NOT_AVAILABLE = (STATE_UNAVAILABLE, STATE_UNKNOWN)


def _store(hass: HomeAssistant, entry_id: str) -> Store:
    return Store(hass, 1, f"{DOMAIN}.{entry_id}.load")


def _client(hass: HomeAssistant, entry: ConfigEntry, gate: LoadGate) -> GoEClient:
    config = {**entry.data, **entry.options}
    client = GoEClient(
        async_get_clientsession(hass), config[CONF_GOE_HOST], config.get(CONF_GOE_API_KEY, "")
    )
    client.gate = gate
    return client


async def async_release_on_remove(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """A removed integration must not leave the charger blocked or throttled."""
    store = _store(hass, entry.entry_id)
    data = await store.async_load()
    if data and data.get("cap") is not None:
        gate = LoadGate()
        gate.want_frc, gate.want_amp = data.get("want_frc"), data.get("want_amp")
        try:
            await _client(hass, entry, gate).apply_gate(None, None)
        except Exception as exc:  # noqa: BLE001
            _LOGGER.warning("Konnte go-e beim Entfernen nicht freigeben: %s", exc)
    await store.async_remove()


class LoadController:
    """One instance per config entry."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        config = {**entry.data, **entry.options}
        self._grid_entity = config[CONF_PV_GRID_ENTITY]
        self._battery_entity = config[CONF_PV_BATTERY_ENTITY]
        self._other_entities = config.get(CONF_LOAD_OTHER_POWER_ENTITIES) or []
        self._other_amp_entity = config.get(CONF_LOAD_OTHER_AMP_ENTITY)
        self.gate = LoadGate()
        self._goe = _client(hass, entry, self.gate)
        self._store = _store(hass, entry.entry_id)

        # Set from restored entity state before async_setup().
        self.enabled: bool = False
        self.limit_amp: float = DEFAULT_LOAD_LIMIT_AMP
        self.phase_margin_amp: float = DEFAULT_LOAD_PHASE_MARGIN_AMP
        self.goe_share_amp: float = DEFAULT_LOAD_GOE_SHARE_AMP
        self.other_share_amp: float = DEFAULT_LOAD_OTHER_SHARE_AMP
        self.status_text: str = "Deaktiviert"
        self.last_values: dict = {}

        # Currents set for the other car, latest last; empty = not touched.
        self._other_sent: list[int] = []
        self._other_changed_at: Optional[float] = None
        self._saved: Optional[dict] = None
        self._changed_at: Optional[float] = None
        self._missing_since: Optional[float] = None
        self._overdraw_since: Optional[float] = None
        self._waiting_text = ""
        self._shown: Optional[tuple] = None
        self._shown_at: float = 0
        self._lock = asyncio.Lock()
        self._unsub: list = []

    @property
    def signal(self) -> str:
        return f"{SIGNAL_LOAD_STATUS_UPDATE}_{self.entry.entry_id}"

    async def async_load(self) -> None:
        data = await self._store.async_load() or {}
        for key in _GATE_FIELDS:
            setattr(self.gate, key, data.get(key))
        self._other_sent = data.get("other_sent") or []
        self._saved = data or None

    async def async_setup(self) -> None:
        self._unsub = [
            async_track_state_change_event(
                self.hass,
                [self._grid_entity, self._battery_entity, *self._other_entities],
                self._handle_event,
            ),
            async_track_time_interval(
                self.hass, self._handle_event, timedelta(seconds=LOAD_INTERVAL_SECONDS)
            ),
        ]
        await self.async_evaluate()

    def async_unload(self) -> None:
        while self._unsub:
            self._unsub.pop()()

    @callback
    def _handle_event(self, _event: Event) -> None:
        # The next tick is at most 10 s away - don't pile up requests.
        if not self._lock.locked():
            self.hass.async_create_task(self.async_evaluate())

    async def async_set_enabled(self, value: bool) -> None:
        self.enabled = value
        await self.async_evaluate()

    # --- inputs -----------------------------------------------------------

    def _read_w(self, entity_id: str) -> Optional[float]:
        state = self.hass.states.get(entity_id)
        if state is None or state.state in _NOT_AVAILABLE:
            return None
        try:
            value = float(state.state)
        except ValueError:
            return None
        return value * 1000 if state.attributes.get("unit_of_measurement") == "kW" else value

    def _age_s(self) -> Optional[float]:
        states = [self.hass.states.get(e) for e in (self._grid_entity, self._battery_entity)]
        if None in states:
            return None
        oldest = min(state.last_reported for state in states)
        return (dt_util.utcnow() - oldest).total_seconds()

    # --- evaluation -------------------------------------------------------

    async def async_evaluate(self) -> None:
        async with self._lock:
            try:
                text = await self._evaluate()
            except Exception as exc:  # noqa: BLE001
                _LOGGER.debug("Lastverteilung fehlgeschlagen: %s", exc)
                text = "Befehl oder Abfrage fehlgeschlagen, versuche es weiter"
            await self._async_save()
            self.status_text = text
            decision = (text, self.gate.cap, tuple(self._other_sent))
            now = time.monotonic()
            if decision == self._shown and now - self._shown_at < LOAD_REFRESH_SECONDS:
                return
            self._shown, self._shown_at = decision, now
            async_dispatcher_send(self.hass, self.signal)

    async def _async_save(self) -> None:
        data = {key: getattr(self.gate, key) for key in _GATE_FIELDS}
        data["other_sent"] = list(self._other_sent)
        if self.gate.cap is None and not self._other_sent:
            if self._saved is not None:
                await self._store.async_remove()
                self._saved = None
        elif data != self._saved:
            await self._store.async_save(data)
            self._saved = data

    async def _evaluate(self) -> str:
        gate = self.gate
        if not self.enabled:
            await self._apply_other(None)
        if not self.enabled and gate.cap is None:
            self.last_values = {}
            return "Deaktiviert"

        version = gate.version
        status = await self._goe.get_load_status()
        frc, amp = status.get("frc"), status.get("amp")
        if gate.version == version:
            # Changed by the app or another integration: that is the new wish.
            if gate.want_frc is None or (frc is not None and frc != gate.sent_frc):
                gate.want_frc = FRC_NEUTRAL if frc is None else frc
                gate.sent_frc = frc
            if gate.want_amp is None or (amp is not None and amp != gate.sent_amp):
                gate.want_amp = gate.sent_amp = amp

        if not self.enabled:
            gate.cap = None
            try:
                await self._goe.apply_gate(frc, amp)
            except Exception:
                gate.cap = 0 if frc == FRC_OFF else MAX_AMP  # try again next time
                raise
            self.last_values = {}
            self._changed_at = self._overdraw_since = None
            return "Deaktiviert"

        minimum = max(MIN_AMP, int(status.get("mca") or 0))
        result = self._share(status, minimum)
        if result is None:
            return self._waiting_text
        goe_amp, other_amp, reason = result
        # Lower before raising, so that the sum never overshoots on purpose.
        self._update_cap(goe_amp)
        await self._goe.apply_gate(frc, amp)
        await self._apply_other(other_amp)

        self.last_values["grenze_go_e_a"] = gate.cap
        other_set = self._other_sent[-1] if self._other_sent else None
        self.last_values["vorgabe_andere_a"] = other_set
        if gate.cap == 0:
            if goe_amp:
                reason = "wieder genug frei, wartet kurz"
            return f"go-e angehalten: {reason}"
        text = f"go-e bis {gate.cap} A"
        if other_amp is not None and other_set is not None:
            text += f", Tesla {other_set} A"
        text += f" ({reason})"
        if gate.want_frc == FRC_OFF:
            text += " - go-e steht auf Laden aus"
        return text

    def _share(self, status: dict, minimum: int):
        """(go-e Amps, other Amps, reason), or None to leave all as it is."""
        now = time.monotonic()
        nrg = status.get("nrg") or []
        try:
            goe_w = max(0.0, float(nrg[11]))
            phase_amp = max(float(v) for v in nrg[4:7])
        except (IndexError, TypeError, ValueError):
            self._waiting_text = "Ladeleistung der go-e nicht lesbar"
            return None

        grid_w, battery_w = self._read_w(self._grid_entity), self._read_w(self._battery_entity)
        others = [w for w in map(self._read_w, self._other_entities) if w is not None]
        other_w = sum(others)
        age_s = self._age_s()
        self.last_values = {
            "netz_w": grid_w,
            "akku_w": battery_w,
            "alter_messwerte_s": None if age_s is None else round(age_s),
            "go_e_w": goe_w,
            "andere_wallboxen_w": other_w,
        }

        if self.limit_amp and (grid_w is None or battery_w is None):
            # Usual right after a restart: wait before stopping a charge.
            if self._missing_since is None:
                self._missing_since = now
            if now - self._missing_since < MAX_AGE_S:
                self._waiting_text = "Wartet auf Messwerte"
                return None
        else:
            self._missing_since = None

        result = share(
            ShareInput(
                grid_w=grid_w,
                battery_w=battery_w,
                age_s=age_s,
                goe_w=goe_w,
                other_w=other_w,
                goe_connected=status.get("car") != 1,  # 1 = no car
                goe_charging=goe_w > LOAD_CHARGING_W,
                other_charging=any(w > LOAD_CHARGING_W for w in others),
                other_controllable=bool(self._other_amp_entity),
                goe_share_amp=int(self.goe_share_amp),
                other_share_amp=int(self.other_share_amp),
                goe_min_amp=minimum,
                limit_amp=self.limit_amp,
                phase_margin_amp=self.phase_margin_amp,
            )
        )
        goe_amp, other_amp, reason = result.goe_amp, result.other_amp, result.reason

        # Trust the measurement, not the command: amp may be ignored in some
        # charging mode, and then only stopping helps.
        if self.gate.cap and phase_amp > self.gate.cap + 1:
            if self._overdraw_since is None:
                self._overdraw_since = now
            if now - self._overdraw_since >= LOAD_OVERDRAW_SECONDS:
                goe_amp, reason = 0, "haelt die Stromvorgabe nicht ein"
        else:
            self._overdraw_since = None
        return goe_amp, other_amp, reason

    async def _apply_other(self, target: Optional[int]) -> None:
        """target None = back to full current."""
        sent = self._other_sent
        if not self._other_amp_entity:
            sent.clear()
            return
        if target is None and not sent:
            return
        state = self.hass.states.get(self._other_amp_entity)
        try:
            current = int(float(state.state))
        except (AttributeError, ValueError):
            return  # not reachable right now, tried again on the next tick
        wanted = MAX_AMP if target is None else target
        now = time.monotonic()
        since = float("inf") if self._other_changed_at is None else now - self._other_changed_at

        if current == wanted or not (current > wanted or current in sent):
            # Either done, or the driver chose less than the share. Forget our
            # own values only once the entity had time to show the last one.
            if target is None and since >= LOAD_RAISE_DELAY_SECONDS:
                sent.clear()
            return
        if target is not None and current < wanted and since < LOAD_RAISE_DELAY_SECONDS:
            return
        # A command can get lost, so it is repeated - but not on every tick.
        if sent and sent[-1] == wanted and since < LOAD_RESEND_SECONDS:
            return
        self._other_sent = [v for v in sent if v != wanted] + [wanted]
        self._other_changed_at = now
        await self.hass.services.async_call(
            "number",
            "set_value",
            {"entity_id": self._other_amp_entity, "value": wanted},
            blocking=True,
        )

    def _update_cap(self, allowed: int) -> None:
        gate = self.gate
        now = time.monotonic()
        since = None if self._changed_at is None else now - self._changed_at
        if gate.cap is not None and allowed > gate.cap:
            delay = LOAD_RESUME_DELAY_SECONDS if gate.cap == 0 else LOAD_RAISE_DELAY_SECONDS
            if since is None:
                # Restarted while limited: the waiting time starts now.
                self._changed_at = now
                return
            if since < delay:
                return
        if allowed == 0 or allowed != gate.cap:
            # While blocked this restarts the wait: resume only after the
            # reason has been gone for the whole delay.
            gate.cap = allowed
            self._changed_at = now
