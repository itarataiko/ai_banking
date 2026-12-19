import { useMemo, useRef, useState } from "react";

import { count, usd } from "../format";

interface Day {
  day: string;
  cost: number;
  tokens: number;
  users: { user_id: string; cost: number }[];
}

const W = 720;
const H = 200;
const PAD = { top: 12, right: 8, bottom: 26, left: 56 };

function niceMax(v: number): number {
  if (v <= 0) return 0.01;
  const exp = 10 ** Math.floor(Math.log10(v));
  const step = [1, 2, 2.5, 5, 10].find((s) => s * exp >= v) ?? 10;
  return step * exp;
}

/** Model spend per day: one series, so no legend; hover or focus a bar for its breakdown. */
export function SpendChart({ days }: { days: Day[] }) {
  const [active, setActive] = useState<number | null>(null);
  const box = useRef<HTMLDivElement>(null);
  const max = useMemo(() => niceMax(Math.max(0, ...days.map((d) => d.cost))), [days]);
  if (days.length === 0) {
    return <p className="muted">No model calls in this period.</p>;
  }
  const plotW = W - PAD.left - PAD.right;
  const plotH = H - PAD.top - PAD.bottom;
  const slot = plotW / days.length;
  const barW = Math.max(2, Math.min(28, slot - 2));
  const y = (v: number) => PAD.top + plotH - (v / max) * plotH;
  const ticks = [0, max / 2, max];
  const labelEvery = Math.ceil(days.length / 8);
  const shown = active === null ? null : days[active];

  return (
    <div ref={box} style={{ position: "relative" }}>
      <svg
        className="chart"
        viewBox={`0 0 ${W} ${H}`}
        role="img"
        aria-label={`Model spend per day, ${days.length} days, highest ${usd(
          Math.max(...days.map((d) => d.cost)),
        )}`}
        onMouseLeave={() => setActive(null)}
      >
        {ticks.map((t) => (
          <g key={t}>
            <line className="grid" x1={PAD.left} x2={W - PAD.right} y1={y(t)} y2={y(t)} />
            <text x={PAD.left - 8} y={y(t) + 4} textAnchor="end">
              {usd(t)}
            </text>
          </g>
        ))}
        {days.map((d, i) => {
          const x = PAD.left + i * slot + (slot - barW) / 2;
          const top = y(d.cost);
          const h = Math.max(PAD.top + plotH - top, d.cost > 0 ? 1 : 0);
          const r = Math.min(4, barW / 2, h);
          // A bar with rounded top corners, anchored square to the baseline.
          const path = `M${x},${PAD.top + plotH} V${top + r} Q${x},${top} ${x + r},${top} H${
            x + barW - r
          } Q${x + barW},${top} ${x + barW},${top + r} V${PAD.top + plotH} Z`;
          return (
            <g key={d.day}>
              <rect
                x={PAD.left + i * slot}
                y={PAD.top}
                width={slot}
                height={plotH}
                fill="transparent"
                tabIndex={0}
                aria-label={`${d.day}: ${usd(d.cost)}, ${count(d.tokens)} tokens`}
                onMouseEnter={() => setActive(i)}
                onFocus={() => setActive(i)}
                onBlur={() => setActive(null)}
              />
              {h > 0 ? (
                <path className={`bar${active === i ? " active" : ""}`} d={path} pointerEvents="none" />
              ) : null}
              {i % labelEvery === 0 ? (
                <text x={PAD.left + i * slot + slot / 2} y={H - 8} textAnchor="middle">
                  {d.day.slice(5).replace("-", ".")}
                </text>
              ) : null}
            </g>
          );
        })}
      </svg>
      {shown && active !== null ? (
        <div
          className="tooltip"
          style={{
            left: `${((PAD.left + active * slot + slot / 2) / W) * 100}%`,
            top: `${(y(shown.cost) / H) * 100}%`,
          }}
        >
          <strong>{shown.day}</strong> {usd(shown.cost)}, {count(shown.tokens)} tokens
          {shown.users.slice(0, 4).map((u) => (
            <div key={u.user_id}>
              {u.user_id} {usd(u.cost)}
            </div>
          ))}
        </div>
      ) : null}
    </div>
  );
}

export type { Day };
