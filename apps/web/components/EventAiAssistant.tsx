"use client";

import React, { useState } from "react";
import {
  AlertTriangle,
  Bot,
  Eye,
  Loader2,
  Send,
} from "lucide-react";

interface AskEvidencePoint {
  point: string;
  claim_id: string;
}

interface EventAskResponse {
  ok: boolean;
  event_id: string;
  question: string;
  answer: string;
  evidence_points: AskEvidencePoint[];
  uncertainties: string[];
  degraded: boolean;
  degraded_reason: string | null;
  model: string;
  from_cache: boolean;
  tokens_in: number;
  tokens_out: number;
  latency_ms: number;
}

const QUICK_QUESTIONS = [
  "对比官方澄清与早期传闻的差异",
  "梳理本事件关键版本演化节点",
  "列出目前待核实的不确定点",
] as const;

export function EventAiAssistant({
  eventId,
  hasClaims,
  onTraceClaim,
}: {
  eventId: string;
  hasClaims: boolean;
  onTraceClaim: (claimId: string) => void;
}) {
  const [question, setQuestion] = useState<string>("");
  const [loading, setLoading] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [respData, setRespData] = useState<EventAskResponse | null>(null);

  const ask = async (customQ?: string) => {
    const qText = (customQ ?? question).trim();
    if (!qText || loading) return;
    if (customQ) setQuestion(customQ);

    setLoading(true);
    setErrorMsg(null);
    try {
      const resp = await fetch(`/api/events/${encodeURIComponent(eventId)}/ask`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ question: qText, use_llm: true }),
      });
      const data = await resp.json();
      if (!resp.ok || !data.ok) {
        setErrorMsg(data.detail || data.error || `问答失败（HTTP ${resp.status}）`);
        return;
      }
      setRespData(data as EventAskResponse);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "AI 溯源问答请求异常");
    } finally {
      setLoading(false);
    }
  };

  return (
    <section className="rounded-2xl border border-zinc-200/85 bg-white overflow-hidden shadow-2xs">
      <div className="border-b border-zinc-100 bg-[#F9F9F8] px-4 py-3 flex items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <span className="inline-flex h-6 w-6 items-center justify-center rounded-lg bg-zinc-900 text-white">
            <Bot className="h-3.5 w-3.5" />
          </span>
          <h2 className="text-xs font-semibold text-zinc-900">
            AI 证据溯源助手
          </h2>
        </div>
        <span className="text-[10px] text-zinc-400">引用直达原文 Span</span>
      </div>

      <div className="p-3.5 space-y-3">
        <div className="flex flex-wrap gap-1.5">
          {QUICK_QUESTIONS.map((qq) => (
            <button
              key={qq}
              type="button"
              disabled={!hasClaims || loading}
              onClick={() => ask(qq)}
              className="rounded-full border border-zinc-200 bg-zinc-50 px-2.5 py-1 text-left text-[11px] text-zinc-700 hover:border-blue-300 hover:bg-blue-50 hover:text-blue-700 disabled:opacity-50 transition-colors"
            >
              {qq}
            </button>
          ))}
        </div>

        <form
          onSubmit={(e) => {
            e.preventDefault();
            ask();
          }}
          className="flex gap-1.5"
        >
          <input
            type="text"
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            disabled={!hasClaims || loading}
            placeholder={
              hasClaims ? "围绕本事件证据链提问..." : "当前事件尚无证据陈述"
            }
            className="min-w-0 flex-1 rounded-xl border border-zinc-200 bg-zinc-50 px-3 py-1.5 text-xs text-zinc-800 focus:border-blue-500 focus:bg-white focus:outline-none disabled:bg-zinc-50"
          />
          <button
            type="submit"
            disabled={!hasClaims || loading || !question.trim()}
            className="inline-flex items-center gap-1 rounded-xl bg-zinc-900 px-3 py-1.5 text-xs font-medium text-white hover:bg-zinc-800 disabled:opacity-50 shrink-0 transition-colors"
          >
            {loading ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <Send className="h-3.5 w-3.5" />
            )}
          </button>
        </form>

        {errorMsg && (
          <div className="rounded-xl border border-rose-200 bg-rose-50 px-3 py-2 text-[11px] text-rose-800">
            {errorMsg}
          </div>
        )}

        {respData && (
          <div className="space-y-2.5 border-t border-zinc-100 pt-2.5">
            {respData.degraded && (
              <div className="flex items-start gap-1.5 rounded-xl border border-amber-200 bg-amber-50 px-2.5 py-1.5 text-[11px] text-amber-900">
                <AlertTriangle className="h-3.5 w-3.5 text-amber-600 shrink-0 mt-0.5" />
                <span>
                  降级模式：{respData.degraded_reason || "采用规则摘要"}
                </span>
              </div>
            )}

            <div className="rounded-xl bg-[#F9F9F8] p-3 text-xs leading-relaxed text-zinc-800 whitespace-pre-wrap">
              {respData.answer}
            </div>

            {respData.evidence_points.length > 0 && (
              <div className="space-y-1.5">
                <div className="text-[11px] font-medium text-zinc-500">
                  可点击证据要点 ({respData.evidence_points.length})
                </div>
                <div className="space-y-1.5">
                  {respData.evidence_points.map((ep, idx) => (
                    <button
                      key={`${ep.claim_id}-${idx}`}
                      type="button"
                      onClick={() => onTraceClaim(ep.claim_id)}
                      className="w-full rounded-xl border border-blue-200 bg-blue-50/75 px-3 py-2 text-left text-[11px] text-zinc-800 hover:bg-blue-100/80 hover:border-blue-300 transition-colors"
                    >
                      <div className="flex items-center justify-between gap-2 text-blue-700 font-medium mb-0.5">
                        <span className="inline-flex items-center gap-1">
                          <Eye className="h-3 w-3" />
                          <span>{ep.claim_id}</span>
                        </span>
                        <span className="rounded bg-white px-1.5 py-0.2 text-[10px] border border-blue-200">
                          定位原文 →
                        </span>
                      </div>
                      <div className="text-zinc-700 leading-snug line-clamp-2">
                        {ep.point}
                      </div>
                    </button>
                  ))}
                </div>
              </div>
            )}

            {respData.uncertainties.length > 0 && (
              <div className="rounded-xl border border-amber-200/70 bg-amber-50/50 p-2.5 text-[11px] text-amber-900">
                <span className="font-medium">待核提示：</span>
                {respData.uncertainties.join("；")}
              </div>
            )}

            <div className="flex items-center justify-between text-[10px] text-zinc-400 tabular-nums">
              <span>
                {respData.model}
                {respData.from_cache ? " (缓存)" : ""}
              </span>
              <span>{respData.latency_ms} ms</span>
            </div>
          </div>
        )}
      </div>
    </section>
  );
}
