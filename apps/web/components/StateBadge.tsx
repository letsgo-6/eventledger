import React from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Clock,
  FileDiff,
  HelpCircle,
  XCircle,
} from "lucide-react";

export type EventState =
  | "pending"
  | "corroborated"
  | "confirmed"
  | "corrected"
  | "denied"
  | "disputed";

const STATE_CONFIG: Record<
  EventState,
  { cls: string; text: string; Icon: React.ComponentType<{ className?: string }> }
> = {
  confirmed: {
    cls: "bg-emerald-50 text-emerald-700 border-emerald-200",
    text: "已确认",
    Icon: CheckCircle2,
  },
  corroborated: {
    cls: "bg-sky-50 text-sky-700 border-sky-200",
    text: "已印证",
    Icon: CheckCircle2,
  },
  denied: {
    cls: "bg-rose-50 text-rose-700 border-rose-200",
    text: "已否认",
    Icon: XCircle,
  },
  corrected: {
    cls: "bg-indigo-50 text-indigo-700 border-indigo-200",
    text: "已更正",
    Icon: FileDiff,
  },
  disputed: {
    cls: "bg-amber-50 text-amber-800 border-amber-300",
    text: "存在争议",
    Icon: AlertTriangle,
  },
  pending: {
    cls: "bg-stone-100 text-stone-600 border-stone-200",
    text: "待核实",
    Icon: HelpCircle,
  },
};

export function StateBadge({
  state,
  isStale = false,
}: {
  state: EventState;
  isStale?: boolean;
}) {
  const cfg = STATE_CONFIG[state];
  const Icon = cfg.Icon;

  return (
    <span className="inline-flex items-center gap-1.5 flex-wrap">
      <span
        className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-[11px] font-medium ${cfg.cls}`}
      >
        <Icon className="h-3 w-3" />
        <span>{cfg.text}</span>
      </span>
      {isStale && (
        <span className="inline-flex items-center gap-1 rounded-full border border-dashed border-amber-300 bg-amber-50 px-2 py-0.5 text-[11px] font-medium text-amber-800">
          <Clock className="h-3 w-3" />
          <span>已过期</span>
        </span>
      )}
    </span>
  );
}
