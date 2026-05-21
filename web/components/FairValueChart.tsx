"use client";

import { useEffect, useState } from "react";
import {
  Area,
  CartesianGrid,
  ComposedChart,
  Line,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import type { ProjectedPrice } from "@/lib/fairValue";

// Tailwind's `md` breakpoint default (768px). Width below this counts as
// "mobile" for chart-prop tuning: the y-axis needs less reserved width and
// 2-decimal ticks save horizontal space on narrow viewports.
const MOBILE_MQ = "(max-width: 767px)";

type Props = {
  data: ProjectedPrice[];
  pair: string;
};

type Row = {
  date: string;
  actual: number | null;
  central: number;
  band: [number, number];
};

function formatPrice(v: number | string | null | undefined, digits = 4): string {
  if (v == null || v === "") return "—";
  const n = typeof v === "string" ? Number(v) : v;
  return Number.isFinite(n) ? n.toFixed(digits) : "—";
}

function useIsMobile(): boolean {
  // Server-render and first paint use the desktop layout (isMobile=false) to
  // avoid an awkward flash; matchMedia kicks in on mount and updates on
  // viewport resize.
  const [isMobile, setIsMobile] = useState(false);
  useEffect(() => {
    const mq = window.matchMedia(MOBILE_MQ);
    setIsMobile(mq.matches);
    const onChange = (e: MediaQueryListEvent) => setIsMobile(e.matches);
    mq.addEventListener("change", onChange);
    return () => mq.removeEventListener("change", onChange);
  }, []);
  return isMobile;
}

export function FairValueChart({ data, pair }: Props) {
  const isMobile = useIsMobile();

  if (data.length === 0) {
    return (
      <div className="rounded-md border border-dashed border-zinc-300 p-8 text-center text-sm text-zinc-500">
        No projected path — ensure prices and regressors overlap the fit window.
      </div>
    );
  }

  const rows: Row[] = data.map((d) => ({
    date: d.date,
    actual: d.actual,
    central: d.central,
    band: [d.lower, d.upper],
  }));

  // Custom legend rendered as plain HTML below the chart — Recharts'
  // built-in <Legend> overrides any `payload` we pass when nested in a
  // chart, so we can't control item order or per-item swatch styling
  // through it. The chart now reserves no space for a built-in legend.
  const legendItems: Array<{ color: string; label: string }> = [
    { color: "#0f172a", label: pair },
    { color: "#2563eb", label: "Fair Value" },
    { color: "#e2ecfe", label: "95% confidence" },
  ];

  return (
    <div className="w-full">
      <div className="aspect-[3/2] min-h-[300px] w-full md:aspect-auto md:h-[600px]">
        <ResponsiveContainer width="100%" height="100%">
          <ComposedChart data={rows} margin={{ top: 10, right: 24, bottom: 10, left: 8 }}>
            <CartesianGrid stroke="#e5e7eb" strokeDasharray="3 3" />
            <XAxis dataKey="date" tick={{ fontSize: 12 }} minTickGap={32} />
            <YAxis
              tick={{ fontSize: 12 }}
              domain={["auto", "auto"]}
              tickFormatter={(v) => formatPrice(v as number, isMobile ? 2 : 4)}
              width={isMobile ? 44 : 72}
            />
            <Tooltip
              formatter={(value, name) => {
                if (name === "95% confidence") {
                  const [lo, hi] = value as [number, number];
                  return [`${formatPrice(lo)} – ${formatPrice(hi)}`, name];
                }
                return [formatPrice(value as number), name];
              }}
              contentStyle={{
                fontFamily: "var(--font-geist-sans), system-ui, sans-serif",
                fontSize: 14,
                borderColor: "#e4e4e7",
                borderRadius: 6,
                padding: "8px 12px",
              }}
              itemStyle={{ color: "#3f3f46" }}
              labelStyle={{ color: "#71717a", fontWeight: 500, marginBottom: 4 }}
            />
            <Area
            type="linear"
            dataKey="band"
            name="95% confidence"
            stroke="none"
            // Pre-blended blue-500 @ 15% over white — using a solid color so
            // the legend swatch matches the band on the chart. Recharts
            // ignores fillOpacity when drawing legend icons.
            fill="#e2ecfe"
            fillOpacity={1}
            isAnimationActive={false}
            activeDot={false}
          />
          <Line
            type="linear"
            dataKey="central"
            name="Fair Value"
            stroke="#2563eb"
            strokeWidth={1.5}
            dot={false}
            activeDot={{ r: 4 }}
            isAnimationActive={false}
          />
          <Line
            type="linear"
            dataKey="actual"
            name={pair}
            stroke="#0f172a"
            strokeWidth={1.25}
            dot={false}
            activeDot={{ r: 4 }}
            connectNulls
            isAnimationActive={false}
          />
          </ComposedChart>
        </ResponsiveContainer>
      </div>
      <ul
        className="mt-3 flex flex-wrap justify-center gap-x-6 gap-y-2"
        style={{
          fontFamily: "var(--font-geist-sans), system-ui, sans-serif",
          fontSize: 14,
          color: "#52525b",
        }}
      >
        {legendItems.map((item) => (
          <li key={item.label} className="flex items-center gap-2">
            <span
              aria-hidden
              className="inline-block h-3 w-3"
              style={{ background: item.color }}
            />
            <span>{item.label}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}
