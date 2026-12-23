"""What the screens ask for, without a web server or a database.

The HTTP API and the browser demo both answer from here.
"""

from __future__ import annotations

import time
from collections.abc import Sequence
from dataclasses import asdict, dataclass, replace

import numpy as np

from . import des
from .engine import loaded_times, simulate
from .experiments import ORACLE
from .model import MAX_WAIT, Operation, Plan, Tri
from .operations import build, network_data, networks, todays_specs
from .optimize import DEFAULT_MAX_EXTRA_DELAY, evaluate_waits, recommend
from .sampling import Futures, sample
from .strategies import STRATEGIES

NOW = 16 * 60 + 58


class Problem(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class Change:
    id: str
    low: float
    mode: float
    high: float


@dataclass(frozen=True)
class Ask:
    max_risk: float = 0.05
    max_extra_delay: float = DEFAULT_MAX_EXTRA_DELAY
    scenarios: int = 1000
    seed: int = 42
    products: Sequence[Change] = ()


class Desk:
    """Today's trucks, and everything that can be asked about them."""

    def __init__(self) -> None:
        self.specs = {s.id: s for s in todays_specs()}
        self.operations = {k: build(s) for k, s in self.specs.items()}

    def _operation(self, truck: str, changes: Sequence[Change] = ()) -> Operation:
        if truck not in self.operations:
            raise Problem(404, f"There is no truck {truck}.")
        op = self.operations[truck]
        change = {c.id: Tri(c.low, c.mode, c.high) for c in changes}
        unknown = set(change) - {p.id for p in op.products}
        if unknown:
            raise Problem(422, f"{truck} is not missing {', '.join(sorted(unknown))}.")
        return replace(op, products=tuple(replace(p, prep=change.get(p.id, p.prep)) for p in op.products))

    def _decide(self, op: Operation, ask: Ask) -> tuple[Futures, dict]:
        begun = time.perf_counter()
        futures = sample(op, ask.scenarios, ask.seed)
        options = evaluate_waits(op, futures)
        advice = recommend(op, options, ask.max_risk, ask.max_extra_delay)
        took = (time.perf_counter() - begun) * 1000
        loaded = loaded_times(op, futures)
        ready = np.quantile(loaded, [0.1, 0.5, 0.9], axis=0) if op.products else None
        return futures, {
            "options": [asdict(o) for o in options],
            "recommendation": {
                "wait": advice.option.wait, "action": advice.action, "reason": advice.reason,
                "stopped_by": advice.stopped_by,
            },
            "products": [
                {
                    "id": p.id, "name": p.name, "order": p.order_id, "low": p.prep.low,
                    "mode": p.prep.mode, "high": p.prep.high,
                    "on_board": [round(float(x), 2) for x in ready[:, i]],
                }
                for i, p in enumerate(op.products)
            ],
            "simulations": ask.scenarios * len(options),
            "milliseconds": round(took, 1),
        }

    def _describe(self, truck: str) -> dict:
        op = self.operations[truck]
        return {
            "id": truck, "hub": op.hub.name, "departure": op.clock_start, "orders": op.total_orders,
            "missing": len(op.missing_orders), "vans": len(op.vans), "hub_slack": round(op.hub_slack, 1),
        }

    def dashboard(self, ask: Ask) -> dict:
        return {
            "now": NOW, "max_wait": MAX_WAIT,
            "trucks": [self._describe(k) | self._decide(op, ask)[1] for k, op in self.operations.items()],
        }

    def simulate(self, truck: str, ask: Ask) -> dict:
        op = self._operation(truck, ask.products)
        return self._describe(truck) | self._decide(op, ask)[1]

    def decision(self, truck: str, wait: int, ask: Ask) -> dict:
        """The operator's choice next to what was recommended at that moment."""
        _, result = self._decide(self._operation(truck, ask.products), ask)
        option = result["options"][wait]
        return {
            "truck": truck, "wait": wait, "recommended_wait": result["recommendation"]["wait"],
            "max_risk": ask.max_risk, "risk": option["risk"], "expected_completed": option["expected_completed"],
        }

    def network(self, truck: str) -> dict:
        op = self._operation(truck)
        net = networks()[op.network]
        return {
            "attribution": network_data()["attribution"], "centre": net["centre"], "hub": net["hub"],
            "trip": net["trip"],
            "vans": [
                {
                    "id": van.id,
                    "stops": [
                        {
                            "id": c.id, "order": c.order_id, "street": c.label, "lon": c.lon, "lat": c.lat,
                            "window": [c.window_start, c.window_end], "line": s["leg"]["line"],
                        }
                        for c, s in zip(van.stops, raw["stops"])
                    ],
                }
                for van, raw in zip(op.vans, net["vans"])
            ],
        }

    def replay(self, truck: str, ask: Ask, wait: int | None = None, future: str = "typical", index: int = 0) -> dict:
        """One future played twice: leaving now, and waiting. No wait given follows the advice."""
        op = self._operation(truck, ask.products)
        futures, result = self._decide(op, ask)
        advised = result["recommendation"]["wait"]
        wait = advised if wait is None else wait
        plan = Plan(wait, frozenset(result["options"][wait]["pursue"]))
        out = simulate(op, futures, [Plan.leave_now(), plan])
        if future == "random":
            index = index % futures.count
        elif future == "worst":
            index = int(np.lexsort((-out.extra_delay[:, 1], -out.newly_late[:, 1]))[0])
        else:
            # The future closest to the middle on what matters here.
            features = np.column_stack([
                futures.trip + futures.traffic + futures.unload, out.departure[:, 1], out.completed[:, 1],
                out.late[:, 0], out.newly_late[:, 1],
            ])
            spread = features.std(axis=0)
            spread[spread == 0] = 1
            index = int(np.abs((features - np.median(features, axis=0)) / spread).sum(axis=1).argmin())
        picked = futures.pick(index)

        def side(p: Plan) -> dict:
            t = des.run(op, picked, p)
            return {
                "departure": t.departure, "hub_arrival": t.hub_arrival, "unloaded": t.unloaded,
                "completed_orders": t.completed_orders,
                "vans": [
                    {
                        "id": v.id, "departure": t.van_departure[v.id],
                        "stops": [
                            {"id": c.id, "arrived": t.arrived[c.id], "delivered": t.delivered[c.id],
                             "late": t.delivered[c.id] > c.window_end + 1e-9}
                            for c in v.stops
                        ],
                    }
                    for v in op.vans
                ],
                "events": [{"time": e.time, "kind": e.kind, "subject": e.subject} for e in t.events
                           if e.kind != "delivery_completed"],
            }

        return {
            "truck": truck, "wait": wait, "recommended_wait": advised, "index": index, "scenarios": futures.count,
            "clock_start": op.clock_start, "missing_orders": list(op.missing_orders),
            "missing_products": [{"name": p.name, "order": p.order_id} for p in op.products],
            "newly_late": int(out.newly_late[index, 1]), "extra_delay": float(out.extra_delay[index, 1]),
            "conditions": {
                "trip": float(picked.trip[0]), "traffic": float(picked.traffic[0]),
                "unload": float(picked.unload[0]),
            },
            "now": side(Plan.leave_now()), "wait_side": side(plan),
        }


def strategies() -> list[dict]:
    rules = [{"id": s.id, "name": s.name, "rule": s.rule} for s in STRATEGIES.values()]
    return [*rules, {
        "id": ORACLE, "name": "Perfect foresight",
        "rule": "Knows the future. An upper bound, not a usable rule.",
    }]
