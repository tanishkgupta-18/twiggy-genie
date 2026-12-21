from datetime import UTC, datetime, time

import pytest
from pydantic import ValidationError

from app.commerce_policy import DeliveryPolicy, Location, haversine_km, restaurant_open
from app.config import Settings
from app.models import Restaurant


@pytest.mark.parametrize(
    ("starts", "ends", "at", "seeded", "expected"),
    [
        (10, 23, time(9, 59), True, False),
        (10, 23, time(10), True, True),
        (10, 23, time(22, 59), True, True),
        (10, 23, time(23), True, False),
        (18, 2, time(17, 59), True, False),
        (18, 2, time(18), True, True),
        (18, 2, time(0), True, True),
        (18, 2, time(1, 59), True, True),
        (18, 2, time(2), True, False),
        (18, 2, time(20), False, False),
    ],
)
def test_opening_boundaries(
    starts: int,
    ends: int,
    at: time,
    seeded: bool,
    expected: bool,
) -> None:
    restaurant = Restaurant(opens_at=time(starts), closes_at=time(ends), is_open=seeded)
    assert restaurant_open(restaurant, at) is expected


def test_live_ist_and_explicit_simulation_use_independent_clocks() -> None:
    def clock() -> datetime:
        return datetime(2026, 1, 1, 4, 30, tzinfo=UTC)

    live = Settings(catalog_service_clock="live", catalog_simulated_local_time=time(20))
    simulated = Settings(catalog_service_clock="simulation", catalog_simulated_local_time=time(20))
    assert DeliveryPolicy(live, clock).local_time() == time(10)
    assert DeliveryPolicy(simulated, clock).local_time() == time(20)
    with pytest.raises(ValidationError, match="required in simulation mode"):
        Settings(catalog_service_clock="simulation", catalog_simulated_local_time=None)


def test_haversine_rounds_travel_up_and_honors_floor_and_speed() -> None:
    restaurant = Restaurant(lat=0.0, lng=0.0)
    destination = Location(0.01, 0.0, True)
    assert haversine_km(0.0, 0.0, 0.0, 1.0) == pytest.approx(111.194927, abs=0.00001)
    policy = DeliveryPolicy(Settings(delivery_speed_kmh=20, min_travel_minutes=1))
    assert policy.travel(restaurant, destination).minutes == 4
    assert policy.travel(restaurant, Location(0.0, 0.0, False)).minutes == 1
    faster = DeliveryPolicy(Settings(delivery_speed_kmh=60, min_travel_minutes=3))
    assert faster.travel(restaurant, destination).minutes == 3
    assert faster.travel(restaurant, destination).approximate_location
