import type { ReactNode } from "react";
import { ResponsiveContainer, Tooltip } from "recharts";

/** Validated categorical palette (reference instance, slots 1-3 pass all-pairs CVD checks). Fixed order, never cycled. */
export const SERIES = ["#257de0", "#f47230", "#00b894"] as const;
export const STATUS = { good: "#0a8a3a", warning: "#c98a00", serious: "#e0601b", critical: "#d12f3b" } as const;
export const GRID = "#e2e8f0";
export const AXIS = { fontSize: 11, fill: "#64748b" };

export function ChartFrame({ height = 260, children, legend }: { height?: number; children: ReactNode; legend?: { label: string; color: string; dashed?: boolean }[] }) {
  return (
    <div>
      {legend && legend.length > 1 && (
        <div className="mb-2 flex flex-wrap gap-4 text-xs text-slate-600">
          {legend.map((l) => (
            <span key={l.label} className="inline-flex items-center gap-1.5">
              <span className="inline-block h-0.5 w-4 rounded" style={{ background: l.color, borderTop: l.dashed ? `2px dashed ${l.color}` : undefined }} />
              {l.label}
            </span>
          ))}
        </div>
      )}
      <div style={{ height }}>
        <ResponsiveContainer width="100%" height="100%">{children as any}</ResponsiveContainer>
      </div>
    </div>
  );
}

export function ChartTooltip(props: { unit?: string }) {
  return (
    <Tooltip
      cursor={{ stroke: "#94a3b8", strokeWidth: 1, fill: "rgba(148,163,184,0.12)" }}
      contentStyle={{ borderRadius: 8, border: "1px solid #e2e8f0", fontSize: 12, boxShadow: "0 4px 12px rgba(15,23,42,.08)" }}
      labelStyle={{ color: "#0f172a", fontWeight: 600 }}
      formatter={(v: any, name: any) => [typeof v === "number" ? `${v.toLocaleString()}${props.unit || ""}` : v, name]}
    />
  );
}

export const shortDay = (d: string) => (d ? d.slice(5) : d);
