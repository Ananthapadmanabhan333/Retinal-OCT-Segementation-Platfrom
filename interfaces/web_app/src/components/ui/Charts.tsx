import { useId } from "react";
import {
  Area,
  AreaChart,
  CartesianGrid,
  Legend,
  Line,
  LineChart as RechartsLineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

type Series = { name: string; colour: string; points: { x: number; y: number }[]; dashed?: boolean };

/** Interactive Recharts performance / training line chart. */
export function LineChart({
  series,
  height = 230,
  xLabel,
  yLabel,
  yDomain,
  title,
  area = false,
}: {
  series: Series[];
  height?: number;
  xLabel: string;
  yLabel: string;
  yDomain?: [number, number];
  title: string;
  area?: boolean;
}) {
  const id = useId();
  const all = series.flatMap((s) => s.points).filter((p) => Number.isFinite(p.y));
  if (!all.length) {
    return (
      <div className="flex h-44 items-center justify-center rounded-xl border border-dashed border-line bg-porcelain/60 px-4 text-center text-xs text-muted">
        No metrics recorded yet for {title.toLowerCase()}.
      </div>
    );
  }

  // Merge series by x coordinate into Recharts rows.
  const byX = new Map<number, Record<string, number>>();
  for (const s of series) {
    for (const pt of s.points) {
      if (!Number.isFinite(pt.y)) continue;
      const row = byX.get(pt.x) ?? { x: pt.x };
      row[s.name] = Number(pt.y.toFixed(4));
      byX.set(pt.x, row);
    }
  }
  const rows = [...byX.values()].sort((a, b) => a.x! - b.x!);
  const ChartComp = area ? AreaChart : RechartsLineChart;

  return (
    <figure className="w-full" aria-label={title}>
      <div style={{ width: "100%", height }}>
        <ResponsiveContainer width="100%" height="100%">
          <ChartComp data={rows} margin={{ top: 8, right: 16, left: 4, bottom: 18 }}>
            <defs>
              {series.map((s, i) => (
                <linearGradient key={s.name} id={`${id}-g-${i}`} x1="0" y1="0" x2="0" y2="1">
                  <stop offset="5%" stopColor={s.colour} stopOpacity={0.22} />
                  <stop offset="95%" stopColor={s.colour} stopOpacity={0.0} />
                </linearGradient>
              ))}
            </defs>
            <CartesianGrid stroke="#ECEBF6" strokeDasharray="3 3" vertical={false} />
            <XAxis
              dataKey="x"
              tick={{ fontSize: 11, fill: "#77778F" }}
              axisLine={{ stroke: "#E7E6F4" }}
              tickLine={false}
              label={{ value: xLabel, position: "insideBottom", offset: -10, fontSize: 11, fill: "#77778F" }}
            />
            <YAxis
              domain={yDomain ?? ["auto", "auto"]}
              tick={{ fontSize: 11, fill: "#77778F" }}
              axisLine={false}
              tickLine={false}
              width={44}
              tickFormatter={(v: number) => (Math.abs(v) <= 2 ? v.toFixed(2) : v.toFixed(1))}
              label={{ value: yLabel, angle: -90, position: "insideLeft", offset: 10, fontSize: 11, fill: "#77778F" }}
            />
            <Tooltip
              contentStyle={{
                backgroundColor: "#10112F",
                border: "1px solid #272952",
                borderRadius: "10px",
                color: "#FFFFFF",
                fontSize: "12px",
                boxShadow: "0 12px 28px rgba(16,17,47,0.28)",
              }}
              itemStyle={{ color: "#E3E4F6" }}
              labelStyle={{ color: "#9395B8", marginBottom: 4 }}
              labelFormatter={(x) => `${xLabel}: ${x}`}
            />
            <Legend verticalAlign="top" align="right" height={28} iconType="circle" wrapperStyle={{ fontSize: "12px", color: "#444466" }} />
            {series.map((s, i) =>
              area ? (
                <Area
                  key={s.name}
                  type="monotone"
                  dataKey={s.name}
                  stroke={s.colour}
                  strokeWidth={2.2}
                  strokeDasharray={s.dashed ? "5 4" : undefined}
                  fill={`url(#${id}-g-${i})`}
                  dot={{ r: 2.5, fill: s.colour, strokeWidth: 0 }}
                  activeDot={{ r: 4.5, strokeWidth: 2, stroke: "#fff" }}
                  isAnimationActive
                  animationDuration={500}
                />
              ) : (
                <Line
                  key={s.name}
                  type="monotone"
                  dataKey={s.name}
                  stroke={s.colour}
                  strokeWidth={2.2}
                  strokeDasharray={s.dashed ? "5 4" : undefined}
                  dot={rows.length <= 24 ? { r: 2.5, fill: s.colour, strokeWidth: 0 } : false}
                  activeDot={{ r: 4.5, strokeWidth: 2, stroke: "#fff" }}
                  isAnimationActive
                  animationDuration={500}
                />
              ),
            )}
          </ChartComp>
        </ResponsiveContainer>
      </div>
    </figure>
  );
}

/** Circular radial gauge matching DICNN Dashboard Screen 2 Dice donut card. */
export function DiceGauge({
  value,
  label = "Validation Dice",
  sublabel,
}: {
  value: number | null | undefined;
  label?: string;
  sublabel?: string;
}) {
  const id = useId();
  const valid = value != null && Number.isFinite(value);
  const clamped = valid ? Math.max(0, Math.min(1, value)) : 0;
  const radius = 58;
  const circumference = 2 * Math.PI * radius;
  const dashOffset = circumference * (1 - clamped);

  return (
    <div className="flex flex-col items-center justify-center py-2">
      <div className="relative h-40 w-40">
        <svg viewBox="0 0 144 144" className="h-full w-full -rotate-90" role="img" aria-label={`${label}: ${valid ? `${(clamped * 100).toFixed(1)}%` : "Unavailable"}`}>
          <defs>
            <linearGradient id={`${id}-ring`} x1="0%" y1="0%" x2="100%" y2="100%">
              <stop offset="0%" stopColor="#7028E8" />
              <stop offset="65%" stopColor="#8B5CF6" />
              <stop offset="100%" stopColor="#A78BFA" />
            </linearGradient>
          </defs>
          <circle cx="72" cy="72" r={radius} fill="none" stroke="#ECEBF6" strokeWidth="12" />
          {valid && (
            <circle
              cx="72"
              cy="72"
              r={radius}
              fill="none"
              stroke={`url(#${id}-ring)`}
              strokeWidth="12"
              strokeLinecap="round"
              strokeDasharray={circumference}
              strokeDashoffset={dashOffset}
              className="transition-[stroke-dashoffset] duration-700 ease-out"
            />
          )}
        </svg>
        <div className="absolute inset-0 flex flex-col items-center justify-center text-center">
          <span className="tabular text-2xl font-bold tracking-tight text-ink">
            {valid ? `${(clamped * 100).toFixed(1)}%` : "—"}
          </span>
          <span className="mt-0.5 text-[11px] font-medium text-muted">{label}</span>
        </div>
      </div>
      {sublabel && <p className="mt-1 text-center text-xs text-muted">{sublabel}</p>}
    </div>
  );
}

/** Histogram over [0, 1] bins with bars coloured by bin centre. */
export function Histogram({ counts, edges, colour, height = 110, title }: {
  counts: number[];
  edges: number[];
  colour: (value: number) => string;
  height?: number;
  title: string;
}) {
  const max = Math.max(1, ...counts);
  const total = counts.reduce((a, b) => a + b, 0) || 1;
  return (
    <figure>
      <svg viewBox={`0 0 ${counts.length * 10} ${height}`} preserveAspectRatio="none" className="h-24 w-full" role="img" aria-label={title}>
        {counts.map((c, i) => {
          const h = (c / max) * (height - 2);
          const mid = ((edges[i] ?? 0) + (edges[i + 1] ?? 1)) / 2;
          return (
            <rect key={i} x={i * 10 + 0.8} y={height - h} width={8.4} rx={1.5} height={Math.max(1, h)} fill={colour(mid)}>
              <title>{`${(edges[i] ?? 0).toFixed(2)}–${(edges[i + 1] ?? 1).toFixed(2)}: ${((c / total) * 100).toFixed(1)}% of retinal pixels`}</title>
            </rect>
          );
        })}
      </svg>
      <figcaption className="mt-1 flex justify-between text-[11px] text-current opacity-75">
        <span>0 (low)</span>
        <span>normalised entropy</span>
        <span>(high) 1</span>
      </figcaption>
    </figure>
  );
}
