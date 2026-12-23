"""Vectorised simulation: every scenario and every wait option at once.

`des.py` runs the same rules as an event-by-event SimPy model. The tests hold
the two to the same answers; this one exists because 16,000 event-by-event runs
are too slow to do while an operator is waiting.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

from .model import Operation, Plan
from .sampling import Futures

EPS = 1e-9


@dataclass(frozen=True)
class Outcome:
    """Results per scenario and plan. Plan 0 is the baseline."""

    departure: np.ndarray  # (scenario, plan)
    completed: np.ndarray  # (scenario, plan) missing orders completed
    missed_pursued: np.ndarray  # (scenario, plan) bool, held but a pursued product still missed
    late: np.ndarray  # (scenario, plan) customers delivered after their window
    newly_late: np.ndarray  # (scenario, plan) late here, on time in the baseline
    extra_delay: np.ndarray  # (scenario, plan) added customer-minutes past the window
    delivered: np.ndarray | None  # (scenario, van, stop, plan)

    @property
    def held(self) -> np.ndarray:
        return self.departure - self.departure[:, :1]


@dataclass(frozen=True)
class Counterfactual:
    newly_late: int
    already_late: int
    already_late_extra: tuple[float, ...]
    extra_delay: float


def compare(deadline: Sequence[float], now: Sequence[float], wait: Sequence[float]) -> Counterfactual:
    """What waiting did to customers, given delivery times in both worlds."""
    end, a, b = (np.asarray(x, dtype=float) for x in (deadline, now, wait))
    late_a, late_b = a > end + EPS, b > end + EPS
    extra = np.maximum(b - end, 0) - np.maximum(a - end, 0)
    return Counterfactual(
        newly_late=int((late_b & ~late_a).sum()),
        already_late=int(late_a.sum()),
        already_late_extra=tuple(float(x) for x in extra[late_a]),
        extra_delay=float(extra.sum()),
    )


def loaded_times(op: Operation, futures: Futures) -> np.ndarray:
    """When each missing product is on the truck, given a limited number of pickers."""
    count, products = futures.prep.shape
    loaded = np.empty((count, products))
    free = np.zeros((count, max(1, op.warehouse.pickers)))
    rows = np.arange(count)
    for i in range(products):
        picker = free.argmin(axis=1)
        done = free[rows, picker] + futures.prep[:, i]
        free[rows, picker] = done
        loaded[:, i] = done + op.warehouse.load_minutes
    return loaded


def departures(op: Operation, futures: Futures, plans: Sequence[Plan], loaded: np.ndarray) -> np.ndarray:
    out = np.empty((futures.count, len(plans)))
    earliest = np.maximum(futures.truck_ready, 0.0)
    for w, plan in enumerate(plans):
        wanted = [i for i, p in enumerate(op.products) if p.id in plan.pursue]
        if wanted:
            out[:, w] = np.maximum(earliest, np.minimum(plan.cap, loaded[:, wanted].max(axis=1)))
        else:
            out[:, w] = earliest
    return out


def simulate(
    op: Operation, futures: Futures, plans: Sequence[Plan], keep_deliveries: bool = False
) -> Outcome:
    loaded = loaded_times(op, futures)
    departure = departures(op, futures, plans, loaded)
    count, width = departure.shape

    completed = np.zeros((count, width))
    for order in op.missing_orders:
        cols = [i for i, p in enumerate(op.products) if p.order_id == order]
        completed += loaded[:, cols].max(axis=1)[:, None] <= departure + EPS

    missed = np.zeros((count, width), dtype=bool)
    for w, plan in enumerate(plans):
        cols = [i for i, p in enumerate(op.products) if p.id in plan.pursue]
        if cols:
            held = departure[:, w] > departure[:, 0] + EPS
            missed[:, w] = held & (loaded[:, cols] > departure[:, w, None] + EPS).any(axis=1)

    # Hub: vans leave on schedule unless the truck's crates are not unloaded yet.
    unloaded = departure + (futures.trip + futures.traffic + futures.unload)[:, None]
    vans, stops = len(op.vans), max(len(v.stops) for v in op.vans)
    planned = np.array([v.planned_departure for v in op.vans])
    clock = np.maximum(planned[None, :, None], unloaded[:, None, :] + op.hub.van_load_minutes)
    slowdown = (1 + op.traffic.van_slowdown_per_minute * futures.traffic)[:, None]

    late = np.zeros((count, width))
    newly = np.zeros((count, width))
    extra = np.zeros((count, width))
    delivered = np.full((count, vans, stops, width), np.nan) if keep_deliveries else None

    previous = list(range(vans))
    for k in range(stops):
        active = [v for v, van in enumerate(op.vans) if len(van.stops) > k]
        here = [op.vans[v].stops[k] for v in active]
        if len(active) < clock.shape[1]:
            clock = clock[:, [previous.index(v) for v in active]]
        previous = active
        travel = np.array([c.travel for c in here])
        start = np.array([c.window_start for c in here])[None, :, None]
        end = np.array([c.window_end for c in here])[None, :, None]
        base = (travel * futures.leg[:, active, k] * slowdown)[:, :, None]
        clock = clock + base * op.traffic.rush(op.clock_start + clock)
        clock = np.maximum(clock, start) + futures.service[:, active, k][:, :, None]

        lateness = np.maximum(clock - end, 0.0)
        is_late = lateness > EPS
        late += is_late.sum(axis=1)
        newly += (is_late & ~is_late[:, :, :1]).sum(axis=1)
        extra += (lateness - lateness[:, :, :1]).sum(axis=1)
        if delivered is not None:
            delivered[:, active, k] = clock

    return Outcome(departure, completed, missed, late, newly, extra, delivered)
