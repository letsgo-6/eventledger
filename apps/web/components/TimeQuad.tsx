import React from "react";

function formatShanghai(iso: string | null): string {
  if (!iso) return "未知";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "未知";
  return new Intl.DateTimeFormat("zh-CN", {
    timeZone: "Asia/Shanghai",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  }).format(d);
}

function diffHoursText(fromIso: string | null, toIso: string | null): string | null {
  if (!fromIso || !toIso) return null;
  const t1 = new Date(fromIso).getTime();
  const t2 = new Date(toIso).getTime();
  if (Number.isNaN(t1) || Number.isNaN(t2)) return null;
  const diffHours = Math.round((t2 - t1) / 3600000);
  if (Math.abs(diffHours) < 24) return `${diffHours} 小时`;
  return `${Math.round(diffHours / 24)} 天`;
}

export function TimeQuad({
  eventTime,
  discloseTime,
  fetchTime,
  updateTime,
  isInferredTime = false,
  compact = false,
}: {
  eventTime: string | null;
  discloseTime: string | null;
  fetchTime: string | null;
  updateTime: string | null;
  isInferredTime?: boolean;
  compact?: boolean;
}) {
  const lag = diffHoursText(eventTime, discloseTime);

  return (
    <div
      className={`grid gap-2 text-xs text-slate-600 tabular-nums ${
        compact ? "grid-cols-2 sm:grid-cols-4" : "grid-cols-2 lg:grid-cols-4"
      }`}
    >
      <div className="rounded border border-slate-200 bg-slate-50 px-2.5 py-1.5">
        <div className="text-[11px] text-slate-400">发生时间 (event)</div>
        <div className="mt-0.5 font-medium text-slate-800">
          {eventTime ? (isInferredTime ? `约 ${formatShanghai(eventTime)}` : formatShanghai(eventTime)) : "未明示"}
        </div>
      </div>

      <div className="rounded border border-slate-200 bg-slate-50 px-2.5 py-1.5">
        <div className="text-[11px] text-slate-400">
          披露时间 (disclose){lag ? ` · 滞后 ${lag}` : ""}
        </div>
        <div className="mt-0.5 font-medium text-slate-800">{formatShanghai(discloseTime)}</div>
      </div>

      <div className="rounded border border-slate-200 bg-slate-50 px-2.5 py-1.5">
        <div className="text-[11px] text-slate-400">抓取时间 (fetch)</div>
        <div className="mt-0.5 font-medium text-slate-800">{formatShanghai(fetchTime)}</div>
      </div>

      <div className="rounded border border-slate-200 bg-slate-50 px-2.5 py-1.5">
        <div className="text-[11px] text-slate-400">更新时间 (update)</div>
        <div className="mt-0.5 font-medium text-slate-800">{formatShanghai(updateTime)}</div>
      </div>
    </div>
  );
}
