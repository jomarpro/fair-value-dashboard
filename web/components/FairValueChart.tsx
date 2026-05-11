"use client";

import {
  Area,
  CartesianGrid,
  ComposedChart,
  Legend,
  Line,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import type { ProjectedPrice } from "@/lib/fairValue";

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

function formatPrice(v: number | string | null | undefined): string {
  if (v == null || v === "") return "—";
  const n = typeof v === "string" ? Number(v) : v;
  return Number.isFinite(n) ? n.toFixed(4) : "—";
}

export function FairValueChart({ data, pair }: Props) {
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

  return (
    <div className="h-[480px] w-full">
      <ResponsiveContainer width="100%" height="100%">
        <ComposedChart data={rows} margin={{ top: 10, right: 24, bottom: 10, left: 8 }}>
          <CartesianGrid stroke="#e5e7eb" strokeDasharray="3 3" />
          <XAxis dataKey="date" tick={{ fontSize: 12 }} minTickGap={32} />
          <YAxis
            tick={{ fontSize: 12 }}
            domain={["auto", "auto"]}
            tickFormatter={(v) => formatPrice(v as number)}
            width={72}
          />
          <Tooltip
            formatter={(value, name) => {
              if (name === "95% band") {
                const [lo, hi] = value as [number, number];
                return [`${formatPrice(lo)} – ${formatPrice(hi)}`, name];
              }
              return [formatPrice(value as number), name];
            }}
            labelClassName="font-mono text-xs"
          />
          <Legend />
          <Area
            type="monotone"
            dataKey="band"
            name="95% band"
            stroke="none"
            fill="#3b82f6"
            fillOpacity={0.15}
            isAnimationActive={false}
            activeDot={false}
          />
          <Line
            type="monotone"
            dataKey="central"
            name={`${pair} fair value`}
            stroke="#2563eb"
            strokeWidth={2}
            dot={false}
            isAnimationActive={false}
          />
          <Line
            type="monotone"
            dataKey="actual"
            name={`${pair} actual`}
            stroke="#0f172a"
            strokeWidth={1.5}
            dot={false}
            connectNulls
            isAnimationActive={false}
          />
        </ComposedChart>
      </ResponsiveContainer>
    </div>
  );
}
