"""Anteile wie in der Automation "Power Sharing", mehr bei PV, Hausanschluss."""
import pytest

from custom_components.go_e_solar_charger.load_logic import ShareInput, share

A = 690  # W je Ampere auf drei Phasen


def _run(**kw):
    base = dict(grid_w=0.0, battery_w=0.0, age_s=5, goe_w=10 * A, other_w=8 * A,
                goe_charging=True, other_charging=True)
    base.update(kw)
    if "grid_w" not in kw:
        base["grid_w"] = base["goe_w"] + base["other_w"]  # alles aus dem Netz
    r = share(ShareInput(**base))
    return r.goe_amp, r.other_amp


def test_alone_gets_full_current():
    assert _run(other_charging=False, other_w=0) == (16, None)


def test_both_get_their_fixed_shares():
    assert _run() == (10, 8)
    # Auch ohne Messwerte: Die Anteile brauchen keine.
    assert _run(grid_w=None, age_s=None) == (10, 8)


@pytest.mark.parametrize("surplus_amp, expected", [
    (17, (10, 8)), (20, (12, 8)), (25, (14, 11)), (32, (16, 16)), (60, (16, 16))])
def test_more_when_pv_covers_it(surplus_amp, expected):
    result = _run(grid_w=(18 - surplus_amp) * A)
    assert result == expected
    assert sum(result) <= max(18, surplus_amp)


def test_battery_discharge_is_not_pv():
    assert _run(grid_w=0, battery_w=10 * A) == (10, 8)


def test_stale_values_do_not_raise():
    assert _run(grid_w=-20 * A, age_s=61) == (10, 8)


def test_go_e_starts_with_its_share_while_tesla_keeps_full_current():
    assert _run(goe_w=0, other_w=16 * A, goe_charging=False) == (10, None)


def test_connection_is_never_exceeded():
    for house in range(0, 60, 3):
        for goe_w, other_w in ((10, 8), (16, 16), (0, 16)):
            goe, other = _run(goe_w=goe_w * A, other_w=other_w * A, goe_charging=goe_w > 0,
                              grid_w=(house + goe_w + other_w) * A, limit_amp=50,
                              phase_margin_amp=10)
            free = 50 - 2 - 10 - house
            if goe:
                assert goe + (16 if other is None else other) <= free
            assert (16 if other is None else other) <= max(6, free)


def test_empty_go_e_reserves_nothing():
    kw = dict(goe_w=0, other_w=16 * A, goe_charging=False, limit_amp=35, grid_w=16 * A)
    assert _run(**kw) == (10, 13)
    assert _run(goe_connected=False, **kw) == (10, None)


def test_connection_without_fresh_values_stops_the_go_e():
    assert _run(limit_amp=50, age_s=61)[0] == 0
    assert _run(limit_amp=50, other_charging=False, grid_w=None)[0] == 0


def test_go_e_yields_below_its_minimum():
    assert _run(goe_min_amp=12) == (0, 16)


def test_uncontrollable_other_wallbox():
    assert _run(other_controllable=False) == (10, None)
