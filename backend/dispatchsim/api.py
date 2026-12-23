"""HTTP API for the four screens."""

from __future__ import annotations

import os
import threading
import time
from dataclasses import asdict, replace
from pathlib import Path
from typing import Literal

import numpy as np
from fastapi import FastAPI, HTTPException, Query, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import select, update

from . import des, experiments
from .db import Decision, Experiment, connect
from .engine import loaded_times, simulate
from .model import MAX_WAIT, Operation, Plan, Tri
from .operations import (
    CsvError, build, network_data, networks, random_specs, specs_from_csv, specs_to_csv, todays_specs,
)
from .optimize import DEFAULT_MAX_EXTRA_DELAY, evaluate_waits, recommend
from .sampling import Futures, sample
from .strategies import STRATEGIES

DIST = Path(os.environ.get("FRONTEND_DIST", Path(__file__).resolve().parents[2] / "frontend" / "dist"))
WORKERS = max(1, min(4, (os.cpu_count() or 2) - 1))


class ProductChange(BaseModel):
    id: str
    low: float = Field(ge=0, le=60)
    mode: float = Field(ge=0, le=60)
    high: float = Field(ge=0, le=60)

    @model_validator(mode="after")
    def ordered(self):
        if not self.low <= self.mode <= self.high:
            raise ValueError("expected low <= mode <= high")
        return self


class SimulationRequest(BaseModel):
    max_risk: float = Field(0.05, ge=0, le=1)
    max_extra_delay: float = Field(DEFAULT_MAX_EXTRA_DELAY, ge=0, le=10_000)
    scenarios: int = Field(1000, ge=50, le=5000)
    seed: int = Field(42, ge=0, le=2**31)
    products: list[ProductChange] = []


class ReplayRequest(SimulationRequest):
    wait: int | None = Field(None, ge=0, le=MAX_WAIT)  # None follows the recommendation
    future: Literal["typical", "worst", "random"] = "typical"
    index: int = Field(0, ge=0)


class DecisionRequest(SimulationRequest):
    truck: str
    wait: int = Field(ge=0, le=MAX_WAIT)


class ExperimentRequest(BaseModel):
    strategies: list[str] = [*STRATEGIES, experiments.ORACLE]
    operations: int = Field(100, ge=1, le=1000)
    operations_csv: str | None = Field(None, max_length=5_000_000)
    futures: int = Field(200, ge=20, le=1000)
    scenarios: int = Field(1000, ge=50, le=5000)
    max_risk: float = Field(0.05, ge=0, le=1)
    fixed_minutes: int = Field(5, ge=0, le=60)
    seed: int = Field(42, ge=0, le=2**31)
    prep_error: float = Field(1.0, ge=0.25, le=4)
    traffic_error: float = Field(1.0, ge=0, le=4)
    prep_noise: float = Field(0.0, ge=0, le=1)

    @model_validator(mode="after")
    def known(self):
        unknown = [s for s in self.strategies if s not in STRATEGIES and s != experiments.ORACLE]
        if unknown or not [s for s in self.strategies if s in STRATEGIES]:
            raise ValueError(f"strategies must include at least one of {', '.join(STRATEGIES)}")
        return self


def create_app(database_url: str | None = None, workers: int = WORKERS) -> FastAPI:
    app = FastAPI(title="Dispatch Decision Simulator")
    session = connect(database_url)
    specs = {s.id: s for s in todays_specs()}
    operations = {k: build(s) for k, s in specs.items()}
    progress: dict[int, float] = {}
    lock = threading.Lock()

    # A run that was cut off by a restart will never finish.
    with session.begin() as db:
        db.execute(update(Experiment).where(Experiment.status == "running").values(status="failed"))

    def operation(truck: str, changes: list[ProductChange] = []) -> Operation:
        if truck not in operations:
            raise HTTPException(404, f"There is no truck {truck}.")
        op = operations[truck]
        change = {c.id: Tri(c.low, c.mode, c.high) for c in changes}
        unknown = set(change) - {p.id for p in op.products}
        if unknown:
            raise HTTPException(422, f"{truck} is not missing {', '.join(sorted(unknown))}.")
        return replace(op, products=tuple(replace(p, prep=change.get(p.id, p.prep)) for p in op.products))

    def decide(op: Operation, ask: SimulationRequest) -> tuple[Futures, dict]:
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

    def describe(truck: str) -> dict:
        op = operations[truck]
        return {
            "id": truck, "hub": op.hub.name, "departure": op.clock_start, "orders": op.total_orders,
            "missing": len(op.missing_orders), "vans": len(op.vans), "hub_slack": round(op.hub_slack, 1),
        }

    def as_decision(d: Decision) -> dict:
        return {c.name: getattr(d, c.name) for c in Decision.__table__.columns}

    @app.get("/api/operation")
    def dashboard(
        max_risk: float = Query(0.05, ge=0, le=1),
        max_extra_delay: float = Query(DEFAULT_MAX_EXTRA_DELAY, ge=0, le=10_000),
    ) -> dict:
        ask = SimulationRequest(max_risk=max_risk, max_extra_delay=max_extra_delay)
        with session() as db:
            latest = {d.truck: as_decision(d) for d in db.scalars(select(Decision).order_by(Decision.id))}
        return {
            "now": 16 * 60 + 58, "max_wait": MAX_WAIT,
            "trucks": [
                describe(k) | decide(op, ask)[1] | {"decision": latest.get(k)}
                for k, op in operations.items()
            ],
        }

    @app.post("/api/trucks/{truck}/simulate")
    def run_simulation(truck: str, ask: SimulationRequest) -> dict:
        op = operation(truck, ask.products)
        return describe(truck) | decide(op, ask)[1]

    @app.get("/api/trucks/{truck}/network")
    def network(truck: str) -> dict:
        op = operation(truck)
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

    @app.post("/api/trucks/{truck}/replay")
    def replay(truck: str, ask: ReplayRequest) -> dict:
        op = operation(truck, ask.products)
        futures, result = decide(op, ask)
        advised = result["recommendation"]["wait"]
        wait = advised if ask.wait is None else ask.wait
        option = result["options"][wait]
        plan = Plan(wait, frozenset(option["pursue"]))
        out = simulate(op, futures, [Plan.leave_now(), plan])
        if ask.future == "random":
            index = ask.index % futures.count
        elif ask.future == "worst":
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
        future = futures.pick(index)

        def side(p: Plan) -> dict:
            t = des.run(op, future, p)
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
                "trip": float(future.trip[0]), "traffic": float(future.traffic[0]),
                "unload": float(future.unload[0]),
            },
            "now": side(Plan.leave_now()), "wait_side": side(plan),
        }

    @app.get("/api/decisions")
    def decisions() -> list[dict]:
        with session() as db:
            return [as_decision(d) for d in db.scalars(select(Decision).order_by(Decision.id.desc()).limit(200))]

    @app.post("/api/decisions", status_code=201)
    def record(ask: DecisionRequest) -> dict:
        _, result = decide(operation(ask.truck, ask.products), ask)
        option = result["options"][ask.wait]
        row = Decision(
            truck=ask.truck, wait=ask.wait, recommended_wait=result["recommendation"]["wait"],
            max_risk=ask.max_risk, risk=option["risk"], expected_completed=option["expected_completed"],
        )
        with session.begin() as db:
            db.add(row)
        return as_decision(row)

    @app.delete("/api/decisions", status_code=204)
    def clear_decisions() -> None:
        with session.begin() as db:
            db.query(Decision).delete()

    # --- Experiment Lab -------------------------------------------------------------

    def describe_experiment(e: Experiment) -> dict:
        return {
            "id": e.id, "created": e.created, "status": e.status, "source": e.source,
            "config": e.config, "summary": e.summary, "segments": e.segments, "seconds": e.seconds,
            "progress": 1.0 if e.status == "done" else progress.get(e.id, 0.0),
        }

    def find(db, number: int) -> Experiment:
        found = db.get(Experiment, number)
        if found is None:
            raise HTTPException(404, f"There is no experiment {number}.")
        return found

    def work(number: int, chosen: list, config: experiments.Config) -> None:
        begun = time.perf_counter()
        try:
            rows = experiments.run(
                chosen, config, workers if len(chosen) > 8 else 1,
                lambda done, total: progress.__setitem__(number, done / total),
            )
            values = {
                "status": "done", "summary": experiments.summary(rows, config.max_risk),
                "segments": experiments.by_hub_buffer(rows, config.max_risk),
                "results_csv": experiments.rows_to_csv(rows),
                "seconds": round(time.perf_counter() - begun, 2),
            }
        except Exception:
            values = {"status": "failed"}
            raise
        finally:
            with session.begin() as db:
                db.execute(update(Experiment).where(Experiment.id == number).values(**values))
            progress.pop(number, None)
            lock.release()

    @app.post("/api/experiments", status_code=202)
    def start_experiment(ask: ExperimentRequest) -> dict:
        if ask.operations_csv is not None:
            try:
                chosen = specs_from_csv(ask.operations_csv, limit=1000)
            except CsvError as e:
                raise HTTPException(422, str(e)) from None
        else:
            chosen = random_specs(ask.operations, ask.seed)
        if not lock.acquire(blocking=False):
            raise HTTPException(409, "An experiment is already running. Wait for it to finish.")
        try:
            config = experiments.Config(
                strategies=tuple(ask.strategies), max_risk=ask.max_risk, fixed_minutes=ask.fixed_minutes,
                scenarios=ask.scenarios, futures=ask.futures, seed=ask.seed,
                error=experiments.ForecastError(ask.prep_error, ask.traffic_error, ask.prep_noise),
            )
            row = Experiment(
                status="running", source="uploaded" if ask.operations_csv is not None else "generated",
                config=ask.model_dump(exclude={"operations_csv"}) | {"operations": len(chosen)},
                operations_csv=specs_to_csv(chosen),
            )
            with session.begin() as db:
                db.add(row)
            threading.Thread(target=work, args=(row.id, chosen, config), daemon=True).start()
        except BaseException:
            lock.release()
            raise
        return describe_experiment(row)

    @app.get("/api/experiments")
    def list_experiments() -> list[dict]:
        with session() as db:
            found = db.scalars(select(Experiment).order_by(Experiment.id.desc()).limit(20))
            return [describe_experiment(e) for e in found]

    @app.get("/api/experiments/template.csv")
    def template() -> Response:
        return _csv(specs_to_csv(list(specs.values())), "operations-template.csv")

    @app.get("/api/experiments/{number}")
    def get_experiment(number: int) -> dict:
        with session() as db:
            return describe_experiment(find(db, number))

    @app.get("/api/experiments/{number}/{kind}.csv")
    def download(number: int, kind: Literal["operations", "results"]) -> Response:
        with session() as db:
            found = find(db, number)
            text = found.operations_csv if kind == "operations" else found.results_csv
        if text is None:
            raise HTTPException(409, "This experiment has no results yet.")
        return _csv(text, f"experiment-{number}-{kind}.csv")

    @app.get("/api/strategies")
    def strategies() -> list[dict]:
        rules = [{"id": s.id, "name": s.name, "rule": s.rule} for s in STRATEGIES.values()]
        return [*rules, {
            "id": experiments.ORACLE, "name": "Perfect foresight",
            "rule": "Knows the future. An upper bound, not a usable rule.",
        }]

    if DIST.is_dir():
        app.mount("/", StaticFiles(directory=DIST, html=True), name="frontend")
    return app


def _csv(text: str, name: str) -> Response:
    return Response(text, media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="{name}"'})
