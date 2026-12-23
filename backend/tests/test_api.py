import os
import time

import pytest
from fastapi.testclient import TestClient

from dispatchsim.api import create_app


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    # CI points TEST_DATABASE_URL at PostgreSQL; locally this is a throwaway SQLite file.
    url = os.environ.get("TEST_DATABASE_URL") or f"sqlite:///{tmp_path_factory.mktemp('db')}/test.db"
    with TestClient(create_app(url, workers=1)) as c:
        c.delete("/api/decisions")
        yield c


def test_dashboard_lists_every_truck_with_advice(client):
    body = client.get("/api/operation").json()
    first = body["trucks"][0]
    assert [t["id"] for t in body["trucks"]] == ["T1", "T2", "T3", "T4", "T5", "T6"]
    assert (first["orders"], first["missing"], first["departure"]) == (120, 3, 1020)
    assert len(first["options"]) == 16 and first["simulations"] == 16_000
    assert body["trucks"][1]["recommendation"]["action"] == "Dispatch now"


def test_simulation_follows_the_operator_settings(client):
    ask = lambda **k: client.post("/api/trucks/T1/simulate", json=k).json()  # noqa: E731
    careful, bold = ask(max_risk=0.0), ask(max_risk=1.0, max_extra_delay=1000)
    assert careful["recommendation"]["wait"] < bold["recommendation"]["wait"]
    assert ask(max_risk=0.05)["options"] == ask(max_risk=0.05)["options"]
    sooner = ask(products=[{"id": "P3", "low": 0.5, "mode": 1, "high": 2}])
    assert sooner["options"][5]["expected_completed"] > ask()["options"][5]["expected_completed"]


def test_bad_input_is_refused(client):
    assert client.post("/api/trucks/T9/simulate", json={}).status_code == 404
    bad = {"products": [{"id": "P1", "low": 5, "mode": 1, "high": 2}]}
    assert client.post("/api/trucks/T1/simulate", json=bad).status_code == 422
    assert client.post("/api/trucks/T1/simulate", json={"max_risk": 2}).status_code == 422
    unknown = {"products": [{"id": "P9", "low": 1, "mode": 1, "high": 2}]}
    assert client.post("/api/trucks/T1/simulate", json=unknown).status_code == 422


def test_replay_shows_one_future_twice(client):
    network = client.get("/api/trucks/T1/network").json()
    ends = {s["id"]: s["window"][1] for v in network["vans"] for s in v["stops"]}
    for future in ("typical", "worst", "random"):
        r = client.post("/api/trucks/T1/replay", json={"wait": 10, "future": future, "index": 3}).json()
        sides = [
            {s["id"]: s for v in r[k]["vans"] for s in v["stops"]} for k in ("now", "wait_side")
        ]
        assert set(sides[0]) == set(sides[1]) == set(ends)
        newly = [c for c in ends if sides[1][c]["late"] and not sides[0][c]["late"]]
        assert len(newly) == r["newly_late"]
        assert all(sides[1][c]["delivered"] >= sides[0][c]["delivered"] - 1e-9 for c in ends)
        travel = [r[k]["hub_arrival"] - r[k]["departure"] for k in ("now", "wait_side")]
        assert travel[0] == pytest.approx(travel[1])


def test_decisions_are_stored(client):
    made = client.post("/api/decisions", json={"truck": "T1", "wait": 3})
    assert made.status_code == 201 and made.json()["recommended_wait"] != 3
    assert client.get("/api/decisions").json()[0]["wait"] == 3
    assert client.get("/api/operation").json()["trucks"][0]["decision"]["wait"] == 3
    assert client.delete("/api/decisions").status_code == 204
    assert client.get("/api/decisions").json() == []


def finish(client, number):
    for _ in range(300):
        body = client.get(f"/api/experiments/{number}").json()
        if body["status"] != "running":
            return body
        time.sleep(0.05)
    raise AssertionError("experiment did not finish")


def test_experiment_runs_downloads_and_repeats_from_its_own_csv(client):
    ask = {"operations": 5, "futures": 50, "scenarios": 100, "seed": 8}
    started = client.post("/api/experiments", json=ask)
    assert started.status_code == 202
    first = finish(client, started.json()["id"])
    assert first["status"] == "done" and len(first["summary"]) == 6
    operations = client.get(f"/api/experiments/{first['id']}/operations.csv").text
    results = client.get(f"/api/experiments/{first['id']}/results.csv").text
    assert len(results.splitlines()) == 1 + 5 * 6

    again = client.post("/api/experiments", json=ask | {"operations_csv": operations}).json()
    second = finish(client, again["id"])
    timeless = lambda s: [{k: v for k, v in row.items() if k != "decision_ms"} for row in s]  # noqa: E731
    assert timeless(second["summary"]) == timeless(first["summary"])


def test_experiment_errors(client):
    bad = client.post("/api/experiments", json={"operations_csv": "a,b\n1,2\n"})
    assert bad.status_code == 422 and "Missing columns" in bad.json()["detail"]
    assert client.post("/api/experiments", json={"strategies": ["guess"]}).status_code == 422
    assert client.get("/api/experiments/9999").status_code == 404
    assert client.get("/api/experiments/template.csv").text.startswith("operation_id,")
