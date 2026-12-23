import json

import pytest
from fastapi.testclient import TestClient

from dispatchsim import demo
from dispatchsim.api import create_app
from dispatchsim.service import Problem


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    with TestClient(create_app(f"sqlite:///{tmp_path_factory.mktemp('db')}/demo.db", workers=1)) as c:
        yield c


def ask(kind, **body):
    return json.loads(demo.answer(json.dumps({"ask": kind} | body)))


def timeless(body):
    return {k: v for k, v in body.items() if k != "milliseconds"}


def test_the_demo_gives_the_same_answers_as_the_server(client):
    settings = {"max_risk": 0.1, "products": [{"id": "P3", "low": 2, "mode": 3, "high": 4}]}
    assert timeless(ask("simulate", truck="T1", **settings)) == timeless(
        client.post("/api/trucks/T1/simulate", json=settings).json())
    replay = {"wait": 8, "future": "worst", "index": 0}
    assert ask("replay", truck="T5", **replay) == client.post("/api/trucks/T5/replay", json=replay).json()
    start = json.loads(json.dumps(demo.start()))
    assert start["networks"]["T3"] == client.get("/api/trucks/T3/network").json()
    assert start["strategies"] == client.get("/api/strategies").json()


def test_a_demo_experiment_reports_progress_and_explains_a_bad_file():
    config = {
        "strategies": ["immediate", "simulator"], "operations": 3, "futures": 50, "scenarios": 200, "seed": 1,
        "max_risk": 0.05, "fixed_minutes": 5, "prep_error": 1, "traffic_error": 1, "prep_noise": 0,
    }
    seen = []
    body = json.loads(demo.answer(json.dumps({"ask": "experiment"} | config), lambda *p: seen.append(p)))
    assert seen == [(0, 3), (1, 3), (2, 3), (3, 3)]
    assert [s["strategy"] for s in body["summary"]] == ["immediate", "simulator"]
    with pytest.raises(Problem):
        ask("experiment", **config, operations_csv="nonsense")
