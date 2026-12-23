import { useEffect, useMemo, useState } from "react";
import { api, type Ask, type ProductChange, type Truck } from "../api";
import { clock, minutes, number, percent, plural, waitLabel } from "../format";
import { axisText, BLUE, Chart, INK, LATE, LINE, tooltip, YELLOW } from "../parts/Chart";

export type Settings = { max_risk: number; max_extra_delay: number; scenarios: number; seed: number };

const PLOT = { left: 52, right: 16 };

export function Decide(props: {
  truck: string;
  settings: Settings;
  onSettings: (s: Settings) => void;
  changes: ProductChange[];
  onChanges: (c: ProductChange[]) => void;
  wait: number | null;
  onWait: (w: number | null) => void;
  onDecided: () => void;
  onWatch: () => void;
}) {
  const { truck, settings, changes } = props;
  const [result, setResult] = useState<Truck | null>(null);
  const [error, setError] = useState("");
  const [saved, setSaved] = useState("");
  const ask: Ask = useMemo(() => ({ ...settings, products: changes }), [settings, changes]);

  useEffect(() => {
    const abort = new AbortController();
    const timer = setTimeout(() => {
      api.simulate(truck, ask, abort.signal).then(
        (r) => {
          setResult(r);
          setError("");
        },
        (e: Error) => e.name !== "AbortError" && setError(e.message),
      );
    }, 120);
    return () => {
      clearTimeout(timer);
      abort.abort();
    };
  }, [truck, ask]);
  useEffect(() => setSaved(""), [truck, ask, props.wait]);

  const option = useMemo(
    () => (result ? chart(result, settings.max_risk, props.wait ?? result.recommendation.wait) : null),
    [result, settings.max_risk, props.wait],
  );

  if (error && !result) return <main className="page"><p className="error" role="alert">{error}</p></main>;
  if (!result || !option) return <main className="page"><p className="lead">Simulating {truck}…</p></main>;

  const advised = result.recommendation.wait;
  const wait = props.wait ?? advised;
  const now = result.options[wait];
  const change = (id: string, part: Partial<ProductChange>) => {
    const current = result.products.find((p) => p.id === id)!;
    const next = { id, low: current.low, mode: current.mode, high: current.high, ...part };
    props.onChanges([...changes.filter((c) => c.id !== id), next]);
  };
  const decide = (chosen: number) =>
    api.decide({ ...ask, truck, wait: chosen }).then(
      (d) => {
        setSaved(`Saved: ${waitLabel(d.wait).toLowerCase()} for ${truck}.`);
        props.onDecided();
      },
      (e: Error) => setError(e.message),
    );

  if (result.missing === 0) {
    return (
      <main className="page">
        <h1>{truck} leaves at {clock(result.departure)}</h1>
        <p className="lead">All {result.orders} orders are complete, so there is nothing to wait for.</p>
      </main>
    );
  }

  return (
    <main className="page decide">
      <section className="decide-main">
        <h1>{truck} leaves at {clock(result.departure)}</h1>
        <p className="lead">
          {result.orders - result.missing} of {result.orders} orders are ready for {result.hub}. The hub plan has{" "}
          {result.hub_slack >= 0
            ? `${minutes(result.hub_slack)} of slack before the first van leaves.`
            : `no slack: the first van is due ${minutes(-result.hub_slack)} before unloading is expected to end.`}
        </p>

        <div className="wait-chart">
          <h2 style={{ top: 4 }}>Missing orders completed</h2>
          <h2 style={{ top: 146 }}>Risk of at least one more late customer</h2>
          <h2 style={{ top: 298 }}>Extra delay, customer-minutes</h2>
          <Chart
            option={option}
            height={430}
            onPick={(i) => props.onWait(Math.max(0, Math.min(result.options.length - 1, Math.round(i))))}
            label={`Orders completed, risk and extra delay for waits of 0 to 15 minutes. The table below the chart has the same numbers.`}
          />
          <label className="wait-slider">
            <span className="visually-hidden">Maximum wait in minutes</span>
            <input
              type="range" min={0} max={result.options.length - 1} step={1} value={wait}
              aria-valuetext={waitLabel(wait)}
              onChange={(e) => props.onWait(Number(e.target.value))}
            />
          </label>
        </div>

        <dl className="readout" aria-live="polite">
          <div className="readout-title">
            <dt>{wait === advised ? "Recommended" : "Your choice"}</dt>
            <dd>{waitLabel(wait)}</dd>
          </div>
          <div><dt>Orders completed</dt><dd>{number(now.expected_completed)} <small>of {result.missing}</small></dd></div>
          <div className={now.risk > settings.max_risk ? "over" : ""}>
            <dt>Risk of another late customer</dt>
            <dd>{percent(now.risk)} <small>{percent(now.risk_low)} to {percent(now.risk_high)}</small></dd>
          </div>
          <div className={now.expected_extra_delay > settings.max_extra_delay ? "over" : ""}>
            <dt>Extra delay, all customers</dt>
            <dd>{number(now.expected_extra_delay)} <small>min average, {number(now.p95_extra_delay)} in the worst 5%</small></dd>
          </div>
          <div><dt>Time held</dt><dd>{number(now.expected_hold)} <small>min average</small></dd></div>
          <div><dt>Waits in vain</dt><dd>{percent(now.failed_waiting)} <small>a product still misses the truck</small></dd></div>
        </dl>
        {wait > 0 && now.pursue.length === 0 && (
          <p className="note">No product is likely to be on board within {minutes(wait)}, so the truck would leave at once.</p>
        )}

        <details className="all-options">
          <summary>All 16 options as a table</summary>
          <div className="scroll">
            <table>
              <thead>
                <tr>
                  <th>Wait up to</th><th>Orders completed</th><th>Risk</th><th>Extra delay</th>
                  <th>Worst 5%</th><th>Held</th><th>In vain</th>
                </tr>
              </thead>
              <tbody>
                {result.options.map((o) => (
                  <tr key={o.wait} className={o.wait === advised ? "advised" : ""}>
                    <td>{o.wait} min</td><td>{number(o.expected_completed, 2)}</td><td>{percent(o.risk)}</td>
                    <td>{number(o.expected_extra_delay)} min</td><td>{number(o.p95_extra_delay)} min</td>
                    <td>{number(o.expected_hold)} min</td><td>{percent(o.failed_waiting)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </details>
      </section>

      <aside className="decide-side">
        <section className="advice">
          <h2>Recommended action</h2>
          <p className="plate big">{result.recommendation.action}</p>
          {advised > 0 && <p className="advice-time">Leaves by {clock(result.departure + advised)}</p>}
          <p>{result.recommendation.reason}</p>
          <div className="actions">
            <button className="primary" onClick={() => decide(advised)}>Accept recommendation</button>
            {wait !== advised && (
              <button className="quiet" onClick={() => decide(wait)}>
                Decide myself: {waitLabel(wait).toLowerCase()}
              </button>
            )}
            <button className="quiet" onClick={props.onWatch}>Watch on the map</button>
          </div>
          <p className="saved" role="status">{saved}</p>
          {error && <p className="error" role="alert">{error}</p>}
        </section>

        <section>
          <h2>Your limits</h2>
          <label className="field">
            <span>Risk tolerance <output>{percent(settings.max_risk)}</output></span>
            <input
              type="range" min={0} max={50} step={1} value={Math.round(settings.max_risk * 100)}
              onChange={(e) => props.onSettings({ ...settings, max_risk: Number(e.target.value) / 100 })}
            />
            <small>Highest accepted chance that waiting makes at least one more customer late.</small>
          </label>
          <label className="field">
            <span>Extra delay limit <output>{settings.max_extra_delay} min</output></span>
            <input
              type="range" min={0} max={100} step={5} value={settings.max_extra_delay}
              onChange={(e) => props.onSettings({ ...settings, max_extra_delay: Number(e.target.value) })}
            />
            <small>Average minutes past the delivery window, added up over all customers.</small>
          </label>
        </section>

        <section>
          <h2>Missing products</h2>
          <p className="hint">Minutes after {clock(result.departure)} until each product is ready.</p>
          <table className="products">
            <thead><tr><th>Product</th><th>Earliest</th><th>Likely</th><th>Latest</th></tr></thead>
            <tbody>
              {result.products.map((p) => (
                <tr key={p.id}>
                  <th scope="row">{p.name}<small>{p.order}</small></th>
                  {(["low", "mode", "high"] as const).map((k) => (
                    <td key={k}>
                      <MinuteInput
                        label={`${p.name}, ${{ low: "earliest", mode: "likely", high: "latest" }[k]}`}
                        value={p[k]}
                        onChange={(v) => change(p.id, ordered(p, k, v))}
                      />
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
          {changes.length > 0 && (
            <button className="quiet" onClick={() => props.onChanges([])}>Reset products</button>
          )}
        </section>

        <p className="hint">
          {plural(result.simulations, "simulation")}
          {result.milliseconds > 0 && ` in ${number(result.milliseconds, 0)} ms`}: the same{" "}
          {number(settings.scenarios, 0)} possible futures for each of the 16 waits.
        </p>
      </aside>
    </main>
  );
}

/** Moving one estimate past its neighbour takes the neighbour along. */
function ordered(p: ProductChange, key: "low" | "mode" | "high", value: number) {
  if (key === "low") return { low: value, mode: Math.max(value, p.mode), high: Math.max(value, p.high) };
  if (key === "high") return { low: Math.min(value, p.low), mode: Math.min(value, p.mode), high: value };
  return { low: Math.min(value, p.low), mode: value, high: Math.max(value, p.high) };
}

function MinuteInput(props: { label: string; value: number; onChange: (v: number) => void }) {
  const [text, setText] = useState(String(props.value));
  useEffect(() => setText(String(props.value)), [props.value]);
  return (
    <input
      type="number" min={0} max={60} step={0.5} value={text} aria-label={props.label}
      onChange={(e) => {
        setText(e.target.value);
        const value = Number(e.target.value);
        if (e.target.value !== "" && value >= 0 && value <= 60) props.onChange(value);
      }}
      onBlur={() => setText(String(props.value))}
    />
  );
}

function chart(t: Truck, maxRisk: number, wait: number) {
  const waits = t.options.map((o) => String(o.wait));
  const riskTop = Math.max(0.1, maxRisk * 1.4, ...t.options.map((o) => o.risk_high));
  const grids = [
    { top: 34, height: 100 },
    { top: 176, height: 110 },
    { top: 328, height: 62 },
  ].map((g) => ({ ...g, ...PLOT }));
  const colour = (o: { wait: number }, on: string, off: string) => (o.wait === wait ? on : off);
  return {
    animationDuration: 250,
    grid: grids,
    tooltip: {
      ...tooltip,
      trigger: "axis",
      formatter: (items: { dataIndex: number }[]) => {
        const o = t.options[items[0].dataIndex];
        return `<b>${waitLabel(o.wait)}</b><br>${number(o.expected_completed, 2)} of ${t.missing} orders completed<br>${percent(o.risk)} risk of another late customer<br>${number(o.expected_extra_delay)} min extra delay`;
      },
    },
    axisPointer: { link: [{ xAxisIndex: "all" }], type: "shadow" },
    xAxis: grids.map((_, i) => ({
      type: "category", gridIndex: i, data: waits, axisTick: { show: false },
      axisLine: { lineStyle: { color: LINE } }, axisPointer: { type: "shadow" },
      axisLabel: { ...axisText, show: i === 2, color: INK },
    })),
    yAxis: [
      { gridIndex: 0, min: 0, max: t.missing, interval: Math.max(1, Math.ceil(t.missing / 3)), axisLabel: axisText },
      {
        gridIndex: 1, min: 0, max: riskTop, splitNumber: 3,
        axisLabel: { ...axisText, formatter: (v: number) => `${Math.round(v * 100)}%`, showMaxLabel: false },
      },
      { gridIndex: 2, min: 0, splitNumber: 2, axisLabel: axisText },
    ].map((a) => ({ type: "value", splitLine: { lineStyle: { color: "#e8edf0" } }, ...a })),
    series: [
      {
        type: "bar", xAxisIndex: 0, yAxisIndex: 0, barWidth: "62%",
        data: t.options.map((o) => ({
          value: o.expected_completed,
          itemStyle: { color: colour(o, BLUE, "#a9c1de"), borderRadius: [2, 2, 0, 0] },
        })),
      },
      {
        type: "custom", xAxisIndex: 1, yAxisIndex: 1, silent: true,
        data: t.options.map((o) => [o.wait, o.risk_low, o.risk_high]),
        renderItem: (_: unknown, a: { value: (i: number) => number; coord: (p: number[]) => number[] }) => {
          const [x, top] = a.coord([a.value(0), a.value(2)]);
          const [, bottom] = a.coord([a.value(0), a.value(1)]);
          return { type: "line", shape: { x1: x, x2: x, y1: top, y2: bottom }, style: { stroke: "#e9a58f", lineWidth: 6 } };
        },
      },
      {
        type: "line", xAxisIndex: 1, yAxisIndex: 1, symbol: "circle", showAllSymbol: true,
        lineStyle: { color: LATE, width: 2 },
        data: t.options.map((o) => ({
          value: o.risk, symbolSize: o.wait === wait ? 12 : 6,
          itemStyle: { color: LATE, borderColor: "#fff", borderWidth: o.wait === wait ? 2 : 0 },
        })),
        markLine: {
          symbol: "none", silent: true, animation: false,
          lineStyle: { color: INK, type: "dashed", width: 1.5 },
          label: {
            formatter: `Your limit ${percent(maxRisk)}`, position: "insideStartTop",
            color: INK, fontFamily: "Barlow", fontSize: 13, fontWeight: 600,
          },
          data: [{ yAxis: maxRisk }],
        },
      },
      {
        type: "bar", xAxisIndex: 2, yAxisIndex: 2, barWidth: "62%",
        data: t.options.map((o) => ({
          value: o.expected_extra_delay,
          itemStyle: { color: colour(o, INK, "#b4bec6"), borderRadius: [2, 2, 0, 0] },
        })),
      },
      // The recommended wait, through all three panels.
      ...[0, 1, 2].map((i) => ({
        type: "line", xAxisIndex: i, yAxisIndex: i, data: [], silent: true,
        markLine: {
          symbol: "none", silent: true, animation: false, z: 0,
          label: { show: false }, lineStyle: { color: YELLOW, width: 5, type: "solid", opacity: 0.9 },
          data: [{ xAxis: t.recommendation.wait }],
        },
      })),
    ],
  };
}
