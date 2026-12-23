import { BarChart, CustomChart, LineChart, ScatterChart } from "echarts/charts";
import { AriaComponent, GridComponent, MarkLineComponent, TooltipComponent } from "echarts/components";
import * as echarts from "echarts/core";
import type { EChartsCoreOption } from "echarts/core";
import { SVGRenderer } from "echarts/renderers";
import { useEffect, useRef } from "react";

echarts.use([
  BarChart, CustomChart, LineChart, ScatterChart, AriaComponent, GridComponent, MarkLineComponent,
  TooltipComponent, SVGRenderer,
]);

export const INK = "#14212b";
export const MUTED = "#55636f";
export const LINE = "#d5dce2";
export const BLUE = "#0b4ea2";
export const YELLOW = "#ffc917";
export const LATE = "#d23f12";

export const axisText = { color: MUTED, fontFamily: "Barlow", fontSize: 13 };
export const tooltip = {
  backgroundColor: "#fff",
  borderColor: LINE,
  padding: [8, 12],
  textStyle: { color: INK, fontFamily: "Barlow", fontSize: 14 },
};

export function Chart(props: {
  option: EChartsCoreOption;
  height: number;
  label: string;
  onPick?: (index: number) => void;
}) {
  const box = useRef<HTMLDivElement>(null);
  const chart = useRef<echarts.ECharts | null>(null);
  const pick = useRef(props.onPick);
  pick.current = props.onPick;

  useEffect(() => {
    const made = echarts.init(box.current!, null, { renderer: "svg" });
    chart.current = made;
    // Anywhere in a column counts as a click on that column.
    made.getZr().on("click", (e) => {
      for (let grid = 0; pick.current && grid < 3; grid++) {
        try {
          if (made.containPixel({ gridIndex: grid }, [e.offsetX, e.offsetY])) {
            pick.current(made.convertFromPixel({ gridIndex: grid }, [e.offsetX, e.offsetY])[0]);
            return;
          }
        } catch {
          return; // no such grid
        }
      }
    });
    const observer = new ResizeObserver(() => made.resize());
    observer.observe(box.current!);
    return () => {
      observer.disconnect();
      made.dispose();
    };
  }, []);

  useEffect(() => {
    chart.current?.setOption(props.option, { notMerge: true });
  }, [props.option]);

  return <div ref={box} role="img" aria-label={props.label} style={{ height: props.height, width: "100%" }} />;
}
