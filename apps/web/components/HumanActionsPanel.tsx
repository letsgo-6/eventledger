"use client";

import React, { useState } from "react";
import { useRouter } from "next/navigation";
import { Edit3, GitMerge, RefreshCw, Scissors } from "lucide-react";
import type { ClaimDetail, MergeTargetOption } from "@/lib/queries";

export const REASON_OPTIONS = [
  { value: "wrong_type", label: "断言类型误判 (wrong_type)" },
  { value: "wrong_tier", label: "证据等级偏差 (wrong_tier)" },
  { value: "false_merge", label: "误合并需拆分 (false_merge)" },
  { value: "missed_merge", label: "漏合并需归并 (missed_merge)" },
  { value: "wrong_span", label: "引文定位偏差 (wrong_span)" },
  { value: "hallucinated_amount", label: "金额或口径误判 (hallucinated_amount)" },
  { value: "wrong_time", label: "时间归一偏差 (wrong_time)" },
  { value: "other", label: "其他人工复核 (other)" },
] as const;

export function EventHumanOpsBox({
  eventId,
  currentTitle,
  currentOneLiner,
  currentState,
  currentTier,
  mergeTargets,
}: {
  eventId: string;
  currentTitle: string;
  currentOneLiner: string;
  currentState: string;
  currentTier: string;
  mergeTargets: MergeTargetOption[];
}) {
  const router = useRouter();
  const [openTab, setOpenTab] = useState<"none" | "override" | "merge">("none");
  const [oneLiner, setOneLiner] = useState(currentOneLiner);
  const [state, setState] = useState(currentState);
  const [tier, setTier] = useState(currentTier);
  const [title, setTitle] = useState(currentTitle);
  const [reasonCode, setReasonCode] = useState("other");
  const [note, setNote] = useState("");
  const [targetEventId, setTargetEventId] = useState("");
  const [busy, setBusy] = useState(false);
  const [feedback, setFeedback] = useState<string | null>(null);

  const submitOverride = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setFeedback(null);
    try {
      const resp = await fetch(`/api/events/${encodeURIComponent(eventId)}/override`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          one_liner: oneLiner,
          state,
          evidence_tier: tier,
          title,
          reason_code: reasonCode,
          note,
        }),
      });
      const data = await resp.json();
      if (!resp.ok) {
        setFeedback(`保存失败：${data.message || "请求异常"}`);
      } else {
        setFeedback("已锁定人工修正并重建读模型（后续重跑不会被覆盖）。");
        setOpenTab("none");
        router.refresh();
      }
    } catch {
      setFeedback("网络异常，未能连接 Pipeline API。");
    } finally {
      setBusy(false);
    }
  };

  const submitMerge = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!targetEventId) {
      setFeedback("请先选择一个目标事件后再合并。");
      return;
    }
    setBusy(true);
    setFeedback(null);
    try {
      const resp = await fetch(`/api/events/${encodeURIComponent(targetEventId)}/merge`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          source_event_id: eventId,
          reason_code: "missed_merge",
          note: note || `从事件 ${eventId} 人工合并至此`,
        }),
      });
      const data = await resp.json();
      if (!resp.ok) {
        setFeedback(`合并失败：${data.message || "请求异常"}`);
      } else {
        router.push(`/events/${encodeURIComponent(targetEventId)}`);
        router.refresh();
      }
    } catch {
      setFeedback("网络异常，未能完成合并。");
    } finally {
      setBusy(false);
    }
  };

  const triggerRebuild = async () => {
    setBusy(true);
    setFeedback(null);
    try {
      const resp = await fetch(`/api/events/${encodeURIComponent(eventId)}/override`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          reason_code: "other",
          note: "人工触发保锁核验与读模型刷新",
        }),
      });
      if (resp.ok) {
        setFeedback("已完成局部重建与人工锁校验。");
        router.refresh();
      }
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="rounded-lg border border-slate-200 bg-white p-4 space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="text-sm font-semibold text-slate-900">人工核验与纠偏工作台</div>
        <div className="flex flex-wrap items-center gap-2 text-xs">
          <button
            type="button"
            onClick={() => setOpenTab(openTab === "override" ? "none" : "override")}
            className="inline-flex items-center gap-1 rounded border border-slate-300 bg-white px-2.5 py-1 text-slate-700 hover:bg-slate-50"
          >
            <Edit3 className="h-3.5 w-3.5" />
            <span>修正结论 / 状态 / 备注</span>
          </button>
          {mergeTargets.length > 0 && (
            <button
              type="button"
              onClick={() => setOpenTab(openTab === "merge" ? "none" : "merge")}
              className="inline-flex items-center gap-1 rounded border border-slate-300 bg-white px-2.5 py-1 text-slate-700 hover:bg-slate-50"
            >
              <GitMerge className="h-3.5 w-3.5" />
              <span>合并到同标的其他事件</span>
            </button>
          )}
          <button
            type="button"
            disabled={busy}
            onClick={triggerRebuild}
            className="inline-flex items-center gap-1 rounded border border-slate-200 bg-slate-50 px-2.5 py-1 text-slate-600 hover:bg-slate-100 disabled:opacity-50"
          >
            <RefreshCw className="h-3.5 w-3.5" />
            <span>刷新校验</span>
          </button>
        </div>
      </div>

      {feedback && (
        <div className="rounded border border-indigo-200 bg-indigo-50 px-3 py-2 text-xs text-indigo-900">
          {feedback}
        </div>
      )}

      {openTab === "override" && (
        <form onSubmit={submitOverride} className="space-y-3 border-t border-slate-100 pt-3 text-xs">
          <div>
            <label className="block font-medium text-slate-700 mb-1">事件标题</label>
            <input
              type="text"
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              className="w-full rounded border border-slate-300 px-2.5 py-1.5 text-slate-900"
            />
          </div>
          <div>
            <label className="block font-medium text-slate-700 mb-1">核心一句话结论 (one_liner · 锁定后重跑不覆盖)</label>
            <textarea
              rows={2}
              value={oneLiner}
              onChange={(e) => setOneLiner(e.target.value)}
              className="w-full rounded border border-slate-300 px-2.5 py-1.5 text-slate-900"
            />
          </div>
          <div className="grid gap-3 sm:grid-cols-3">
            <div>
              <label className="block font-medium text-slate-700 mb-1">事件状态</label>
              <select
                value={state}
                onChange={(e) => setState(e.target.value)}
                className="w-full rounded border border-slate-300 px-2 py-1.5 text-slate-900"
              >
                <option value="pending">pending (待核实)</option>
                <option value="corroborated">corroborated (多源印证)</option>
                <option value="confirmed">confirmed (E1 量化确认)</option>
                <option value="corrected">corrected (已更正)</option>
                <option value="denied">denied (官方否认)</option>
                <option value="disputed">disputed (存在冲突)</option>
              </select>
            </div>
            <div>
              <label className="block font-medium text-slate-700 mb-1">最高证据等级</label>
              <select
                value={tier}
                onChange={(e) => setTier(e.target.value)}
                className="w-full rounded border border-slate-300 px-2 py-1.5 text-slate-900"
              >
                {["E1", "E2", "E3", "E4", "E5"].map((t) => (
                  <option key={t} value={t}>{t}</option>
                ))}
              </select>
            </div>
            <div>
              <label className="block font-medium text-slate-700 mb-1">修正原因码</label>
              <select
                value={reasonCode}
                onChange={(e) => setReasonCode(e.target.value)}
                className="w-full rounded border border-slate-300 px-2 py-1.5 text-slate-900"
              >
                {REASON_OPTIONS.map((r) => (
                  <option key={r.value} value={r.value}>{r.label}</option>
                ))}
              </select>
            </div>
          </div>
          <div>
            <label className="block font-medium text-slate-700 mb-1">人工核验备注</label>
            <input
              type="text"
              placeholder="例如：结合深交所最新公告，锁定当前事件结论口径"
              value={note}
              onChange={(e) => setNote(e.target.value)}
              className="w-full rounded border border-slate-300 px-2.5 py-1.5 text-slate-900"
            />
          </div>
          <div className="flex justify-end gap-2">
            <button
              type="button"
              onClick={() => setOpenTab("none")}
              className="rounded border border-slate-300 px-3 py-1.5 text-slate-600 hover:bg-slate-50"
            >
              取消
            </button>
            <button
              type="submit"
              disabled={busy}
              className="rounded bg-slate-900 px-3 py-1.5 font-medium text-white hover:bg-slate-800 disabled:opacity-50"
            >
              {busy ? "保存中..." : "提交并锁定"}
            </button>
          </div>
        </form>
      )}

      {openTab === "merge" && (
        <form onSubmit={submitMerge} className="space-y-3 border-t border-slate-100 pt-3 text-xs">
          <div>
            <label className="block font-medium text-slate-700 mb-1">选择要合并进入的目标事件（将整事件断言迁入目标档案）</label>
            <select
              value={targetEventId}
              onChange={(e) => setTargetEventId(e.target.value)}
              className="w-full rounded border border-slate-300 px-2 py-1.5 text-slate-900"
            >
              <option value="">-- 请选择目标事件（不默认选择） --</option>
              {mergeTargets.map((mt) => (
                <option key={mt.event_id} value={mt.event_id}>
                  [{mt.evidence_tier}/{mt.state}] {mt.title} ({mt.event_id})
                </option>
              ))}
            </select>
          </div>
          <div>
            <label className="block font-medium text-slate-700 mb-1">合并说明（写入 merge_decisions actor=human）</label>
            <input
              type="text"
              placeholder="例如：与目标事件属于同一项回购或合同推进披露"
              value={note}
              onChange={(e) => setNote(e.target.value)}
              className="w-full rounded border border-slate-300 px-2.5 py-1.5 text-slate-900"
            />
          </div>
          <div className="flex justify-end gap-2">
            <button
              type="button"
              onClick={() => setOpenTab("none")}
              className="rounded border border-slate-300 px-3 py-1.5 text-slate-600 hover:bg-slate-50"
            >
              取消
            </button>
            <button
              type="submit"
              disabled={busy || !targetEventId}
              className="rounded bg-slate-900 px-3 py-1.5 font-medium text-white hover:bg-slate-800 disabled:opacity-50"
            >
              {busy ? "合并中..." : "确认人工合并"}
            </button>
          </div>
        </form>
      )}
    </div>
  );
}

export function ClaimHumanEditControls({
  eventId,
  claim,
  canSplit,
}: {
  eventId: string;
  claim: ClaimDetail;
  canSplit: boolean;
}) {
  const router = useRouter();
  const [mode, setMode] = useState<"none" | "edit" | "split">("none");
  const [claimType, setClaimType] = useState<string>(claim.claim_type);
  const [tier, setTier] = useState<string>(claim.evidence_tier);
  const [polarity, setPolarity] = useState<string>(claim.polarity);
  const [reasonCode, setReasonCode] = useState("wrong_type");
  const [note, setNote] = useState("");
  const [markUnrelated, setMarkUnrelated] = useState(false);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);

  const submitClaimEdit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setMsg(null);
    try {
      const resp = await fetch(`/api/claims/${encodeURIComponent(claim.claim_id)}/override`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          claim_type: claimType,
          evidence_tier: tier,
          polarity,
          reason_code: reasonCode,
          note,
        }),
      });
      const data = await resp.json();
      if (!resp.ok) {
        setMsg(`失败：${data.message || "请求异常"}`);
      } else {
        setMode("none");
        setMsg("已锁定断言修正。");
        router.refresh();
      }
    } finally {
      setBusy(false);
    }
  };

  const submitSplit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setMsg(null);
    try {
      const resp = await fetch(`/api/events/${encodeURIComponent(eventId)}/split`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          claim_ids: [claim.claim_id],
          mark_unrelated: markUnrelated,
          reason_code: "false_merge",
          note: note || (markUnrelated ? "人工标记为无关事件" : "人工拆分为独立事件"),
        }),
      });
      const data = await resp.json();
      if (!resp.ok) {
        setMsg(`失败：${data.message || "拆分异常"}`);
      } else {
        setMode("none");
        setMsg(`已拆出至新事件 ${data.new_event_id}（已锁定不复并）。`);
        router.refresh();
      }
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="mt-2 pt-2 border-t border-slate-100 space-y-2">
      <div className="flex flex-wrap items-center gap-2 text-[11px]">
        <button
          type="button"
          onClick={() => setMode(mode === "edit" ? "none" : "edit")}
          className="inline-flex items-center gap-1 rounded border border-slate-200 bg-white px-2 py-0.5 text-slate-600 hover:border-slate-400 hover:text-slate-900"
        >
          <Edit3 className="h-3 w-3" />
          <span>修正类型/等级/极性</span>
        </button>
        {canSplit && (
          <button
            type="button"
            onClick={() => setMode(mode === "split" ? "none" : "split")}
            className="inline-flex items-center gap-1 rounded border border-slate-200 bg-white px-2 py-0.5 text-slate-600 hover:border-slate-400 hover:text-slate-900"
          >
            <Scissors className="h-3 w-3" />
            <span>拆出 / 标为无关</span>
          </button>
        )}
        {msg && <span className="text-indigo-700 font-medium">{msg}</span>}
      </div>

      {mode === "edit" && (
        <form onSubmit={submitClaimEdit} className="rounded border border-slate-200 bg-slate-50 p-3 space-y-2.5 text-xs">
          <div className="grid gap-2 sm:grid-cols-4">
            <div>
              <label className="block text-[11px] text-slate-600 mb-0.5">claim_type</label>
              <select value={claimType} onChange={(e) => setClaimType(e.target.value)} className="w-full rounded border border-slate-300 bg-white px-2 py-1">
                <option value="fact">fact</option>
                <option value="opinion">opinion</option>
                <option value="inference">inference</option>
                <option value="rumor">rumor</option>
              </select>
            </div>
            <div>
              <label className="block text-[11px] text-slate-600 mb-0.5">证据等级</label>
              <select value={tier} onChange={(e) => setTier(e.target.value)} className="w-full rounded border border-slate-300 bg-white px-2 py-1">
                {["E1", "E2", "E3", "E4", "E5"].map((t) => (
                  <option key={t} value={t}>{t}</option>
                ))}
              </select>
            </div>
            <div>
              <label className="block text-[11px] text-slate-600 mb-0.5">极性</label>
              <select value={polarity} onChange={(e) => setPolarity(e.target.value)} className="w-full rounded border border-slate-300 bg-white px-2 py-1">
                <option value="affirm">affirm (肯定)</option>
                <option value="deny">deny (否认)</option>
                <option value="correct">correct (更正)</option>
                <option value="neutral">neutral (中性)</option>
              </select>
            </div>
            <div>
              <label className="block text-[11px] text-slate-600 mb-0.5">原因码</label>
              <select value={reasonCode} onChange={(e) => setReasonCode(e.target.value)} className="w-full rounded border border-slate-300 bg-white px-2 py-1">
                {REASON_OPTIONS.map((r) => (
                  <option key={r.value} value={r.value}>{r.value}</option>
                ))}
              </select>
            </div>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <input
              type="text"
              placeholder="备注说明..."
              value={note}
              onChange={(e) => setNote(e.target.value)}
              className="flex-1 min-w-[180px] rounded border border-slate-300 bg-white px-2 py-1"
            />
            <button
              type="submit"
              disabled={busy}
              className="rounded bg-slate-900 px-2.5 py-1 text-white hover:bg-slate-800 disabled:opacity-50"
            >
              {busy ? "保存..." : "保存并锁定"}
            </button>
          </div>
        </form>
      )}

      {mode === "split" && (
        <form onSubmit={submitSplit} className="rounded border border-amber-200 bg-amber-50/70 p-3 space-y-2 text-xs">
          <label className="inline-flex items-center gap-1.5 cursor-pointer text-slate-800">
            <input
              type="checkbox"
              checked={markUnrelated}
              onChange={(e) => setMarkUnrelated(e.target.checked)}
            />
            <span>标为“无关事件”（写入 unrelated 决策锁定，重跑永不再合入）</span>
          </label>
          <div className="flex flex-wrap items-center gap-2">
            <input
              type="text"
              placeholder="拆分/无关原因说明..."
              value={note}
              onChange={(e) => setNote(e.target.value)}
              className="flex-1 min-w-[180px] rounded border border-slate-300 bg-white px-2 py-1"
            />
            <button
              type="submit"
              disabled={busy}
              className="rounded bg-amber-900 px-2.5 py-1 text-white hover:bg-amber-800 disabled:opacity-50"
            >
              {busy ? "执行中..." : "确认拆出"}
            </button>
          </div>
        </form>
      )}
    </div>
  );
}
