import type { Product } from "../api";
import { number } from "../format";

/** When each missing product should be on board, on a 0 to 15 minute scale. */
export function WaitStrip(props: { products: Product[]; wait: number; max: number }) {
  const at = (minutes: number) => `${(Math.min(minutes, props.max) / props.max) * 100}%`;
  return (
    <div className="strip">
      {props.products.map((p) => {
        const [early, middle, late] = p.on_board;
        const beyond = early > props.max;
        return (
          <div className="strip-row" key={p.id}>
            <span className="strip-name">{p.name}</span>
            <span
              className="strip-lane"
              title={`${p.name}: probably on board between ${number(early)} and ${number(late)} minutes after the planned departure`}
            >
              {beyond ? (
                <span className="strip-beyond">about {number(middle, 0)} min</span>
              ) : (
                <>
                  <span className="strip-range" style={{ left: at(early), right: `calc(100% - ${at(late)})` }} />
                  {middle <= props.max && <span className="strip-middle" style={{ left: at(middle) }} />}
                </>
              )}
              <span className="strip-wait" style={{ left: at(props.wait) }} />
            </span>
          </div>
        );
      })}
    </div>
  );
}
