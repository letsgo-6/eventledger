"use client";

import React, { useMemo, useState } from "react";
import Link from "next/link";
import { ChevronDown, ChevronRight, Lock } from "lucide-react";
import type { AuditLogRow } from "@/lib/queries";

export function AuditLogTable({ logs }: { logs: AuditLogRow[] }) {
  const [actionFilter, setActionFilter] = useState("all");
  const [actorFilter, setActorFilter] = useState("all");
  const [keyword, setKeyword] = useState("");
  const [expandedId, setExpandedId] = useState<number | null>(null);

  const uniqueActions = useMemo(
    () => Array.from(new Set(logs.map((l) => l.action))).sort(),
    [logs]
  );
  const uniqueActors = useMemo(
    () => Array.from(new Set(logs.map((l) => l.actor))).sort(),
    [logs]
  );

  const filtered = useMemo(() => {
    const kw = keyword.trim().toLowerCase();
    return logs.filter((l) => {
      if (actionFilter !== "all" && l.action !== actionFilter) return false;
      if (actorFilter !== "all" && l.actor !== actorFilter) return false;
      if (kw) {
        const hay = `${l.target_id} ${l.input_excerpt || ""} ${l.model || ""}`.toLowerCase();
        if (!hay.includes(kw)) return false;
      }
      return true;
    });
  }, [logs, actionFilter, actorFilter, keyword]);

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-3 rounded-lg border border-slate-200 bg-white p-3 text-xs">
        <select
          value={actionFilter}
          onChange={(e) => setActionFilter(e.target.value)}
          className="rounded border border-slate-300 px-2.5 py-1.5 text-slate-800"
        >
          <option value="all">全部动作 ({logs.length})</option>
          {uniqueActions.map((a) => (
            <option key={a} value={a}>{a}</option>
          ))}
        </select>
        <select
          value={actorFilter}
          onChange={(e) => setActorFilter(e.target.value)}
          className="rounded border border-slate-300 px-2.5 py-1.5 text-slate-800"
        >
          <option value="all">全部执行者</option>
          {uniqueActors.map((ac) => (
            <option key={ac} value={ac}>{ac}</option>
          ))}
        </select>
        <input
          type="text"
          value={keyword}
          onChange={(e) => setKeyword(e.target.value)}
          placeholder="搜索 target_id / 摘要关键字..."
          className="flex-1 min-w-[200px] rounded border border-slate-300 px-2.5 py-1.5 text-slate-900"
        />
        <span className="text-slate-500 tabular-nums">匹配 {filtered.length} 条</span>
      </div>

      <div className="rounded-lg border border-slate-200 bg-white overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full text-xs text-left border-collapse">
            <thead>
              <tr className="border-b border-slate-200 bg-slate-50 text-slate-600">
                <th className="p-2.5 font-medium">时间 (UTC+8)</th>
                <th className="p-2.5 font-medium">执行者 / 动作</th>
                <th className="p-2.5 font-medium">目标对象</th>
                <th className="p-2.5 font-medium">模型 &amp; Prompt</th>
                <th className="p-2.5 font-medium text-right">Token / 耗时</th>
                <th className="p-2.5 font-medium">覆盖状态</th>
              </tr>
            </thead>
            <tbody>
              {filtered.map((row) => {
                const isOpen = expandedId === row.audit_id;
                const failed = row.action.includes("failed") || row.action.includes("rejected");
                return (
                  <React.Fragment key={row.audit_id}>
                    <tr
                      className={`border-b border-slate-100 hover:bg-slate-50/70 ${
                        failed ? "bg-rose-50/40" : ""
                      }`}
                    >
                      <td className="p-2.5 tabular-nums text-slate-500 whitespace-nowrap">
                        <button
                          type="button"
                          onClick={() => setExpandedId(isOpen ? null : row.audit_id)}
                          className="inline-flex items-center gap-1 text-slate-700 hover:text-slate-950"
                        >
                          {isOpen ? <ChevronDown className="h-3.5 w-3.5" /> : <ChevronRight className="h-3.5 w-3.5" />}
                          <span>
                            {new Date(row.created_at).toLocaleString("zh-CN", { timeZone: "Asia/Shanghai" })}
                          </span>
                        </button>
                      </td>
                      <td className="p-2.5">
                        <span className="font-mono font-medium text-slate-900">{row.action}</span>
                        <div className="text-[11px] text-slate-500">{row.actor}</div>
                      </td>
                      <td className="p-2.5 font-mono text-[11px] text-slate-700">
                        <div>{row.target_type}:{row.target_id}</div>
                        {row.linked_event_id && (
                          <Link
                            href={`/events/${encodeURIComponent(row.linked_event_id)}`}
                            className="text-blue-700 hover:underline font-sans"
                          >
                            跳转事件 →
                          </Link>
                        )}
                      </td>
                      <td className="p-2.5 text-slate-600 tabular-nums">
                        {row.model || "规则/人工"}{" "}
                        {row.prompt_version ? `(${row.prompt_version})` : ""}
                      </td>
                      <td className="p-2.5 text-right tabular-nums text-slate-600 whitespace-nowrap">
                        {row.tokens_in || row.tokens_out
                          ? `${row.tokens_in ?? 0} / ${row.tokens_out ?? 0}`
                          : "—"}
                        {row.latency_ms ? ` · ${row.latency_ms}ms` : ""}
                      </td>
                      <td className="p-2.5">
                        {row.matched_override ? (
                          <span className="inline-flex items-center gap-1 rounded border border-indigo-300 bg-indigo-50 px-1.5 py-0.5 text-[11px] font-medium text-indigo-800">
                            <Lock className="h-3 w-3" />
                            <span>已人工覆盖 #{row.matched_override.override_id}</span>
                          </span>
                        ) : row.action === "skipped_due_to_human" ? (
                          <span className="rounded border border-amber-300 bg-amber-50 px-1.5 py-0.5 text-[11px] text-amber-800">
                            重跑保护跳过
                          </span>
                        ) : (
                          <span className="text-slate-400">—</span>
                        )}
                      </td>
                    </tr>
                    {isOpen && (
                      <tr className="bg-slate-50 border-b border-slate-200">
                        <td colSpan={6} className="p-3 space-y-2">
                          {row.input_excerpt && (
                            <div>
                              <div className="font-semibold text-slate-700 mb-1">输入摘要</div>
                              <pre className="whitespace-pre-wrap rounded border border-slate-200 bg-white p-2 text-[11px] text-slate-700">
                                {row.input_excerpt}
                              </pre>
                            </div>
                          )}
                          <div>
                            <div className="font-semibold text-slate-700 mb-1">结构化输出 JSON</div>
                            <pre className="whitespace-pre-wrap rounded border border-slate-200 bg-white p-2 text-[11px] text-slate-700 overflow-x-auto">
                              {JSON.stringify(row.output_json, null, 2)}
                            </pre>
                          </div>
                        </td>
                      </tr>
                    )}
                  </React.Fragment>
                );
              })}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
