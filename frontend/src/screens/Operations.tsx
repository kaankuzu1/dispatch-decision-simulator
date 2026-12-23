import { useState } from "react";
import { api, type Operation } from "../api";
import { clock, number, percent, plural, waitLabel } from "../format";
import { WaitStrip } from "../parts/WaitStrip";

export function Operations(props: {
  operation: Operation;
  onOpen: (truck: string) => void;
  onChanged: () => void;
}) {
  const { operation } = props;
  const [error, setError] = useState("");
  const trucks = operation.trucks;
  const orders = trucks.reduce((n, t) => n + t.orders, 0);
  const missing = trucks.reduce((n, t) => n + t.missing, 0);
  const open = trucks.filter((t) => t.missing > 0 && !t.decision);

  const clear = () =>
    api.clearDecisions().then(props.onChanged, (e: Error) => setError(e.message));

  return (
    <main className="page">
      <div className="page-head">
        <div>
          <h1>Trucks at the depot</h1>
          <p className="lead">
            It is {clock(operation.now)}. {plural(trucks.length, "truck")} leave between{" "}
            {clock(trucks[0].departure)} and {clock(trucks[trucks.length - 1].departure)}.
          </p>
        </div>
        <dl className="totals">
          <div>
            <dt>Ready orders</dt>
            <dd>{orders - missing}</dd>
          </div>
          <div>
            <dt>Incomplete orders</dt>
            <dd>{missing}</dd>
          </div>
          <div className={open.length ? "wants" : ""}>
            <dt>Trucks to decide</dt>
            <dd>{open.length}</dd>
          </div>
        </dl>
      </div>
      {error && <p className="error" role="alert">{error}</p>}

      <ol className="board">
        <li className="board-row board-header" aria-hidden="true">
          <span>Departure</span>
          <span>Truck</span>
          <span>Orders ready</span>
          <span className="board-scale">
            <span>Missing</span>
            <span className="scale">
              {[0, 5, 10, 15].map((m) => (
                <i key={m} style={{ left: `${(m / 15) * 100}%` }}>{m === 15 ? "15 min" : m}</i>
              ))}
            </span>
          </span>
          <span>Recommendation</span>
          <span />
        </li>
        {trucks.map((t) => {
          const chosen = t.options[t.recommendation.wait];
          const waiting = t.missing > 0 && !t.decision;
          return (
            <li key={t.id} className={`board-row${waiting ? " needs" : ""}`}>
              <span className="board-time">{clock(t.departure)}</span>
              <span>
                <b>{t.id}</b>
                <small>{t.hub}, {plural(t.vans, "van")}</small>
              </span>
              <span>
                <b>{t.orders - t.missing} of {t.orders}</b>
                <small>{t.missing ? `${t.missing} incomplete` : "all complete"}</small>
              </span>
              <span>
                {t.missing ? (
                  <WaitStrip products={t.products} wait={t.recommendation.wait} max={operation.max_wait} />
                ) : (
                  <small>Nothing missing</small>
                )}
              </span>
              <span>
                <b className={`plate${t.recommendation.wait ? "" : " plain"}`}>{t.recommendation.action}</b>
                <small>
                  {t.missing === 0
                    ? "No decision needed"
                    : t.recommendation.wait
                      ? `Completes ${number(chosen.expected_completed)} of ${t.missing} on average, ${percent(chosen.risk)} risk`
                      : t.recommendation.stopped_by === "no_gain"
                        ? "Nothing arrives in time"
                        : "Waiting is over your risk limit"}
                </small>
              </span>
              <span className="board-action">
                {t.decision ? (
                  <>
                    <small>
                      Decided: <b>{waitLabel(t.decision.wait)}</b>
                      {t.decision.wait !== t.decision.recommended_wait && " (own choice)"}
                    </small>
                    <button className="quiet" onClick={() => props.onOpen(t.id)}>Change</button>
                  </>
                ) : (
                  <button className={t.missing ? "primary" : "quiet"} onClick={() => props.onOpen(t.id)}>
                    {t.missing ? "Decide" : "View"}
                  </button>
                )}
              </span>
            </li>
          );
        })}
      </ol>
      <div className="board-foot">
        <p className="key">
          <span className="key-range" /> when a product is likely to be on board (8 in 10 futures)
          <span className="key-wait" /> recommended wait
        </p>
        {trucks.some((t) => t.decision) && (
          <button className="quiet" onClick={clear}>Clear all decisions</button>
        )}
      </div>
    </main>
  );
}
