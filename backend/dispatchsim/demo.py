"""Entry point for the browser demo, where this package runs inside the visitor's page.

Takes and returns JSON text. Nothing is stored here: the page keeps decisions and
experiments for as long as it is open.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable

from . import experiments
from .operations import CsvError, random_specs, specs_from_csv, specs_to_csv
from .service import Ask, Change, Desk, Problem, strategies

_desk: Desk | None = None


def desk() -> Desk:
    global _desk
    _desk = _desk or Desk()
    return _desk


def _ask(body: dict) -> Ask:
    settings = {k: body[k] for k in ("max_risk", "max_extra_delay", "scenarios", "seed") if k in body}
    return Ask(**settings, products=[Change(**p) for p in body.get("products", [])])


def _experiment(body: dict, progress: Callable[[int, int], None] | None) -> dict:
    begun = time.perf_counter()
    uploaded = body.get("operations_csv")
    try:
        specs = specs_from_csv(uploaded, limit=1000) if uploaded is not None else random_specs(
            body["operations"], body["seed"])
    except CsvError as e:
        raise Problem(422, str(e)) from None
    config = experiments.Config(
        strategies=tuple(body["strategies"]), max_risk=body["max_risk"], fixed_minutes=body["fixed_minutes"],
        scenarios=body["scenarios"], futures=body["futures"], seed=body["seed"],
        error=experiments.ForecastError(body["prep_error"], body["traffic_error"], body["prep_noise"]),
    )
    if progress:
        progress(0, len(specs))
    rows = experiments.run(specs, config, 1, progress)
    return {
        "operations": len(specs), "summary": experiments.summary(rows, config.max_risk),
        "segments": experiments.by_hub_buffer(rows, config.max_risk),
        "operations_csv": specs_to_csv(specs), "results_csv": experiments.rows_to_csv(rows),
        "seconds": round(time.perf_counter() - begun, 2),
    }


def answer(request: str, progress: Callable[[int, int], None] | None = None) -> str:
    body = json.loads(request)
    match body.pop("ask"):
        case "dashboard":
            result = desk().dashboard(_ask(body))
        case "simulate":
            result = desk().simulate(body["truck"], _ask(body))
        case "replay":
            result = desk().replay(body["truck"], _ask(body), body["wait"], body["future"], body["index"])
        case "decision":
            result = desk().decision(body["truck"], body["wait"], _ask(body))
        case "experiment":
            result = _experiment(body, progress)
        case other:
            raise ValueError(f"unknown request {other}")
    return json.dumps(result)


def start() -> dict:
    """Everything the first view of each screen needs, so the page opens before the engine has loaded."""
    d = desk()
    return {
        "operation": d.dashboard(Ask()), "strategies": strategies(),
        "networks": {k: d.network(k) for k in d.operations},
        "replays": {k: d.replay(k, Ask()) for k in d.operations},
        "template_csv": specs_to_csv(list(d.specs.values())),
    }
