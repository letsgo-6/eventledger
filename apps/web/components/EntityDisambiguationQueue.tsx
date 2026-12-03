"use client";

import React, { useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { AlertTriangle, CheckCircle2, HelpCircle } from "lucide-react";
import { CURATED_EVENT_IDS } from "@/lib/curated";
import type { EntityMentionItem } from "@/lib/queries";

export function EntityDisambiguationQueue({
  initialMentions,
  publicDemo = false,
}: {
  initialMentions: EntityMentionItem[];
  publicDemo?: boolean;
}) {
  const router = useRouter();
  const [selectedMap, setSelectedMap] = useState<Record<number, string>>({});
  const [noteMap, setNoteMap] = useState<Record<number, string>>({});
  const [busyId, setBusyId] = useState<number | null>(null);
  const [msgMap, setMsgMap] = useState<Record<number, string>>({});

  const submitResolve = async (mentionId: number, status: "resolved" | "ignored") => {
    if (publicDemo) return;
    const selected = selectedMap[mentionId] || "";
    if (status === "resolved" && !selected) {
      setMsgMap((prev) => ({
        ...prev,
        [mentionId]: "简称撞车不默认选择，请先手动点选一个候选主体。",
      }));
      return;
    }

    setBusyId(mentionId);
    setMsgMap((prev) => ({ ...prev, [mentionId]: "" }));
    try {
      const resp = await fetch(`/api/entities/${mentionId}/resolve`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          selected_candidate: status === "resolved" ? selected : null,
          status,
          note: noteMap[mentionId] || "",
        }),
      });
      const data = await resp.json();
      if (!resp.ok) {
        setMsgMap((prev) => ({ ...prev, [mentionId]: `失败：${data.message || "提交异常"}` }));
      } else {
        setMsgMap((prev) => ({
          ...prev,
          [mentionId]: status === "resolved" ? `已确认归属：${selected}` : "已标为无关忽略",
        }));
        router.refresh();
      }
    } finally {
      setBusyId(null);
    }
  };

  if (initialMentions.length === 0) {
    return (
      <div className="rounded-lg border border-dashed border-slate-300 bg-white p-6 text-center text-xs text-slate-500">
        当前无简称撞车或待消歧实体记录。
      </div>
    );
  }

  return (
    <div className="space-y-3">
      {initialMentions.map((m) => {
        const chosen = selectedMap[m.mention_id] || "";
        const isResolved = m.status !== "unresolved";
        const ticker = chosen.match(/\((DEMO\d+)\)$/)?.[1].toLowerCase();
        const candidateEvent = ticker ? CURATED_EVENT_IDS.find((id) => id.startsWith("evt_" + ticker + "_")) : undefined;

        return (
          <div
            key={m.mention_id}
            className={`rounded-lg border p-4 space-y-3 text-xs ${
              isResolved ? "border-slate-200 bg-slate-50/70" : "border-amber-300 bg-white ring-1 ring-amber-200"
            }`}
          >
            <div className="flex flex-wrap items-start justify-between gap-2">
              <div className="space-y-1">
                <div className="flex flex-wrap items-center gap-2">
                  {m.status === "unresolved" ? (
                    <span className="inline-flex items-center gap-1 rounded border border-amber-300 bg-amber-50 px-2 py-0.5 font-medium text-amber-800">
                      <HelpCircle className="h-3.5 w-3.5" />
                      <span>待人工消歧（不默认选择）</span>
                    </span>
                  ) : (
                    <span className="inline-flex items-center gap-1 rounded border border-emerald-300 bg-emerald-50 px-2 py-0.5 font-medium text-emerald-800">
                      <CheckCircle2 className="h-3.5 w-3.5" />
                      <span>
                        已{m.status === "resolved" ? "确认归属" : "标为无关"}
                        {m.resolved_entity_name ? `：${m.resolved_entity_name}` : ""}
                      </span>
                    </span>
                  )}
                  <span className="font-mono text-slate-500">
                    mention #{m.mention_id} · {m.doc_id}
                  </span>
                  <span className="rounded bg-slate-100 px-1.5 py-0.5 font-semibold text-slate-800">
                    歧义简称：“{m.raw_mention}”
                  </span>
                </div>
                <div className="text-sm font-medium text-slate-900">{m.doc_title}</div>
                {m.doc_excerpt && (
                  <p className="text-slate-600 leading-5 line-clamp-2">{m.doc_excerpt}</p>
                )}
              </div>

              {m.event_id && (
                <Link
                  href={`/events/${encodeURIComponent(m.event_id)}`}
                  className="text-blue-700 hover:underline shrink-0"
                >
                  查看所属事件 →
                </Link>
              )}
            </div>

            <div className="space-y-2">
              <div className="font-medium text-slate-700 flex items-center gap-1.5">
                <AlertTriangle className="h-3.5 w-3.5 text-amber-600" />
                <span>候选实体列表（需人工单选，严禁自动取第一项）：</span>
              </div>
              <div className="grid gap-2 sm:grid-cols-2">
                {m.candidate_entity_ids.map((cand) => (
                  <label
                    key={cand}
                    className={`flex items-center gap-2 rounded border px-3 py-2 cursor-pointer transition-colors ${
                      chosen === cand
                        ? "border-slate-900 bg-slate-50 font-semibold text-slate-950"
                        : "border-slate-200 bg-white text-slate-700 hover:border-slate-400"
                    }`}
                  >
                    <input
                      type="radio"
                      name={`mention-cand-${m.mention_id}`}
                      value={cand}
                      checked={chosen === cand}
                      onChange={() =>
                        setSelectedMap((prev) => ({ ...prev, [m.mention_id]: cand }))
                      }
                    />
                    <span>{cand}</span>
                  </label>
                ))}
              </div>
            </div>

            {publicDemo ? (
              <div className="flex flex-wrap items-center gap-2 pt-1 text-slate-600">
                {chosen ? (
                  <>
                    <span>暂选 {chosen}，请选择证据核对主体。</span>
                    {candidateEvent && (
                      <Link href={`/events/${candidateEvent}`} className="font-medium text-blue-700 hover:underline">
                        查看候选证据 →
                      </Link>
                    )}
                  </>
                ) : <span>请选择一个候选主体，查看对应证据。</span>}
              </div>
            ) : (
              <div className="flex flex-wrap items-center gap-2 pt-1">
                <input
                  type="text"
                  placeholder="消歧确认备注（可选）..."
                  value={noteMap[m.mention_id] || ""}
                  onChange={(e) =>
                    setNoteMap((prev) => ({ ...prev, [m.mention_id]: e.target.value }))
                  }
                  className="flex-1 min-w-[200px] rounded border border-slate-300 bg-white px-2.5 py-1.5 text-slate-900"
                />
                <button
                  type="button"
                  disabled={busyId === m.mention_id || !chosen}
                  onClick={() => submitResolve(m.mention_id, "resolved")}
                  className="rounded bg-slate-900 px-3 py-1.5 font-medium text-white hover:bg-slate-800 disabled:opacity-40"
                >
                  {busyId === m.mention_id ? "提交中..." : "确认候选归属"}
                </button>
                <button
                  type="button"
                  disabled={busyId === m.mention_id}
                  onClick={() => submitResolve(m.mention_id, "ignored")}
                  className="rounded border border-slate-300 bg-white px-3 py-1.5 text-slate-700 hover:bg-slate-50 disabled:opacity-40"
                >
                  标为无关/忽略
                </button>
              </div>
            )}

            {msgMap[m.mention_id] && (
              <div className="text-indigo-700 font-medium">{msgMap[m.mention_id]}</div>
            )}
          </div>
        );
      })}
    </div>
  );
}
