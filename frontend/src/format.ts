/** 1020 -> "17:00". Minutes after midnight. */
export function clock(minutes: number): string {
  const whole = Math.floor(minutes + 1e-6);
  const day = ((whole % 1440) + 1440) % 1440;
  return `${String(Math.floor(day / 60)).padStart(2, "0")}:${String(day % 60).padStart(2, "0")}`;
}

export function percent(share: number): string {
  const value = share * 100;
  if (value > 0 && value < 0.1) return "<0.1%";
  return `${value < 10 ? Number(value.toFixed(1)) : Math.round(value)}%`;
}

export function number(value: number, digits = 1): string {
  return Number(value.toFixed(digits)).toLocaleString("en-GB");
}

export function minutes(value: number): string {
  const shown = number(value);
  return `${shown} ${shown === "1" ? "minute" : "minutes"}`;
}

export function plural(count: number, one: string, many = `${one}s`): string {
  return `${number(count, 0)} ${count === 1 ? one : many}`;
}

export function waitLabel(wait: number): string {
  return wait === 0 ? "Dispatch now" : `Wait up to ${wait} min`;
}
