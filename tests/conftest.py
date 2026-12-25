from unittest.mock import AsyncMock, patch

import pytest

GOE = "custom_components.go_e_solar_charger.goe_client.GoEClient"


@pytest.fixture(autouse=True)
def _isolated(hass_storage):
    """Keep the integration's stored state in memory (separate per test) and
    go-e's status reads off the network; tests override the latter as needed."""
    with patch(f"{GOE}.get_car_state", new=AsyncMock(return_value=None)), patch(
        f"{GOE}.get_total_power_w", new=AsyncMock(return_value=None)
    ):
        yield
