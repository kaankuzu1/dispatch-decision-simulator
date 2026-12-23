import numpy as np

from dispatchsim.operations import networks
from dispatchsim.routing import is_feasible, parse_solomon, plain_problem, route_cost, solve

SOLOMON = """TINY

VEHICLE
NUMBER     CAPACITY
  5         20

CUSTOMER
CUST NO.  XCOORD.   YCOORD.    DEMAND   READY TIME  DUE DATE   SERVICE   TIME

    0      0         0          0          0       200          0
    1     10         0         10          0        12         10
    2     20         0         10         25        40         10
    3      0        10         10          0       150         10
    4      0        20         10          0       150         10
"""


def test_small_time_window_problem_is_solved_exactly():
    p = parse_solomon(SOLOMON)
    result = solve(p, seconds=0.3, seed=1)
    assert sorted(map(sorted, result.routes)) == [[1, 2], [3, 4]]
    assert [1, 2] in result.routes  # customer 1 closes at 12, so the order is forced
    assert result.cost == 80
    assert not is_feasible(p, [2, 1]) and not is_feasible(p, [1, 2, 3])


def test_capacity_and_coverage_hold():
    xy = np.random.default_rng(1).random((41, 2)) * 50
    matrix = np.hypot(*(xy[:, None] - xy[None]).transpose(2, 0, 1))
    result = solve(plain_problem(matrix, 9), seconds=0.5, seed=2)
    assert sorted(c for r in result.routes for c in r) == list(range(1, 41))
    assert max(map(len, result.routes)) <= 9
    assert result.cost < sum(2 * matrix[0, c] for c in range(1, 41)) / 2
    assert abs(result.cost - sum(route_cost(matrix, r) for r in result.routes)) < 1e-9


def test_shipped_network_is_complete():
    sizes = {k: sum(len(v["stops"]) for v in n["vans"]) for k, n in networks().items()}
    assert sizes == {"T1": 120, "T2": 96, "T3": 108, "T4": 84, "T5": 112, "T6": 90}
    for n in networks().values():
        for van in n["vans"]:
            assert 0 < len(van["stops"]) <= 16
            for stop in van["stops"]:
                assert stop["leg"]["minutes"] >= 0 and stop["leg"]["line"] and stop["street"]
                assert 5.3 < stop["lon"] < 5.65 and 51.35 < stop["lat"] < 51.55
