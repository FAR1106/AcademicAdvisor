import { Bar, BarChart, CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";

export const CHART = { green: "#39E58C", emerald: "#20C979", grey: "#A3B0AD", steel: "#778581", amber: "#F2B84B", red: "#F07878", grid: "#394448", text: "#A3B0AD" };
const tooltipStyle = { background: "#202729", border: "1px solid #394448", borderRadius: 10, color: "#F2F5F3", fontSize: 12.5 };

export interface BarDatum { name: string; value: number | null; pending?: boolean }

/** Single-metric bar chart across architectures. Missing values are listed under the chart, never drawn as zero. */
export function MetricBars({ data, color = CHART.green, format = (v: number) => v.toFixed(2), domain }: {
  data: BarDatum[]; color?: string; format?: (v: number) => string; domain?: [number, number];
}) {
  const shown = data.filter((d) => d.value !== null && !d.pending);
  const missing = data.filter((d) => d.value === null || d.pending);
  return (
    <div>
      {shown.length === 0 ? <p className="py-10 text-center text-[13px] text-muted">No measurements yet</p> : (
        <ResponsiveContainer width="100%" height={200}>
          <BarChart data={shown} margin={{ top: 18, right: 8, bottom: 0, left: -12 }}>
            <CartesianGrid stroke={CHART.grid} strokeDasharray="3 3" vertical={false} />
            <XAxis dataKey="name" tick={{ fill: CHART.text, fontSize: 12 }} axisLine={{ stroke: CHART.grid }} tickLine={false} />
            <YAxis tick={{ fill: CHART.text, fontSize: 11 }} axisLine={false} tickLine={false} domain={domain ?? [0, "auto"]} tickFormatter={(v) => format(Number(v))} />
            <Tooltip cursor={{ fill: "rgb(57 68 72 / 0.35)" }} contentStyle={tooltipStyle} formatter={(v) => [format(Number(v)), ""]} />
            <Bar dataKey="value" fill={color} radius={[6, 6, 0, 0]} maxBarSize={56} label={{ position: "top", fill: "#F2F5F3", fontSize: 11.5, formatter: (v: unknown) => format(Number(v)) }} />
          </BarChart>
        </ResponsiveContainer>
      )}
      {missing.length > 0 && <p className="mt-1 text-[12px] text-muted">{missing.map((m) => m.name).join(", ")}: {missing.some((m) => m.pending) ? "PENDING" : "not applicable"}</p>}
    </div>
  );
}

export function StackedLatency({ data, keys }: { data: Record<string, number | string>[]; keys: { key: string; label: string; color: string }[] }) {
  return (
    <ResponsiveContainer width="100%" height={260}>
      <BarChart data={data} margin={{ top: 10, right: 8, bottom: 0, left: -8 }}>
        <CartesianGrid stroke={CHART.grid} strokeDasharray="3 3" vertical={false} />
        <XAxis dataKey="name" tick={{ fill: CHART.text, fontSize: 12 }} axisLine={{ stroke: CHART.grid }} tickLine={false} />
        <YAxis tick={{ fill: CHART.text, fontSize: 11 }} axisLine={false} tickLine={false} unit=" s" />
        <Tooltip cursor={{ fill: "rgb(57 68 72 / 0.35)" }} contentStyle={tooltipStyle} formatter={(v, n) => [`${Number(v).toFixed(2)} s`, n]} />
        <Legend wrapperStyle={{ fontSize: 12, color: CHART.text }} />
        {keys.map((k) => <Bar key={k.key} dataKey={k.key} name={k.label} stackId="a" fill={k.color} maxBarSize={60} />)}
      </BarChart>
    </ResponsiveContainer>
  );
}

export function LossChart({ data }: { data: { step: number; train_loss?: number; validation_loss?: number }[] }) {
  return (
    <ResponsiveContainer width="100%" height={240}>
      <LineChart data={data} margin={{ top: 10, right: 12, bottom: 0, left: -12 }}>
        <CartesianGrid stroke={CHART.grid} strokeDasharray="3 3" />
        <XAxis dataKey="step" type="number" domain={["dataMin", "dataMax"]} tick={{ fill: CHART.text, fontSize: 11 }} axisLine={{ stroke: CHART.grid }} tickLine={false} />
        <YAxis tick={{ fill: CHART.text, fontSize: 11 }} axisLine={false} tickLine={false} />
        <Tooltip contentStyle={tooltipStyle} labelFormatter={(l) => `step ${l}`} />
        <Legend wrapperStyle={{ fontSize: 12, color: CHART.text }} />
        <Line type="monotone" dataKey="train_loss" name="Training loss" stroke={CHART.grey} dot={false} strokeWidth={1.8} connectNulls />
        <Line type="monotone" dataKey="validation_loss" name="Validation loss" stroke={CHART.green} strokeWidth={2.2} connectNulls dot={{ r: 3, fill: CHART.green }} />
      </LineChart>
    </ResponsiveContainer>
  );
}
