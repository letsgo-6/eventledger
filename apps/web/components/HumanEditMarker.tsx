import React from "react";
import { Lock } from "lucide-react";
import type { HumanOverrideItem } from "@/lib/queries";

const REASON_LABELS: Record<string, string> = {
  false_merge: "误合并 (false_merge)",
  missed_merge: "漏合并 (missed_merge)",
  wrong_type: "断言类型误判 (wrong_type)",
  wrong_tier: "证据等级偏差 (wrong_tier)",
  wrong_span: "原文引文偏差 (wrong_span)",
  hallucinated_amount: "金额幻觉/口径误判 (hallucinated_amount)",
  wrong_time: "时间归一偏差 (wrong_time)",
  other: "其他人工核验 (other)",
};

export function HumanEditMarker({
  overrides,
  compact = false,
}: {
  overrides: HumanOverrideItem[];
  compact?: boolean;
}) {
  if (!overrides || overrides.length === 0) {
    return null;
  }

  const latest = overrides[0];
  if (compact) {
    return (
      <span className="inline-flex items-center gap-1 rounded border border-indigo-300 bg-indigo-50 px-2 py-0.5 text-xs font-medium text-indigo-800">
        <Lock className="h-3 w-3" />
        <span>人工修正锁定 ({latest.actor} · {overrides.length} 项)</span>
      </span>
    );
  }

  return (
    <div className="rounded-lg border border-indigo-200 bg-indigo-50/70 p-3.5 text-xs text-indigo-950 space-y-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-1.5 font-semibold text-indigo-900">
          <Lock className="h-3.5 w-3.5 text-indigo-700" />
          <span>人工修正已锁定（重跑保护生效，Pipeline 不覆盖）</span>
        </div>
        <span className="tabular-nums text-indigo-700">共 {overrides.length} 条记录</span>
      </div>
      <ul className="space-y-1.5">
        {overrides.slice(0, 6).map((ov) => (
          <li
            key={ov.override_id}
            className="rounded border border-indigo-200/80 bg-white/90 px-2.5 py-1.5 flex flex-wrap items-center justify-between gap-2"
          >
            <div className="space-y-0.5">
              <div>
                <span className="font-mono text-[11px] text-indigo-700">
                  [{ov.target_type}:{ov.field_name}]
                </span>{" "}
                <span className="line-through text-slate-400">{ov.old_value || "空"}</span>{" "}
                <span className="mx-1 text-slate-400">→</span>{" "}
                <span className="font-semibold text-slate-900">{ov.new_value}</span>
              </div>
              <div className="text-[11px] text-slate-600">
                原因：{REASON_LABELS[ov.reason_code] || ov.reason_code}
                {ov.note ? ` · 备注：${ov.note}` : ""}
              </div>
            </div>
            <div className="text-[11px] text-slate-500 tabular-nums text-right">
              <div>{ov.actor}</div>
              <div>{new Date(ov.created_at).toLocaleString("zh-CN", { timeZone: "Asia/Shanghai" })}</div>
            </div>
          </li>
        ))}
      </ul>
    </div>
  );
}
