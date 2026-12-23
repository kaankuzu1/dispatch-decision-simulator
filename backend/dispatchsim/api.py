"""HTTP API for the four screens."""

from __future__ import annotations

import os
import threading
import time
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import select, update

from . import experiments
from .db import Decision, Experiment, connect
from .model import MAX_WAIT
from .operations import CsvError, random_specs, specs_from_csv, specs_to_csv
from .optimize import DEFAULT_MAX_EXTRA_DELAY
from .service import Ask, Change, Desk, Problem, strategies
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

    def settings(self) -> Ask:
        return Ask(
            self.max_risk, self.max_extra_delay, self.scenarios, self.seed,
            [Change(c.id, c.low, c.mode, c.high) for c in self.products],
        )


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
    desk = Desk()
    progress: dict[int, float] = {}
    lock = threading.Lock()

    @app.exception_handler(Problem)
    def explain(_: Request, problem: Problem) -> JSONResponse:
        return JSONResponse({"detail": str(problem)}, problem.status)

    # A run that was cut off by a restart will never finish.
    with session.begin() as db:
        db.execute(update(Experiment).where(Experiment.status == "running").values(status="failed"))

    def as_decision(d: Decision) -> dict:
        return {c.name: getattr(d, c.name) for c in Decision.__table__.columns}

    @app.get("/api/operation")
    def dashboard(
        max_risk: float = Query(0.05, ge=0, le=1),
        max_extra_delay: float = Query(DEFAULT_MAX_EXTRA_DELAY, ge=0, le=10_000),
    ) -> dict:
        body = desk.dashboard(Ask(max_risk=max_risk, max_extra_delay=max_extra_delay))
        with session() as db:
            latest = {d.truck: as_decision(d) for d in db.scalars(select(Decision).order_by(Decision.id))}
        return body | {"trucks": [t | {"decision": latest.get(t["id"])} for t in body["trucks"]]}

    @app.post("/api/trucks/{truck}/simulate")
    def run_simulation(truck: str, ask: SimulationRequest) -> dict:
        return desk.simulate(truck, ask.settings())

    @app.get("/api/trucks/{truck}/network")
    def network(truck: str) -> dict:
        return desk.network(truck)

    @app.post("/api/trucks/{truck}/replay")
    def replay(truck: str, ask: ReplayRequest) -> dict:
        return desk.replay(truck, ask.settings(), ask.wait, ask.future, ask.index)

    @app.get("/api/decisions")
    def decisions() -> list[dict]:
        with session() as db:
            return [as_decision(d) for d in db.scalars(select(Decision).order_by(Decision.id.desc()).limit(200))]

    @app.post("/api/decisions", status_code=201)
    def record(ask: DecisionRequest) -> dict:
        row = Decision(**desk.decision(ask.truck, ask.wait, ask.settings()))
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
        return _csv(specs_to_csv(list(desk.specs.values())), "operations-template.csv")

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
    def list_strategies() -> list[dict]:
        return strategies()

    if DIST.is_dir():
        app.mount("/", StaticFiles(directory=DIST, html=True), name="frontend")
    return app


def _csv(text: str, name: str) -> Response:
    return Response(text, media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="{name}"'})
