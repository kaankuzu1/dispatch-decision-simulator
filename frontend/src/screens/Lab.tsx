import { type ReactNode, useCallback, useEffect, useMemo, useState } from "react";
import { api, type Experiment, type ExperimentConfig, type Strategy, type StrategyScore } from "../api";
import { number, percent, plural } from "../format";
import { axisText, BLUE, Chart, INK, LINE, tooltip } from "../parts/Chart";

const COLOURS: Record<string, string> = {
  simulator: BLUE, buffer: "#c2410c", fixed: "#7a8794", everything: INK, immediate: "#a3adb6", oracle: "#0b7a53",
};
const START: ExperimentConfig = {
  strategies: ["immediate", "fixed", "everything", "buffer", "simulator", "oracle"],
  operations: 100, futures: 200, scenarios: 1000, max_risk: 0.05, fixed_minutes: 5, seed: 42,
  prep_error: 1, traffic_error: 1, prep_noise: 0,
};

export function Lab() {
  const [strategies, setStrategies] = useState<Strategy[]>([]);
  const [runs, setRuns] = useState<Experiment[]>([]);
  const [shown, setShown] = useState<number | null>(null);
  const [config, setConfig] = useState(START);
  const [file, setFile] = useState<{ name: string; text: string } | null>(null);
  const [error, setError] = useState("");

  const refresh = useCallback(
    () => api.experiments().then(setRuns, (e: Error) => setError(e.message)), [],
  );
  useEffect(() => {
    api.strategies().then(setStrategies, (e: Error) => setError(e.message));
    refresh();
  }, [refresh]);

  const running = runs.find((r) => r.status === "running");
  useEffect(() => {
    if (!running) return;
    const timer = setInterval(refresh, 400);
    return () => clearInterval(timer);
  }, [running?.id, refresh]);

  const run = runs.find((r) => r.id === shown) ?? runs[0];
  const set = <K extends keyof ExperimentConfig>(key: K, value: ExperimentConfig[K]) =>
    setConfig((c) => ({ ...c, [key]: value }));
  const start = () => {
    setError("");
    api.startExperiment({ ...config, ...(file ? { operations_csv: file.text } : {}) }).then(
      (e) => {
        setShown(e.id);
        return refresh();
      },
      (e: Error) => setError(e.message),
    );
  };

  return (
    <main className="page lab">
      <form className="lab-form" onSubmit={(e) => { e.preventDefault(); start(); }}>
        <h1>Compare strategies</h1>
        <p className="hint">Every strategy faces the same operations and is scored on the same futures.</p>

        <fieldset>
          <legend>Strategies</legend>
          {strategies.map((s) => (
            <label key={s.id} className="check">
              <input
                type="checkbox" checked={config.strategies.includes(s.id)}
                onChange={(e) => set("strategies", strategies.map((x) => x.id).filter((id) =>
                  id === s.id ? e.target.checked : config.strategies.includes(id)))}
              />
              <span><b>{s.name}</b><small>{s.id === "fixed" ? `Waits up to ${config.fixed_minutes} minutes for missing products.` : s.rule}</small></span>
            </label>
          ))}
        </fieldset>

        <fieldset>
          <legend>Operations</legend>
          {file ? (
            <p className="file">
              Using {file.name}
              <button type="button" className="quiet" onClick={() => setFile(null)}>Remove</button>
            </p>
          ) : (
            <Field label="Generated trucks" value={config.operations} min={1} max={1000} step={1} onChange={(v) => set("operations", v)} />
          )}
          <label className="upload">
            <span className="quiet button">Upload a CSV</span>
            <input
              type="file" accept=".csv,text/csv" className="visually-hidden"
              onChange={async (e) => {
                const picked = e.target.files?.[0];
                e.target.value = "";
                if (picked) setFile({ name: picked.name, text: await picked.text() });
              }}
            />
          </label>
          <a href={api.csv("template")} download="operations-template.csv">Download an example CSV</a>
          <Field label="Futures per truck" value={config.futures} min={20} max={1000} step={10} onChange={(v) => set("futures", v)} />
          <Field label="Random seed" value={config.seed} min={0} max={2147483647} step={1} onChange={(v) => set("seed", v)} />
        </fieldset>

        <fieldset>
          <legend>Rules</legend>
          <Field label="Risk tolerance" unit="%" value={Math.round(config.max_risk * 100)} min={0} max={100} step={1} onChange={(v) => set("max_risk", v / 100)} />
          <Field label="Fixed Wait" unit="min" value={config.fixed_minutes} min={0} max={60} step={1} onChange={(v) => set("fixed_minutes", v)} />
        </fieldset>

        <fieldset>
          <legend>Make the forecasts wrong</legend>
          <Field label="Real preparation time" unit="× forecast" value={config.prep_error} min={0.25} max={4} step={0.05} onChange={(v) => set("prep_error", v)} />
          <Field label="Real traffic delay" unit="× forecast" value={config.traffic_error} min={0} max={4} step={0.05} onChange={(v) => set("traffic_error", v)} />
          <Field label="Random error per product" value={config.prep_noise} min={0} max={1} step={0.05} onChange={(v) => set("prep_noise", v)} />
        </fieldset>

        <button className="primary" disabled={!!running}>{running ? "Running…" : "Run experiment"}</button>
        {error && <p className="error" role="alert">{error}</p>}
      </form>

      <section className="lab-results">
        {runs.length > 1 && (
          <label className="runs">
            Showing
            <select value={run?.id} onChange={(e) => setShown(Number(e.target.value))}>
              {runs.map((r) => (
                <option key={r.id} value={r.id}>
                  Experiment {r.id}: {plural(r.config.operations, "truck")}{r.source === "uploaded" ? " from CSV" : ""}, seed {r.config.seed}
                </option>
              ))}
            </select>
          </label>
        )}
        {!run && (
          <div className="empty">
            <h2>No experiments yet</h2>
            <p>Run one with the settings on the left. 100 trucks take a few seconds.</p>
          </div>
        )}
        {run?.status === "running" && (
          <div className="empty">
            <h2>Experiment {run.id} is running</h2>
            <progress value={run.progress} max={1} />
            <p>{Math.round(run.progress * run.config.operations)} of {plural(run.config.operations, "truck")}</p>
          </div>
        )}
        {run?.status === "failed" && (
          <div className="empty"><h2>Experiment {run.id} stopped before it finished</h2><p>Run it again to get results.</p></div>
        )}
        {run?.status === "done" && run.summary && <Results run={run} onReuse={() => { setConfig(run.config); setFile(null); }} />}
      </section>
    </main>
  );
}

function Field(props: { label: string; unit?: string; value: number; min: number; max: number; step: number; onChange: (v: number) => void }) {
  const [text, setText] = useState(String(props.value));
  useEffect(() => setText(String(props.value)), [props.value]);
  return (
    <label className="number">
      <span>{props.label}</span>
      <input
        type="number" required min={props.min} max={props.max} step={props.step} value={text}
        onChange={(e) => {
          setText(e.target.value);
          if (e.target.validity.valid) props.onChange(Number(e.target.value));
        }}
      />
      <small>{props.unit}</small>
    </label>
  );
}

function Results({ run, onReuse }: { run: Experiment; onReuse: () => void }) {
  const summary = run.summary!;
  const scatter = useMemo(() => scatterOption(summary), [summary]);
  const completed = useMemo(() => segmentOption(run, "missing_completed"), [run]);
  const risk = useMemo(() => segmentOption(run, "risk"), [run]);
  const c = run.config;
  const wrong = [
    c.prep_error !== 1 && `preparation ${c.prep_error}× forecast`,
    c.traffic_error !== 1 && `traffic ${c.traffic_error}× forecast`,
    c.prep_noise > 0 && `random product error ${c.prep_noise}`,
  ].filter(Boolean);
  return (
    <>
      <div className="lab-head">
        <div>
          <h2>Experiment {run.id}</h2>
          <p className="hint">
            {plural(c.operations, "truck")}, {plural(c.futures, "future")} each, {percent(c.max_risk)} risk tolerance,
            seed {c.seed}. Took {number(run.seconds ?? 0)} s.{wrong.length > 0 && ` Forecast errors: ${wrong.join(", ")}.`}
          </p>
        </div>
        <div className="actions">
          <a className="button quiet" href={api.csv(`${run.id}-results`)} download={`experiment-${run.id}-results.csv`}>Download results</a>
          <a className="button quiet" href={api.csv(`${run.id}-operations`)} download={`experiment-${run.id}-operations.csv`}>Download operations</a>
          {run.source === "generated" && <button className="quiet" onClick={onReuse}>Reuse settings</button>}
        </div>
      </div>

      <h3>Completed orders against risk</h3>
      <p className="hint">Up and to the left is better.</p>
      <Chart option={scatter} height={300} label="Share of missing orders completed against the risk of another late customer, per strategy. The table below has the numbers." />

      <div className="scroll">
        <table>
          <thead>
            <tr>
              <th>Strategy</th><th>Missing orders completed</th><th>All orders complete</th>
              <Th tip="Trucks where waiting made at least one more customer late">Risk</Th>
              <Th tip="Extra late customers per truck">New late</Th>
              <Th tip="Customer-minutes past the window, per truck">Extra delay</Th>
              <Th tip="The same in the worst 5% of futures">Worst 5%</Th>
              <Th tip="Held, but a product still missed the truck">In vain</Th>
              <th>Held</th>
              <Th tip="Share of trucks whose real risk was above the tolerance">Over limit</Th>
              <Th tip="Median time to decide">Decision</Th>
            </tr>
          </thead>
          <tbody>
            {summary.map((s) => (
              <tr key={s.strategy} className={s.strategy === "simulator" ? "advised" : ""}>
                <td><i className="swatch" style={{ background: COLOURS[s.strategy] }} />{s.name}</td>
                <td>{percent(s.missing_completed)}</td><td>{(s.order_completion * 100).toFixed(2)}%</td>
                <td>{percent(s.risk)}</td><td>{number(s.newly_late_per_truck, 2)}</td>
                <td>{number(s.extra_delay)} min</td><td>{number(s.p95_extra_delay)} min</td>
                <td>{percent(s.failed_waiting)}</td><td>{number(s.mean_hold)} min</td>
                <td>{percent(s.over_limit)}</td>
                <td>{s.strategy === "oracle" ? "–" : s.decision_ms < 0.1 ? "<0.1 ms" : `${number(s.decision_ms, 0)} ms`}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {run.segments && run.segments.length > 1 && (
        <div className="pair">
          <div>
            <h3>Completed, by slack at the hub</h3>
            <Chart option={completed} height={230} label="Missing orders completed by planned slack at the hub" />
          </div>
          <div>
            <h3>Risk, by slack at the hub</h3>
            <Chart option={risk} height={230} label="Risk by planned slack at the hub" />
          </div>
        </div>
      )}
    </>
  );
}

function Th({ tip, children }: { tip: string; children: ReactNode }) {
  return <th><abbr title={tip}>{children}</abbr></th>;
}

const percentAxis = {
  type: "value", min: 0, axisLabel: { ...axisText, formatter: (v: number) => `${Math.round(v * 100)}%` },
  splitLine: { lineStyle: { color: "#e8edf0" } }, nameTextStyle: axisText,
};

function scatterOption(summary: StrategyScore[]) {
  return {
    animationDuration: 250,
    grid: { left: 52, right: 130, top: 16, bottom: 44 },
    tooltip: {
      ...tooltip,
      formatter: ({ data }: { data: { row: StrategyScore } }) =>
        `<b>${data.row.name}</b><br>${percent(data.row.missing_completed)} of missing orders completed<br>${percent(data.row.risk)} risk<br>${number(data.row.newly_late_per_truck, 2)} new late customers per truck`,
    },
    xAxis: { ...percentAxis, name: "Risk of at least one more late customer", nameLocation: "middle", nameGap: 30 },
    yAxis: { ...percentAxis, max: 1 },
    series: [{
      type: "scatter", symbolSize: 16,
      data: summary.map((row) => ({
        value: [row.risk, row.missing_completed], row,
        itemStyle: { color: COLOURS[row.strategy], borderColor: "#fff", borderWidth: 2 },
        label: { show: true, position: "right", formatter: row.name, color: INK, fontFamily: "Barlow", fontSize: 14, fontWeight: 600 },
      })),
    }],
  };
}

function segmentOption(run: Experiment, key: "missing_completed" | "risk") {
  const segments = run.segments ?? [];
  const ids = (run.summary ?? []).map((s) => s.strategy).filter((s) => s !== "immediate");
  return {
    animationDuration: 250,
    grid: { left: 48, right: 12, top: 12, bottom: 28 },
    tooltip: { ...tooltip, trigger: "axis", valueFormatter: (v: number) => percent(v) },
    xAxis: {
      type: "category", data: segments.map((s) => s.label), axisLabel: { ...axisText, interval: 0 }, axisTick: { show: false },
      axisLine: { lineStyle: { color: LINE } },
    },
    yAxis: percentAxis,
    series: ids.map((id) => ({
      type: "line", name: run.summary!.find((s) => s.strategy === id)!.name, symbol: "circle", symbolSize: 7,
      lineStyle: { color: COLOURS[id], width: id === "simulator" ? 3 : 1.8, type: id === "oracle" ? "dashed" : "solid" },
      itemStyle: { color: COLOURS[id] },
      data: segments.map((s) => s.summary.find((r) => r.strategy === id)?.[key] ?? null),
    })),
  };
}
