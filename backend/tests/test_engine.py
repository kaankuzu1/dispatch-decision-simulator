from dataclasses import replace

import numpy as np
import pytest

from dispatchsim import des
from dispatchsim.engine import simulate
from dispatchsim.model import Plan, Tri, Warehouse
from dispatchsim.operations import build, random_specs, todays_specs
from dispatchsim.optimize import wait_plans
from dispatchsim.sampling import sample


def everything(op):
    return frozenset(p.id for p in op.products)


@pytest.mark.parametrize("spec", [*todays_specs(), *random_specs(6, 5)], ids=lambda s: s.id)
def test_matches_the_event_model(spec):
    """Same futures, same plans: the fast engine and SimPy must agree on every customer."""
    op = replace(build(spec), truck_ready=Tri(-2, 0, 3), warehouse=Warehouse(2, 0.5))
    futures = sample(op, 3, 99)
    plans = [Plan.leave_now(), Plan(5, everything(op)), wait_plans(op, futures)[9], Plan(1e6, everything(op))]
    out = simulate(op, futures, plans, keep_deliveries=True)
    for s in range(futures.count):
        for w, plan in enumerate(plans):
            trace = des.run(op, futures.pick(s), plan)
            assert out.departure[s, w] == pytest.approx(trace.departure)
            assert out.completed[s, w] == len(trace.completed_orders)
            for v, van in enumerate(op.vans):
                np.testing.assert_allclose(
                    out.delivered[s, v, : len(van.stops), w], [trace.delivered[c.id] for c in van.stops]
                )


def test_baseline_costs_nothing_and_waiting_never_helps_punctuality():
    op = build(todays_specs()[0])
    futures = sample(op, 300, 1)
    out = simulate(op, futures, wait_plans(op, futures))
    assert not out.newly_late[:, 0].any() and not out.extra_delay[:, 0].any() and not out.held[:, 0].any()
    assert (np.diff(out.departure, axis=1) >= -1e-9).all()
    assert (np.diff(out.extra_delay, axis=1) >= -1e-6).all()
    assert (np.diff(out.completed, axis=1) >= 0).all()


def test_a_late_truck_is_not_an_equally_late_delivery():
    op = build(todays_specs()[4])  # 12 idle minutes planned at the hub
    futures = sample(op, 400, 2)
    out = simulate(op, futures, [Plan.leave_now(), Plan(1e6, everything(op))], keep_deliveries=True)
    shift = np.nanmean(out.delivered[..., 1] - out.delivered[..., 0])
    assert out.held[:, 1].mean() > 5
    assert shift < 0.25 * out.held[:, 1].mean()


def test_changing_a_product_does_not_change_the_traffic():
    op = build(todays_specs()[0])
    slower = op.with_prep_scaled(2)
    a, b = sample(op, 50, 7), sample(slower, 50, 7)
    for name in ("trip", "traffic", "unload", "leg", "service"):
        np.testing.assert_array_equal(getattr(a, name), getattr(b, name))
    np.testing.assert_allclose(b.prep, 2 * a.prep)


def test_an_order_needs_all_its_products(worked_operation):
    milk = worked_operation.products[0]
    second = replace(milk, id="eggs", prep=Tri(8, 8, 8))
    op = replace(worked_operation, products=(milk, second), warehouse=Warehouse(2, 0.5))
    wanted = everything(op)
    out = simulate(op, sample(op, 1, 0), [Plan.leave_now(), Plan(6, wanted), Plan(9, wanted)])
    assert out.completed[0].tolist() == [0, 0, 1]
    assert out.missed_pursued[0].tolist() == [False, True, False]


def test_one_picker_prepares_products_one_after_another(worked_operation):
    milk = worked_operation.products[0]
    op = replace(worked_operation, products=(milk, replace(milk, id="eggs", order_id="order-B")))
    trace = des.run(op, sample(op, 1, 0), Plan(1e6, everything(op)))
    assert trace.loaded == {"milk": 5.0, "eggs": 9.5}


def test_triangular_quantiles():
    t = Tri(2, 4, 8)
    u = np.linspace(0, 1, 200_001)
    x = t.quantile(u)
    assert (x[0], x[-1]) == (2, 8)
    assert x.mean() == pytest.approx(t.mean, abs=1e-3)
    with pytest.raises(ValueError):
        Tri(3, 2, 5)
