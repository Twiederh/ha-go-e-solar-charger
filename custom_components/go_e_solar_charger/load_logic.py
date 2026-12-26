"""Lastverteilung zwischen go-e und einer zweiten Wallbox (Tesla). Reine
Rechnung ohne Home Assistant.

Uebernommen aus der Automation "Power Sharing": Laedt nur ein Auto, bekommt es
den vollen Strom. Laden beide, bekommt jedes seinen festen Anteil (10 A + 8 A,
zusammen gut 12 kW). Reicht der PV-Ueberschuss fuer mehr, steigen beide im
selben Verhaeltnis. Ist der Hausanschluss eingetragen, begrenzt er alles.

Kein Ersatz fuer Sicherungen oder ein zugelassenes Lastmanagement: Die Werte
kommen nur etwa alle 10 s, und ein Befehl an die Wallbox kann verloren gehen.
Die Summe der Wallboxen muss auch ohne diese Regelung abgesichert sein.
"""
import math
from dataclasses import dataclass
from typing import Optional

from .pv_logic import surplus_w

VOLTAGE_V = 230
THREE_PHASE_W = 3 * VOLTAGE_V
MAX_AGE_S = 60
MIN_AMP = 6
MAX_AMP = 16
# Abstand zur Sicherung, zusaetzlich zur einstellbaren Phasenreserve.
RESERVE_AMP = 2


@dataclass
class ShareInput:
    grid_w: Optional[float]  # negativ = Einspeisung
    battery_w: Optional[float]  # positiv = Entladung
    age_s: Optional[float]  # Alter des aeltesten Messwerts
    goe_w: float
    other_w: float
    goe_charging: bool
    other_charging: bool
    # False: nur mitgezaehlt, ihr Strom laesst sich nicht vorgeben.
    other_controllable: bool = True
    # Auto an der go-e angesteckt, koennte also jederzeit anfangen.
    goe_connected: bool = True
    goe_share_amp: int = 10
    other_share_amp: int = 8
    goe_min_amp: int = MIN_AMP
    limit_amp: float = 0  # Hausanschluss je Phase, 0 = nicht eingetragen
    # Die Messung kennt nur die Summe. Zuschlag dafuer, dass eine Phase
    # staerker belastet sein kann als der Durchschnitt.
    phase_margin_amp: float = 10


@dataclass
class ShareResult:
    goe_amp: int  # 0 = anhalten
    other_amp: Optional[int]  # None = nicht vorgeben
    reason: str


def share(state: ShareInput) -> ShareResult:
    fresh = (
        state.grid_w is not None
        and state.battery_w is not None
        and state.age_s is not None
        and state.age_s <= MAX_AGE_S
    )
    connection = None
    if state.limit_amp:
        if not fresh:
            # Ohne frische Messung kennt niemand die Last des Hauses.
            return ShareResult(0, None, "keine frischen Messwerte der Netzleistung")
        own_w = state.goe_w + (state.other_w if state.other_controllable else 0)
        house_amp = (state.grid_w - own_w) / THREE_PHASE_W
        connection = math.floor(
            state.limit_amp - RESERVE_AMP - state.phase_margin_amp - house_amp
        )

    if not state.other_charging:
        amp = MAX_AMP if connection is None else min(MAX_AMP, connection)
        if amp < state.goe_min_amp:
            return ShareResult(0, None, "Hausanschluss ausgelastet")
        return ShareResult(
            amp,
            None,
            "Hausanschluss begrenzt"
            if amp < MAX_AMP
            else "laedt allein" if state.goe_charging else "kein Auto laedt",
        )

    base = state.goe_share_amp + state.other_share_amp
    budget = base
    reason = "beide laden, feste Anteile"
    if fresh:
        surplus = surplus_w(state.grid_w, state.battery_w, state.goe_w + state.other_w)
        by_pv = min(2 * MAX_AMP, math.floor(surplus / THREE_PHASE_W))
        if by_pv > base:
            budget, reason = by_pv, "beide laden, mehr dank PV"
    if connection is not None and state.other_controllable and connection < budget:
        budget, reason = connection, "beide laden, Hausanschluss begrenzt"

    other = min(MAX_AMP, budget * state.other_share_amp // base)
    goe = min(MAX_AMP, budget - other)
    other = min(MAX_AMP, budget - goe)

    if not state.other_controllable:
        if connection is not None and connection < goe:
            goe, reason = connection, "Hausanschluss begrenzt"
        if goe < state.goe_min_amp:
            return ShareResult(0, None, "Hausanschluss ausgelastet")
        return ShareResult(goe, None, reason)

    if not state.goe_charging:
        # Die go-e darf schon mit ihrem Anteil anfangen, der Tesla behaelt
        # solange den vollen Strom - ausser der Hausanschluss gibt ihn nicht her.
        alone = None
        if connection is not None and connection < MAX_AMP:
            alone = max(MIN_AMP, connection)
        if goe < state.goe_min_amp or other < MIN_AMP:
            return ShareResult(0, alone, "reicht nicht fuer beide Autos")
        if connection is not None and state.goe_connected and connection - goe < MAX_AMP:
            # Den Platz schon freihalten, sonst laege die Summe zu hoch, bis
            # der Start der go-e gemessen ist.
            alone = connection - goe
        return ShareResult(goe, alone, "Tesla laedt, Anteil fuer die go-e frei")

    if goe < state.goe_min_amp or other < MIN_AMP:
        # Reicht nicht fuer beide. Die andere Wallbox laesst sich hier nur
        # drosseln, nicht anhalten - also weicht die go-e.
        return ShareResult(
            0, max(MIN_AMP, min(MAX_AMP, budget)), "reicht nicht fuer beide Autos"
        )
    return ShareResult(goe, other, reason)
