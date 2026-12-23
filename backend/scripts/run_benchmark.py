"""Compare the dispatch strategies and write results/ (tables, CSV, charts).

    cd backend && uv run python -m scripts.run_benchmark

Every strategy faces the same operations and the same futures. The simulator
decides on 1,000 futures of its own and is scored on others it never saw.
"""

from __future__ import annotations

import argparse
import json
import multiprocessing
import platform
import time
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from dispatchsim import des
from dispatchsim.engine import simulate
from dispatchsim.experiments import (
    Config, ForecastError, by_hub_buffer, rows_to_csv, run, summary,
)
from dispatchsim.model import Plan
from dispatchsim.operations import Spec, build, random_specs, specs_to_csv
from dispatchsim.optimize import evaluate_waits, optimize, recommend
from dispatchsim.sampling import sample
from dispatchsim.strategies import STRATEGIES, buffer_based, fixed_wait

OUT = Path(__file__).resolve().parents[2] / "results"
SEED = 2026
RISKS = [0, 0.01, 0.02, 0.03, 0.05, 0.07, 0.1, 0.15, 0.2, 0.25, 0.3, 0.4, 0.5, 0.7, 1.0]
FIXED = list(range(16))
MARGINS = list(range(-10, 13))
FAMILIES = {"simulator": RISKS, "fixed": FIXED, "buffer": MARGINS}
COLOURS = {
    "simulator": "#0b4ea2", "buffer": "#c2410c", "fixed": "#7a8794", "everything": "#14212b",
    "immediate": "#a3adb6", "oracle": "#0b7a53",
}


def sweep_one(job: tuple[Spec, int, int]) -> np.ndarray:
    """(setting, [completed, risk, newly late, extra delay]) for every setting of every family."""
    spec, index, count = job
    op = build(spec)
    options = evaluate_waits(op, sample(op, 1000, np.random.SeedSequence([SEED, index, 4])))
    plans = [optimize(options, r, 1e9).plan for r in RISKS]
    plans += [fixed_wait(op, m) for m in FIXED] + [buffer_based(op, m) for m in MARGINS]
    futures = sample(op, count, np.random.SeedSequence([SEED, index, 3]))
    out = simulate(op, futures, [Plan.leave_now(), *plans])
    return np.stack([
        out.completed[:, 1:].mean(0), (out.newly_late[:, 1:] > 0).mean(0),
        out.newly_late[:, 1:].mean(0), out.extra_delay[:, 1:].mean(0),
    ], axis=1)


def split(table: np.ndarray) -> dict[str, np.ndarray]:
    parts, at = {}, 0
    for name, settings in FAMILIES.items():
        parts[name] = table[..., at : at + len(settings), :]
        at += len(settings)
    return parts


def at_same(curve: np.ndarray, x: int, y: int, target: float) -> float:
    """Read column y off a trade-off curve where column x equals target."""
    order = np.argsort(curve[:, x], kind="stable")
    return float(np.interp(target, curve[order, x], curve[order, y]))


def matched(sweeps: np.ndarray, missing: float) -> dict:
    """Take each simple rule as it comes, then set the simulator to the same average risk
    (does it complete more?) and to the same completion (does it delay fewer?).
    """
    rng = np.random.default_rng(SEED)
    n = len(sweeps)
    defaults = {"fixed": FIXED.index(5), "buffer": MARGINS.index(0)}

    def measure(rows: np.ndarray) -> dict[str, tuple[np.ndarray, float, float, float, float]]:
        curves = split(sweeps[rows].mean(axis=0))
        me = curves["simulator"]
        out = {}
        for rule, at in defaults.items():
            it = curves[rule][at]
            out[rule] = (it, at_same(me, 1, 0, it[1]), *(at_same(me, 0, y, it[0]) for y in (1, 2, 3)))
        return out

    boots = [measure(rng.integers(0, n, n)) for _ in range(500)]
    report = {}
    for rule, (it, done, risk, newly, extra) in measure(np.arange(n)).items():
        gain = [b[rule][1] / b[rule][0][0] - 1 for b in boots]
        less = [1 - b[rule][3] / b[rule][0][2] for b in boots]
        report[rule] = {
            "same_risk": {
                "risk": it[1], "rule_completed": it[0] / missing, "simulator_completed": done / missing,
                "gain": done / it[0] - 1, "gain_95": np.quantile(gain, [0.025, 0.975]).tolist(),
            },
            "same_completion": {
                "completed": it[0] / missing, "rule_risk": it[1], "simulator_risk": risk,
                "rule_newly_late": it[2], "simulator_newly_late": newly,
                "rule_extra_delay": it[3], "simulator_extra_delay": extra,
                "reduction": 1 - newly / it[2], "reduction_95": np.quantile(less, [0.025, 0.975]).tolist(),
            },
        }
    return report


def simple_wins(rows: list, sweeps: np.ndarray) -> dict:
    """How often a simple rule is at least as good on both counts and better on one."""
    table: dict[str, dict] = {}
    for r in rows:
        table.setdefault(r.operation, {})[r.strategy] = r
    ops = list(table.values())
    report = {}
    for rule in ("immediate", "fixed", "everything", "buffer"):
        def verdict(op: dict) -> str:
            gain = op[rule].completed - op["simulator"].completed
            harm = op[rule].newly_late - op["simulator"].newly_late
            if gain >= -0.02 and harm <= 0.02:
                return "better" if gain > 0.05 or harm < -0.05 else "same"
            if gain <= 0.02 and harm >= -0.02:
                return "worse"
            return "trade"

        verdicts = [verdict(op) for op in ops]
        report[rule] = {k: verdicts.count(k) / len(ops) for k in ("better", "same", "worse", "trade")}
    # What one additional late customer is worth, in completed orders, decides the winner.
    prices = [0, 0.1, 0.25, 0.5, 1, 2, 5, 10]
    names = [s for s in ("immediate", "fixed", "everything", "buffer", "simulator")]
    value = {
        p: {s: float(np.mean([op[s].completed - p * op[s].newly_late for op in ops])) for s in names}
        for p in prices
    }
    # The same question when every family may pick its best setting for that price.
    curves = split(sweeps.mean(axis=0))

    def tuned(price: float) -> dict:
        best = {}
        for rule, c in curves.items():
            worth = c[:, 0] - price * c[:, 2]
            best[rule] = {"setting": FAMILIES[rule][int(worth.argmax())], "value": float(worth.max())}
        return best

    report["price_of_a_late_customer"] = [
        {"price": p, "winner": max(v, key=v.get), "value": v, "tuned": tuned(p)} for p, v in value.items()
    ]
    return report


def timing() -> dict:
    ops = [build(s) for s in random_specs(120, SEED + 1)]
    took = []
    for i, op in enumerate(ops):
        begun = time.perf_counter()
        recommend(op, evaluate_waits(op, sample(op, 1000, i)))
        took.append((time.perf_counter() - begun) * 1000)
    took = took[10:]
    op = ops[0]
    futures = sample(op, 40, 0)
    begun = time.perf_counter()
    for s in range(40):
        des.run(op, futures.pick(s), Plan.leave_now())
    event = (time.perf_counter() - begun) / 40 * 1000
    return {
        "machine": f"{platform.machine()}, Python {platform.python_version()}, one process",
        "decisions": len(took), "median_ms": float(np.median(took)),
        "p95_ms": float(np.quantile(took, 0.95)), "max_ms": float(max(took)),
        "simpy_ms_per_run": event, "simpy_seconds_per_decision": event * 16,
    }


def charts(report: dict) -> None:
    table, errors = report["summary"], report["forecast_errors"]
    plt.rcParams.update({
        "font.size": 11, "axes.spines.top": False, "axes.spines.right": False,
        "axes.edgecolor": "#a3adb6", "axes.labelcolor": "#14212b", "axes.titlelocation": "left",
        "axes.titleweight": "bold", "axes.grid": True, "grid.color": "#e6eaee", "figure.dpi": 150,
    })
    names = {"simulator": "Simulator", "fixed": "Fixed Wait", "buffer": "Buffer-Based"}
    fig, ax = plt.subplots(figsize=(8, 4.8))
    for rule, points in report["curves"].items():
        points = sorted(points, key=lambda p: (p["risk"], p["completed"]))
        ax.plot([p["risk"] * 100 for p in points], [p["completed"] * 100 for p in points], "o-", ms=3.5,
                lw=2.4 if rule == "simulator" else 1.6, color=COLOURS[rule], label=names[rule])
    for row in table:
        if row["strategy"] in ("simulator", "fixed", "buffer", "everything"):
            x, y = row["risk"] * 100, row["missing_completed"] * 100
            ax.plot(x, y, "D", color=COLOURS[row["strategy"]], ms=8, mec="white", zorder=5,
                    label="Wait for Everything" if row["strategy"] == "everything" else None)
    ax.set(xlabel="Trucks where waiting made at least one more customer late (%)",
           ylabel="Missing orders completed (%)",
           title="More orders for the same risk (diamonds: default settings)")
    ax.legend(frameon=False, loc="lower right")
    fig.tight_layout()
    fig.savefig(OUT / "tradeoff.png")

    fig, axes = plt.subplots(1, 2, figsize=(9.5, 4.6))
    for ax, key, label in ((axes[0], "prep", "Real preparation time / forecast"),
                           (axes[1], "traffic", "Real traffic delay / forecast")):
        for rule in ("simulator", "buffer"):
            points = errors[key]
            ax.plot([p["factor"] for p in points], [p[rule]["risk"] * 100 for p in points], "o-",
                    color=COLOURS[rule], label=f"{names[rule]}: risk")
            ax.plot([p["factor"] for p in points], [p[rule]["missing_completed"] * 100 for p in points],
                    "o--", color=COLOURS[rule], alpha=0.55, label=f"{names[rule]}: completed")
        ax.axvline(1, color="#a3adb6", lw=1)
        ax.set(xlabel=label, ylim=(0, None))
    axes[0].set_ylabel("%")
    axes[0].set_title("When the forecasts are wrong")
    fig.legend(*axes[1].get_legend_handles_labels(), frameon=False, fontsize=10, ncol=4, loc="lower center")
    fig.tight_layout(rect=(0, 0.07, 1, 1))
    fig.savefig(OUT / "forecast_errors.png")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--operations", type=int, default=1000)
    parser.add_argument("--futures", type=int, default=300)
    parser.add_argument("--error-operations", type=int, default=250)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--charts-only", action="store_true", help="redraw from results/benchmark.json")
    args = parser.parse_args()
    OUT.mkdir(exist_ok=True)
    if args.charts_only:
        return charts(json.loads((OUT / "benchmark.json").read_text()))

    speed = timing()  # first, while nothing else is running
    print("timing", speed, flush=True)
    specs = random_specs(args.operations, SEED)
    everyone = (*STRATEGIES, "oracle")
    config = Config(strategies=everyone, futures=args.futures, seed=SEED)
    rows = run(specs, config, args.workers)
    table = summary(rows, config.max_risk)
    for r in table:
        print({k: round(v, 3) if isinstance(v, float) else v for k, v in r.items()}, flush=True)

    with ProcessPoolExecutor(args.workers, mp_context=multiprocessing.get_context("spawn")) as pool:
        jobs = [(s, i, args.futures) for i, s in enumerate(specs)]
        sweeps = np.stack(list(pool.map(sweep_one, jobs, chunksize=8)))
    missing = sum(len({p.order_id for p in s.products}) for s in specs) / len(specs)

    fewer = specs[: args.error_operations]
    errors: dict[str, list] = {}
    for key, factors in (("prep", (0.5, 0.75, 1, 1.25, 1.5, 2)), ("traffic", (0.5, 1, 1.5, 2)),
                         ("prep_noise", (0, 0.2, 0.4, 0.6))):
        errors[key] = []
        for factor in factors:
            wrong = replace(config, strategies=("buffer", "simulator", "oracle"),
                            error=ForecastError(**{key: factor}))
            result = {r["strategy"]: r for r in summary(run(fewer, wrong, args.workers), 0.05)}
            errors[key].append({"factor": factor} | {
                s: {k: r[k] for k in ("missing_completed", "risk", "newly_late_per_truck", "extra_delay",
                                      "failed_waiting", "over_limit")}
                for s, r in result.items()
            })
        print(key, "done", flush=True)

    curves = {
        rule: [{"setting": s, "completed": c[0] / missing, "risk": c[1], "newly_late": c[2], "extra_delay": c[3]}
               for s, c in zip(FAMILIES[rule], curve.tolist())]
        for rule, curve in split(sweeps.mean(axis=0)).items()
    }
    report = {
        "settings": vars(args) | {"seed": SEED, "max_risk": config.max_risk, "scenarios": config.scenarios,
                                  "missing_orders_per_truck": missing},
        "summary": table, "by_hub_buffer": by_hub_buffer(rows, config.max_risk),
        "matched": matched(sweeps, missing), "simple_rules": simple_wins(rows, sweeps),
        "forecast_errors": errors, "curves": curves, "timing": speed,
    }
    (OUT / "benchmark.json").write_text(json.dumps(report, indent=1) + "\n")
    (OUT / "benchmark_results.csv").write_text(rows_to_csv(rows))
    (OUT / "benchmark_operations.csv").write_text(specs_to_csv(specs))
    charts(report)
    print(json.dumps({k: report[k] for k in ("matched", "simple_rules")}, indent=1))


if __name__ == "__main__":
    main()
