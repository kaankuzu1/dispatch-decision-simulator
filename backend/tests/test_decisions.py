import numpy as np
import pytest

from dispatchsim.experiments import Config, ForecastError, run, summary
from dispatchsim.model import Plan
from dispatchsim.operations import CsvError, build, random_specs, specs_from_csv, specs_to_csv, todays_specs
from dispatchsim.optimize import Option, evaluate_waits, optimize, recommend, wilson
from dispatchsim.sampling import sample
from dispatchsim.strategies import buffer_based


def option(wait, completed, risk, delay=0.0):
    return Option(wait, (), completed, (0, 0), risk, risk, risk, risk, delay, delay, 0, wait)


OPTIONS = [option(0, 0, 0), option(2, 1, 0.01), option(4, 2, 0.04), option(5, 2.01, 0.045), option(8, 3, 0.31)]


def test_optimizer_takes_the_most_orders_within_the_limit():
    assert optimize(OPTIONS, 0.05).wait == 4  # not 5: the extra 0.01 order is not worth a minute
    assert optimize(OPTIONS, 0.02).wait == 2
    assert optimize(OPTIONS, 0.0).wait == 0
    assert optimize(OPTIONS, 0.5).wait == 8


def test_optimizer_respects_the_delay_limit():
    options = [option(0, 0, 0), option(3, 1, 0.0, delay=4), option(6, 2, 0.0, delay=25)]
    assert optimize(options, 0.05, max_extra_delay=10).wait == 3
    assert optimize(options, 0.05, max_extra_delay=100).wait == 6


def test_raising_the_tolerance_never_completes_fewer():
    op = build(todays_specs()[0])
    options = evaluate_waits(op, sample(op, 500, 3))
    done = [optimize(options, r, 1e9).expected_completed for r in np.linspace(0, 1, 21)]
    assert done == sorted(done)


def test_recommendation_explains_itself():
    op = build(todays_specs()[0])
    options = evaluate_waits(op, sample(op, 1000, 42))
    advice = recommend(op, options, 0.05)
    assert advice.action == f"Wait up to {advice.option.wait} minutes"
    assert "additional late delivery" in advice.reason and advice.option.risk <= 0.05
    complete = build(todays_specs()[1])
    assert recommend(complete, evaluate_waits(complete, sample(complete, 50, 1))).action == "Dispatch now"


def test_buffer_rule_uses_the_planned_idle_time():
    op = build(todays_specs()[4])
    assert op.hub_slack == pytest.approx(12)
    assert buffer_based(op).cap in (11, 12)
    assert buffer_based(build(todays_specs()[5])).cap == 0


def test_wilson_interval():
    low, high = wilson(0.05, 1000)
    assert low == pytest.approx(0.0381, abs=2e-4) and high == pytest.approx(0.0653, abs=2e-4)
    assert wilson(0.0, 100)[0] == 0


def test_csv_round_trip():
    specs = [*todays_specs(), *random_specs(5, 1)]
    again = specs_from_csv(specs_to_csv(specs))
    assert again == specs
    assert build(again[-1]) == build(specs[-1])


@pytest.mark.parametrize("change, message", [
    (lambda t: t.replace("prep_mode", "mode"), "Missing column: prep_mode"),
    (lambda t: t.replace("T1,17:00", "T9,17:00"), "network must be one of"),
    (lambda t: t.replace("17:00", "soon"), "departure must look like"),
    (lambda t: t.replace("1,2,4", "5,2,4"), "prep_low <= prep_mode"),
    (lambda t: t.replace("1,2,4", "1,two,4"), "prep_mode must be a number"),
    (lambda t: t.splitlines()[0], "no operations"),
])
def test_csv_errors_say_what_is_wrong(change, message):
    with pytest.raises(CsvError, match=message):
        specs_from_csv(change(specs_to_csv(todays_specs()[:1])))


SMALL = Config(strategies=("immediate", "everything", "simulator", "oracle"), scenarios=200, futures=100, seed=9)


def outcomes(rows):
    return [(r.operation, r.strategy, r.wait_limit, r.completed, r.newly_late, r.extra_delay) for r in rows]


def test_experiments_repeat_exactly_with_the_same_seed():
    specs = random_specs(6, 9)
    first = outcomes(run(specs, SMALL))
    assert first == outcomes(run(specs, SMALL))
    assert first == outcomes(run(specs, SMALL, workers=2))
    assert random_specs(6, 9) == specs != random_specs(6, 10)


def test_strategy_scores_are_bounded_by_the_extremes():
    table = {s["strategy"]: s for s in summary(run(random_specs(12, 4), SMALL), 0.05)}
    assert table["immediate"]["missing_completed"] == table["immediate"]["risk"] == 0
    assert table["everything"]["missing_completed"] == 1
    assert table["oracle"]["risk"] == 0
    assert 0 < table["simulator"]["missing_completed"] <= table["oracle"]["missing_completed"] + 0.05


def test_wrong_forecasts_change_reality_not_the_plan():
    specs = random_specs(5, 3)
    right = run(specs, SMALL)
    slow = run(specs, Config(**{**SMALL.__dict__, "error": ForecastError(prep=2.0)}))
    pick = lambda rows: [r for r in rows if r.strategy == "simulator"]  # noqa: E731
    assert [r.wait_limit for r in pick(right)] == [r.wait_limit for r in pick(slow)]
    assert sum(r.completed for r in pick(slow)) < sum(r.completed for r in pick(right))


def test_leave_now_plan():
    assert Plan.leave_now() == Plan(0.0, frozenset())
