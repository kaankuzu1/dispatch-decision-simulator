"""Runs dispatch rules over many operations and scores them on futures they never saw."""

from __future__ import annotations

import csv
import io
import time
from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass, field, replace

import numpy as np

from .engine import simulate
from .model import MAX_WAIT, Operation, Plan
from .operations import Spec, build
from .sampling import sample
from .strategies import STRATEGIES

ORACLE = "oracle"


@dataclass(frozen=True)
class ForecastError:
    """How reality differs from what the planner was told. 1 and 0 mean no error."""

    prep: float = 1.0  # real preparation time / forecast
    traffic: float = 1.0  # real traffic delay / forecast
    prep_noise: float = 0.0  # spread of a random error per product (sigma of the log)


@dataclass(frozen=True)
class Config:
    strategies: tuple[str, ...] = tuple(STRATEGIES)
    max_risk: float = 0.05
    fixed_minutes: float = 5
    scenarios: int = 1000  # futures the simulator looks at before deciding
    futures: int = 200  # separate futures every decision is scored on
    seed: int = 42
    error: ForecastError = field(default_factory=ForecastError)


@dataclass(frozen=True)
class Row:
    operation: str
    strategy: str
    missing_orders: int
    total_orders: int
    hub_buffer: float
    window_slack: float
    wait_limit: float
    mean_hold: float
    completed: float
    newly_late: float
    risk: float
    extra_delay: float
    p95_extra_delay: float
    failed_waiting: float
    decision_ms: float


def distort(op: Operation, error: ForecastError, rng: np.random.Generator) -> Operation:
    products = tuple(
        replace(p, prep=p.prep.scaled(error.prep * float(np.exp(error.prep_noise * rng.normal()))))
        for p in op.products
    )
    traffic = replace(op.traffic, truck_delay=op.traffic.truck_delay.scaled(error.traffic))
    return replace(op, products=products, traffic=traffic)


def decide(strategy: str, op: Operation, config: Config, seed: int) -> tuple[Plan, float]:
    begun = time.perf_counter()
    if strategy == "simulator":
        plan = STRATEGIES[strategy].decide(op, config.max_risk, config.scenarios, seed)
    elif strategy == "fixed":
        plan = STRATEGIES[strategy].decide(op, config.fixed_minutes)
    else:
        plan = STRATEGIES[strategy].decide(op)
    return plan, (time.perf_counter() - begun) * 1000


def run_one(spec: Spec, index: int, config: Config) -> list[Row]:
    planned = build(spec)
    rng = np.random.default_rng([config.seed, index, 2])
    actual = distort(planned, config.error, rng)
    # Different stream from the one the simulator draws on: no peeking.
    futures = sample(actual, config.futures, np.random.SeedSequence([config.seed, index, 3]))
    decision_seed = int(np.random.SeedSequence([config.seed, index, 4]).generate_state(1)[0])

    names = [s for s in config.strategies if s != ORACLE]
    decided = [decide(s, planned, config, decision_seed) for s in names]
    plans = [Plan.leave_now(), *(p for p, _ in decided)]
    out = simulate(actual, futures, plans)

    def row(strategy: str, limit: float, held, done, newly, extra, failed, ms: float) -> Row:
        return Row(
            operation=spec.id, strategy=strategy, missing_orders=len(planned.missing_orders),
            total_orders=planned.total_orders, hub_buffer=spec.hub_buffer,
            window_slack=spec.window_slack, wait_limit=float(limit), mean_hold=float(held.mean()),
            completed=float(done.mean()), newly_late=float(newly.mean()),
            risk=float((newly > 0).mean()), extra_delay=float(extra.mean()),
            p95_extra_delay=float(np.quantile(extra, 0.95)), failed_waiting=float(failed.mean()),
            decision_ms=ms,
        )

    rows = [
        row(name, plan.cap, out.held[:, w], out.completed[:, w], out.newly_late[:, w],
            out.extra_delay[:, w], out.missed_pursued[:, w], ms)
        for w, (name, (plan, ms)) in enumerate(zip(names, decided), start=1)
    ]
    if ORACLE in config.strategies:
        # Knows each future in advance: the most any whole-minute rule could complete
        # without making a single extra customer late.
        everything = frozenset(p.id for p in actual.products)
        best = simulate(actual, futures, [Plan(w, everything) for w in range(MAX_WAIT + 1)])
        score = np.where(best.newly_late > 0, -1.0, best.completed)
        pick = score.argmax(axis=1)
        at = (np.arange(futures.count), pick)
        rows.append(row(
            ORACLE, float(pick.mean()), best.held[at], best.completed[at], best.newly_late[at],
            best.extra_delay[at], best.missed_pursued[at], 0.0,
        ))
    return rows


def _job(args: tuple[Spec, int, Config]) -> list[Row]:
    return run_one(*args)


def run(
    specs: list[Spec], config: Config, workers: int = 1,
    progress: Callable[[int, int], None] | None = None,
) -> list[Row]:
    jobs = [(spec, i, config) for i, spec in enumerate(specs)]
    rows: list[Row] = []

    def collect(results: Iterable[list[Row]]) -> None:
        for done, result in enumerate(results, start=1):
            rows.extend(result)
            if progress:
                progress(done, len(jobs))

    if workers <= 1:
        collect(map(_job, jobs))
    else:
        # Imported here because the browser demo has no processes to import.
        import multiprocessing
        from concurrent.futures import ProcessPoolExecutor

        context = multiprocessing.get_context("spawn")
        with ProcessPoolExecutor(workers, mp_context=context) as pool:
            collect(pool.map(_job, jobs, chunksize=4))
    return rows


def summary(rows: list[Row], max_risk: float) -> list[dict]:
    out = []
    for strategy in dict.fromkeys(r.strategy for r in rows):
        mine = [r for r in rows if r.strategy == strategy]
        n = len(mine)
        missing = sum(r.missing_orders for r in mine)
        gained = [r.completed for r in mine]
        out.append({
            "strategy": strategy,
            "name": "Perfect foresight" if strategy == ORACLE else STRATEGIES[strategy].name,
            "operations": n,
            "missing_completed": sum(gained) / missing if missing else 1.0,
            "order_completion": 1 - (missing - sum(gained)) / sum(r.total_orders for r in mine),
            "completed_per_truck": sum(gained) / n,
            "newly_late_per_truck": sum(r.newly_late for r in mine) / n,
            "risk": sum(r.risk for r in mine) / n,
            "over_limit": sum(r.risk > max_risk for r in mine) / n,
            "extra_delay": sum(r.extra_delay for r in mine) / n,
            "p95_extra_delay": sum(r.p95_extra_delay for r in mine) / n,
            "failed_waiting": sum(r.failed_waiting for r in mine) / n,
            "mean_hold": sum(r.mean_hold for r in mine) / n,
            "decision_ms": float(np.median([r.decision_ms for r in mine])),
        })
    return out


SEGMENTS = [(-1e9, 2, "under 2 min"), (2, 6, "2 to 6 min"), (6, 10, "6 to 10 min"), (10, 1e9, "10 min or more")]


def by_hub_buffer(rows: list[Row], max_risk: float) -> list[dict]:
    """The same summary, split by how much idle time was planned at the hub."""
    out = []
    for low, high, label in SEGMENTS:
        mine = [r for r in rows if low <= r.hub_buffer < high]
        if mine:
            out.append({"label": label, "summary": summary(mine, max_risk)})
    return out


def rows_to_csv(rows: list[Row]) -> str:
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=list(Row.__dataclass_fields__), lineterminator="\n")
    writer.writeheader()
    for r in rows:
        writer.writerow({k: round(v, 4) if isinstance(v, float) else v for k, v in asdict(r).items()})
    return out.getvalue()
