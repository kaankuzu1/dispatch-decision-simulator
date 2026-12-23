"""Dispatch rules that can be compared on the same futures."""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass

from .model import MAX_WAIT, Operation, Plan
from .optimize import DEFAULT_MAX_EXTRA_DELAY, evaluate_waits, optimize
from .sampling import sample

NO_LIMIT = 1e6


def _everything(op: Operation) -> frozenset[str]:
    return frozenset(p.id for p in op.products)


def immediate(op: Operation) -> Plan:
    return Plan.leave_now()


def fixed_wait(op: Operation, minutes: float = 5) -> Plan:
    return Plan(minutes, _everything(op))


def wait_for_everything(op: Operation) -> Plan:
    return Plan(NO_LIMIT, _everything(op))


def buffer_based(op: Operation, margin: float = 0) -> Plan:
    """Use up the idle time expected at the hub, and no more."""
    return Plan(max(0.0, math.floor(op.hub_slack + margin)), _everything(op))


def simulated(
    op: Operation, max_risk: float = 0.05, scenarios: int = 1000, seed: int = 0,
    max_extra_delay: float = DEFAULT_MAX_EXTRA_DELAY,
) -> Plan:
    if not op.products:
        return Plan.leave_now()
    options = evaluate_waits(op, sample(op, scenarios, seed), MAX_WAIT)
    return optimize(options, max_risk, max_extra_delay).plan


@dataclass(frozen=True)
class Strategy:
    id: str
    name: str
    rule: str
    decide: Callable[..., Plan]


STRATEGIES = {
    s.id: s
    for s in (
        Strategy("immediate", "Immediate Dispatch", "Always leaves at the planned time.", immediate),
        Strategy("fixed", "Fixed Wait", "Waits up to 5 minutes for missing products.", fixed_wait),
        Strategy("everything", "Wait for Everything", "Leaves when the last product is on board.",
                 wait_for_everything),
        Strategy("buffer", "Buffer-Based", "Waits as long as the idle time expected at the hub.",
                 buffer_based),
        Strategy("simulator", "Simulator", "Simulates every wait and keeps risk under your limit.",
                 simulated),
    )
}
