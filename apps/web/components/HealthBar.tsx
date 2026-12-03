"use client";

import React, { useState } from "react";
import { Activity, AlertCircle, CheckCircle2, ChevronDown, ChevronUp } from "lucide-react";
import type { HealthSummary } from "@/lib/queries";

export function HealthBar({ health }: { health: HealthSummary }) {
  const [expanded, setExpanded] = useState(false);

  const hasFailures =
    health.failedFetchCount > 0 || health.latestRun?.status === "failed";
  const hasDegraded =
    (health.latestRun?.degraded_items?.length ?? 0) > 0 ||
    health.latestRun?.status === "degraded";

  const barTone = hasFailures
    ? "border-rose-300 bg-rose-50 text-rose-900"
    : hasDegraded
      ? "border-amber-300 bg-amber-50 text-amber-900"
      : "border-emerald-200 bg-white text-slate-800";

  const statusText = hasFailures
    ? `数据源异常：发现 ${health.failedFetchCount} 条采集失败记录`
    : hasDegraded
      ? "部分能力已降级（已使用规则兜底，详情可见）"
      : "数据源与管线运行正常";

  return (
    <div className={`rounded-lg border px-4 py-2.5 text-xs ${barTone}`}>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2.5">
          {hasFailures ? (
            <AlertCircle className="h-4 w-4 text-rose-600 shrink-0" />
          ) : hasDegraded ? (
            <Activity className="h-4 w-4 text-amber-600 shrink-0" />
          ) : (
            <CheckCircle2 className="h-4 w-4 text-emerald-600 shrink-0" />
          )}
          <span className="font-medium">{statusText}</span>
          <span className="text-slate-500 tabular-nums">
            · 已入库文档 {health.totalDocs} 篇 / 归并事件 {health.totalEvents} 个
          </span>
        </div>

        <button
          type="button"
          onClick={() => setExpanded((v) => !v)}
          className="inline-flex items-center gap-1 rounded border border-slate-200 bg-white px-2 py-1 text-[11px] font-medium text-slate-700 hover:bg-slate-50"
        >
          <span>{expanded ? "收起健康明细" : "展开健康明细"}</span>
          {expanded ? <ChevronUp className="h-3.5 w-3.5" /> : <ChevronDown className="h-3.5 w-3.5" />}
        </button>
      </div>

      {expanded && (
        <div className="mt-3 border-t border-slate-200/80 pt-2.5 grid gap-2 sm:grid-cols-2 text-[11px]">
          <div>
            <div className="font-semibold text-slate-700 mb-1">最近管线批次</div>
            {health.latestRun ? (
              <div className="space-y-0.5 text-slate-600 tabular-nums">
                <div>Run ID：{health.latestRun.run_id}</div>
                <div>
                  状态：{health.latestRun.status}（scope: {health.latestRun.scope}）
                </div>
                <div>同步时间：{new Date(health.latestRun.started_at).toLocaleString("zh-CN", { timeZone: "Asia/Shanghai" })}</div>
                {health.latestRun.degraded_items && health.latestRun.degraded_items.length > 0 && (
                  <div className="text-amber-800 pt-1">
                    降级项：
                    {health.latestRun.degraded_items
                      .map((it) => `${it.capability ?? "unknown"} (${it.reason ?? "DEGRADED"})`)
                      .join("；")}
                  </div>
                )}
                {health.latestRun.error_message && (
                  <div className="text-rose-700">错误：{health.latestRun.error_message}</div>
                )}
              </div>
            ) : (
              <div className="text-slate-500">暂无运行记录</div>
            )}
          </div>

          <div>
            <div className="font-semibold text-slate-700 mb-1">最近接口异常日志</div>
            {health.recentFetchIssues.length === 0 ? (
              <div className="text-emerald-700">近期无失败或空响应降级记录</div>
            ) : (
              <ul className="space-y-1 text-rose-800">
                {health.recentFetchIssues.map((it, idx) => (
                  <li key={`${it.source_name}-${idx}`}>
                    [{it.fetch_status}] {it.source_name} ({it.error_code ?? "ERR"})：{it.error_message}
                  </li>
                ))}
              </ul>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
