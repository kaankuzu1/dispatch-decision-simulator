"""The things being simulated.

All times are minutes relative to the truck's planned departure, so 0 is the
planned departure and 4 is four minutes after it. `clock_start` turns them back
into a time of day.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace

import numpy as np

MAX_WAIT = 15


@dataclass(frozen=True)
class Tri:
    """A triangular distribution: lowest, most likely and highest value."""

    low: float
    mode: float
    high: float

    def __post_init__(self) -> None:
        if not self.low <= self.mode <= self.high:
            raise ValueError(f"expected low <= mode <= high, got {self.low}, {self.mode}, {self.high}")

    @property
    def mean(self) -> float:
        return (self.low + self.mode + self.high) / 3

    def scaled(self, factor: float) -> Tri:
        return Tri(self.low * factor, self.mode * factor, self.high * factor)

    def quantile(self, u: np.ndarray) -> np.ndarray:
        span = self.high - self.low
        if span <= 0:
            return np.full(np.shape(u), float(self.mode))
        cut = (self.mode - self.low) / span
        left = self.low + np.sqrt(u * span * (self.mode - self.low))
        right = self.high - np.sqrt((1 - u) * span * (self.high - self.mode))
        return np.where(u < cut, left, right)


def fixed(value: float) -> Tri:
    return Tri(value, value, value)


@dataclass(frozen=True)
class Product:
    """A product that is not on the truck yet."""

    id: str
    name: str
    order_id: str
    prep: Tri  # minutes of preparation left at the planned departure


@dataclass(frozen=True)
class Warehouse:
    pickers: int = 3  # how many missing products can be prepared at once
    load_minutes: float = 0.5  # carrying a late product onto the truck


@dataclass(frozen=True)
class Hub:
    name: str
    unload: Tri = Tri(4, 6, 9)
    van_load_minutes: float = 0.0


@dataclass(frozen=True)
class Customer:
    id: str
    order_id: str
    travel: float  # free-flow minutes from the previous stop
    window_start: float
    window_end: float
    label: str = ""
    lon: float = 0.0
    lat: float = 0.0


@dataclass(frozen=True)
class Van:
    id: str
    planned_departure: float
    stops: tuple[Customer, ...]


@dataclass(frozen=True)
class Traffic:
    """City-wide conditions shared by the truck and every van."""

    truck_delay: Tri = Tri(0, 2, 10)
    van_slowdown_per_minute: float = 0.03  # a 10 minute truck delay means 30% slower vans
    leg_noise: Tri = Tri(0.85, 1.0, 1.2)
    rush_peak: float = 17 * 60 + 30  # minutes after midnight
    rush_width: float = 50.0
    rush_height: float = 0.2

    def rush(self, clock: np.ndarray | float) -> np.ndarray | float:
        z = (clock - self.rush_peak) / self.rush_width
        return 1.0 + self.rush_height * np.exp(-z * z)


@dataclass(frozen=True)
class Operation:
    """One truck about to leave, with everything downstream of it."""

    id: str
    truck: str
    clock_start: float  # planned departure, minutes after midnight
    total_orders: int
    products: tuple[Product, ...]
    vans: tuple[Van, ...]
    hub: Hub
    trip: Tri = Tri(13, 15, 21)
    service: Tri = Tri(1, 2, 5)
    truck_ready: Tri = fixed(0.0)
    warehouse: Warehouse = field(default_factory=Warehouse)
    traffic: Traffic = field(default_factory=Traffic)
    network: str = ""

    @property
    def missing_orders(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(p.order_id for p in self.products))

    @property
    def customers(self) -> tuple[Customer, ...]:
        return tuple(c for v in self.vans for c in v.stops)

    @property
    def hub_slack(self) -> float:
        """Expected minutes between the end of unloading and the first van leaving."""
        arrive = max(0.0, self.truck_ready.mean) + self.trip.mean + self.traffic.truck_delay.mean
        ready = arrive + self.hub.unload.mean + self.hub.van_load_minutes
        return min(v.planned_departure for v in self.vans) - ready

    def with_prep_scaled(self, factor: float) -> Operation:
        return replace(
            self, products=tuple(replace(p, prep=p.prep.scaled(factor)) for p in self.products)
        )


@dataclass(frozen=True)
class Plan:
    """Hold the truck until every pursued product is loaded, but never past `cap`."""

    cap: float
    pursue: frozenset[str]

    @staticmethod
    def leave_now() -> Plan:
        return Plan(0.0, frozenset())
