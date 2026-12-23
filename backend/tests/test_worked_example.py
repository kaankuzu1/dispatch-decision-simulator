"""The six-customer example, computed three independent ways."""

import numpy as np
import pytest
from conftest import WORKED, clock

from dispatchsim import des
from dispatchsim.engine import compare, simulate
from dispatchsim.model import Plan
from dispatchsim.sampling import sample

NOW, WAIT = Plan.leave_now(), Plan(5, frozenset({"milk"}))


def test_comparison_of_given_times():
    deadline, now, wait = (
        [clock(row[i]) for row in WORKED.values()] for i in range(3)
    )
    result = compare(deadline, now, wait)
    assert result.newly_late == 1
    assert result.already_late == 2
    assert result.already_late_extra == (2, 2)
    assert result.extra_delay == 6


def test_vectorised_engine(worked_operation):
    out = simulate(worked_operation, sample(worked_operation, 1, 0), [NOW, WAIT], keep_deliveries=True)
    for i, (_, now, wait) in enumerate(WORKED.values()):
        assert out.delivered[0, 0, i].tolist() == pytest.approx([clock(now), clock(wait)])
    np.testing.assert_allclose(out.departure[0], [0, 5])
    np.testing.assert_allclose(out.completed[0], [0, 1])
    np.testing.assert_allclose(out.newly_late[0], [0, 1])
    np.testing.assert_allclose(out.late[0], [2, 3])
    np.testing.assert_allclose(out.extra_delay[0], [0, 6])


def test_event_model(worked_operation):
    future = sample(worked_operation, 1, 0)
    now, wait = (des.run(worked_operation, future, p) for p in (NOW, WAIT))
    for name, (_, expected_now, expected_wait) in WORKED.items():
        assert now.delivered[name] == pytest.approx(clock(expected_now))
        assert wait.delivered[name] == pytest.approx(clock(expected_wait))
    assert now.completed_orders == []
    assert wait.completed_orders == ["order-A"]
    kinds = [e.kind for e in wait.events]
    assert kinds[:5] == [
        "truck_ready", "product_available", "truck_dispatched", "arrived_at_hub", "unloading_completed",
    ]
