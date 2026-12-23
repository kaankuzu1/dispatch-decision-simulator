"""Turn simulated futures into a recommendation."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

from .engine import EPS, Outcome, loaded_times, simulate
from .model import MAX_WAIT, Operation, Plan
from .sampling import Futures

# A product is worth holding the truck for at a given limit only if it makes
# that limit in at least this share of the futures.
WORTH_WAITING_FOR = 0.10
# Two options closer than this many completed orders count as equal; take the shorter.
SAME_COMPLETION = 0.02
# Added customer-minutes past the window that are acceptable on average.
DEFAULT_MAX_EXTRA_DELAY = 10.0


@dataclass(frozen=True)
class Option:
    wait: int
    pursue: tuple[str, ...]
    expected_completed: float
    completed_quantiles: tuple[float, float]  # 10th and 90th percentile
    risk: float  # P(at least one additional late delivery)
    risk_low: float
    risk_high: float
    expected_newly_late: float
    expected_extra_delay: float
    p95_extra_delay: float
    failed_waiting: float  # held, and a product it held for still missed
    expected_hold: float

    @property
    def plan(self) -> Plan:
        return Plan(self.wait, frozenset(self.pursue))


@dataclass(frozen=True)
class Recommendation:
    option: Option
    action: str
    reason: str
    stopped_by: str  # "risk", "delay", "no_gain", "nothing_missing" or "window"


def wilson(share: float, n: int, z: float = 1.96) -> tuple[float, float]:
    centre = share + z * z / (2 * n)
    spread = z * math.sqrt(share * (1 - share) / n + z * z / (4 * n * n))
    return max(0.0, (centre - spread) / (1 + z * z / n)), min(1.0, (centre + spread) / (1 + z * z / n))


def wait_plans(op: Operation, futures: Futures, max_wait: int = MAX_WAIT) -> list[Plan]:
    loaded = loaded_times(op, futures)
    plans = []
    for wait in range(max_wait + 1):
        makes_it = (loaded <= wait + EPS).mean(axis=0)
        plans.append(Plan(wait, frozenset(
            p.id for p, share in zip(op.products, makes_it) if share >= WORTH_WAITING_FOR
        )))
    return plans


def summarise(op: Operation, plans: Sequence[Plan], out: Outcome) -> list[Option]:
    n = len(out.departure)
    options = []
    for w, plan in enumerate(plans):
        risk = float((out.newly_late[:, w] > 0).mean())
        low, high = wilson(risk, n)
        done = out.completed[:, w]
        options.append(Option(
            wait=int(plan.cap),
            pursue=tuple(p.id for p in op.products if p.id in plan.pursue),
            expected_completed=float(done.mean()),
            completed_quantiles=(float(np.quantile(done, 0.1)), float(np.quantile(done, 0.9))),
            risk=risk, risk_low=low, risk_high=high,
            expected_newly_late=float(out.newly_late[:, w].mean()),
            expected_extra_delay=float(out.extra_delay[:, w].mean()),
            p95_extra_delay=float(np.quantile(out.extra_delay[:, w], 0.95)),
            failed_waiting=float(out.missed_pursued[:, w].mean()),
            expected_hold=float(out.held[:, w].mean()),
        ))
    return options


def evaluate_waits(op: Operation, futures: Futures, max_wait: int = MAX_WAIT) -> list[Option]:
    plans = wait_plans(op, futures, max_wait)
    return summarise(op, plans, simulate(op, futures, plans))


def optimize(
    options: Sequence[Option], max_risk: float = 0.05, max_extra_delay: float = DEFAULT_MAX_EXTRA_DELAY
) -> Option:
    """Most orders completed within the limits; the shortest wait among equals.

    Leaving now is the baseline, adds nothing by definition, and is always allowed.
    """
    allowed = [
        o for o in options
        if o.wait == 0 or (o.risk <= max_risk + EPS and o.expected_extra_delay <= max_extra_delay + EPS)
    ]
    best = max(o.expected_completed for o in allowed)
    return min((o for o in allowed if o.expected_completed >= best - SAME_COMPLETION), key=lambda o: o.wait)


def _join(names: Sequence[str]) -> str:
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


def _percent(share: float) -> str:
    if 0 < share < 0.001:
        return "less than 0.1%"
    return f"{round(share * 100, 1 if share < 0.1 else 0):g}%"


def recommend(
    op: Operation, options: Sequence[Option], max_risk: float = 0.05,
    max_extra_delay: float = DEFAULT_MAX_EXTRA_DELAY,
) -> Recommendation:
    chosen = optimize(options, max_risk, max_extra_delay)
    names = {p.id: p.name.lower() for p in op.products}
    if not op.products:
        return Recommendation(
            chosen, "Dispatch now", "Every order on this truck is complete.", "nothing_missing"
        )

    gain = [o for o in options if o.expected_completed > chosen.expected_completed + SAME_COMPLETION]
    blocked = next((o for o in gain if o.risk > max_risk + EPS), None)
    slow = next((o for o in gain if o.expected_extra_delay > max_extra_delay + EPS), None)
    if blocked:
        stopped_by = "risk"
        limit = (
            f"The next wait that completes more is {blocked.wait} minutes, and it raises the risk to "
            f"{_percent(blocked.risk)}, above your {_percent(max_risk)} limit."
        )
    elif slow:
        stopped_by = "delay"
        limit = (
            f"The next wait that completes more is {slow.wait} minutes, and it adds "
            f"{slow.expected_extra_delay:.0f} customer-minutes of delay on average, above your limit of "
            f"{max_extra_delay:g}."
        )
    elif chosen.expected_completed < len(op.missing_orders) - SAME_COMPLETION and chosen.wait == options[-1].wait:
        stopped_by, limit = "window", f"{options[-1].wait} minutes is the longest wait considered."
    elif options[-1].expected_completed <= SAME_COMPLETION:
        stopped_by = "no_gain"
        limit = f"No missing product is likely to be on board within {options[-1].wait} minutes."
    else:
        stopped_by, limit = "no_gain", "Waiting longer completes almost nothing more."

    if chosen.wait == 0:
        return Recommendation(chosen, "Dispatch now", limit, stopped_by)
    minutes = "minute" if chosen.wait == 1 else "minutes"
    pursued = [names[i] for i in chosen.pursue]
    early = (
        f"Dispatch as soon as {pursued[0]} is on board." if len(pursued) == 1
        else f"Dispatch earlier if {_join(pursued)} are {'both' if len(pursued) == 2 else 'all'} on board."
    )
    reason = (
        f"On average {chosen.expected_completed:.1f} of {len(op.missing_orders)} incomplete orders get "
        f"completed. The estimated probability of causing at least one additional late delivery is "
        f"{_percent(chosen.risk)}. {early} {limit}"
    )
    return Recommendation(chosen, f"Wait up to {chosen.wait} {minutes}", reason, stopped_by)
