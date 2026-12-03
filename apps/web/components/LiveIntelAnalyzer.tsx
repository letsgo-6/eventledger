"use client";

import React, { useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import {
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  Cpu,
  GitMerge,
  Loader2,
  PlusCircle,
  Sparkles,
} from "lucide-react";
import { EvidenceTierBadge, type EvidenceTier } from "./EvidenceTierBadge";
import { StateBadge, type EventState } from "./StateBadge";
import { SpanViewer } from "./SpanViewer";
import type { WatchlistOption } from "@/lib/queries";

interface AnalyzedClaim {
  claim_id: string;
  subject: string;
  action_code: string;
  object_text: string;
  quote: string;
  span_start: number;
  span_end: number;
  claim_type: string;
  polarity: string;
  evidence_tier: EvidenceTier;
  confidence: number;
  amount_raw: string | null;
  amount_decimal: string | null;
  amount_unit: string | null;
  amount_scope: string | null;
  is_inferred_time: boolean;
  compliant: boolean;
  source_text_for_span: string;
}

interface CandidateEventMatch {
  event_id: string;
  title: string;
  current_state: EventState;
  current_tier: EvidenceTier;
  current_version_no: number;
  same_event: boolean;
  confidence: number;
  reason: string;
  differing_aspects: string[];
  projected_state: EventState;
  projected_tier: EvidenceTier;
  triggers_version_flip: boolean;
}

interface LiveAnalyzeResult {
  ok: boolean;
  run_id: string;
  language: string;
  title_only: boolean;
  entity: {
    entity_id: string;
    canonical_name: string;
    thscode: string;
    subsector: string;
  } | null;
  ambiguous_mention: {
    raw_mention: string;
    candidates: string[];
    reason: string;
  } | null;
  solo_projected_state: EventState;
  solo_projected_tier: EvidenceTier;
  claims: AnalyzedClaim[];
  candidate_events: CandidateEventMatch[];
  committed_event_id: string | null;
  llm_used: boolean;
  from_cache: boolean;
  tokens_in: number;
  tokens_out: number;
  degraded: boolean;
  degraded_reasons: string[];
  latency_ms: number;
}

const PRESET_SCENARIOS = [
  {
    id: "rumor_clarify",
    label: "场景 1：官方澄清对冲传闻",
    title: "行云科技澄清“高端算力板卡被海关扣留”传闻：目前生产经营与进出口通关正常",
    thscode: "002281.SZ",
    sourceChannel: "ifind_qa",
    publisher: "深交所互动易",
    contentText:
      "针对近日部分自媒体传播公司核心算力板卡在华南口岸被海关滞留的消息，公司郑重声明：截至本公告日，公司所有在途原材料及算力板卡产品均正常报关放行，未发生任何算力设备被海关扣留情形。相关传闻与事实严重不符，当前产能利用率维持在88%以上。",
  },
  {
    id: "e1_inquiry_reply",
    label: "场景 2：监管问询函量化回复",
    title: "关于深交所年报问询函的回复公告：高速铜缆连接器出货量同比提升",
    thscode: "002475.SZ",
    sourceChannel: "ifind_notice",
    publisher: "巨潮资讯网",
    contentText:
      "公司回复交易所问询函显示，报告期内高速铜连接及光模块互连产品实现营业收入18.40亿元，占通信互联板块收入比重提升至26.5%。相关核心客户认证已于2025年第一季度完成并进入批量交付阶段，以上数据经审计机构复核。",
  },
  {
    id: "ambiguous_entity",
    label: "场景 3：多实体歧义自动拦截",
    title: "曙光宣布新一代液冷服务器集群完成算力中心适配",
    thscode: "",
    sourceChannel: "ifind_news",
    publisher: "财联社",
    contentText:
      "记者获悉，曙光今日在行业峰会披露其浸没式液冷整机柜方案已通过华东某智算中心满载压测，单机柜散热功耗突破120kW。不过报道未明确披露具体上市主体代码。",
  },
] as const;

const POLARITY_LABELS: Record<string, string> = {
  affirmative: "正面证实",
  negative: "明确否定/澄清",
  uncertain: "不确定",
};

const CLAIM_TYPE_LABELS: Record<string, string> = {
  fact: "事实陈述",
  guidance: "业绩指引",
  rumor: "市场传闻",
  denial: "官方否认",
};

export function LiveIntelAnalyzer({
  watchlist,
}: {
  watchlist: WatchlistOption[];
}) {
  const router = useRouter();
  const [expanded, setExpanded] = useState(true);
  const [title, setTitle] = useState<string>(PRESET_SCENARIOS[0].title);
  const [thscode, setThscode] = useState<string>(PRESET_SCENARIOS[0].thscode);
  const [sourceChannel, setSourceChannel] = useState<string>(
    PRESET_SCENARIOS[0].sourceChannel
  );
  const [publisher, setPublisher] = useState<string>(PRESET_SCENARIOS[0].publisher);
  const [contentText, setContentText] = useState<string>(
    PRESET_SCENARIOS[0].contentText
  );

  const [analyzing, setAnalyzing] = useState(false);
  const [committing, setCommitting] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [result, setResult] = useState<LiveAnalyzeResult | null>(null);

  const applyPreset = (preset: (typeof PRESET_SCENARIOS)[number]) => {
    setTitle(preset.title);
    setThscode(preset.thscode);
    setSourceChannel(preset.sourceChannel);
    setPublisher(preset.publisher);
    setContentText(preset.contentText);
    setErrorMsg(null);
    setResult(null);
  };

  const runAnalyze = async (opts?: { commit?: boolean; targetEventId?: string }) => {
    const isCommit = Boolean(opts?.commit);
    if (!title.trim() && !contentText.trim()) {
      setErrorMsg("请至少输入一条情报标题或正文片段后再执行研判。");
      return;
    }

    setErrorMsg(null);
    if (isCommit) {
      setCommitting(true);
    } else {
      setAnalyzing(true);
    }

    try {
      const resp = await fetch("/api/ai/analyze", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          title: title.trim() || "未命名实时情报片段",
          content_text: contentText.trim(),
          thscode: thscode.trim() || undefined,
          source_channel: sourceChannel,
          publisher: publisher.trim() || "人工录入终端",
          commit: isCommit,
          target_event_id: opts?.targetEventId || undefined,
          use_llm: true,
        }),
      });
      const payload = await resp.json();
      if (!resp.ok || !payload.ok) {
        setErrorMsg(payload.detail || payload.error || `分析失败（HTTP ${resp.status}）`);
        return;
      }
      setResult(payload as LiveAnalyzeResult);
      if (isCommit && payload.committed_event_id) {
        router.refresh();
      }
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "实时研判请求异常");
    } finally {
      setAnalyzing(false);
      setCommitting(false);
    }
  };

  return (
    <section className="rounded-xl border border-indigo-200 bg-white shadow-sm overflow-hidden">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-indigo-100 bg-gradient-to-r from-indigo-50/80 via-slate-50 to-white px-4 py-3">
        <div className="flex items-center gap-2.5">
          <div className="flex h-7 w-7 items-center justify-center rounded-lg bg-indigo-600 text-white">
            <Sparkles className="h-4 w-4" />
          </div>
          <div>
            <div className="flex items-center gap-2">
              <h2 className="text-sm font-semibold text-slate-900">
                AI 实时情报研判台
              </h2>
              <span className="rounded-full border border-indigo-200 bg-indigo-50 px-2 py-0.5 text-[11px] font-medium text-indigo-700">
                实时抽取 · 语义归并 · Span 溯源
              </span>
            </div>
            <p className="text-xs text-slate-500">
              粘贴任意公告、新闻或互动易原文，现场执行结构化要素抽取、证据分级、歧义检测与事件状态推演
            </p>
          </div>
        </div>

        <button
          type="button"
          onClick={() => setExpanded((v) => !v)}
          className="rounded border border-slate-200 bg-white px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50"
        >
          {expanded ? "收起研判台" : "展开研判台"}
        </button>
      </div>

      {expanded && (
        <div className="p-4 space-y-4">
          {/* 一键测试场景 */}
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-xs font-medium text-slate-500">快速载入场景：</span>
            {PRESET_SCENARIOS.map((preset) => (
              <button
                key={preset.id}
                type="button"
                onClick={() => applyPreset(preset)}
                className="rounded-full border border-slate-200 bg-slate-50 px-3 py-1 text-xs text-slate-700 hover:border-indigo-300 hover:bg-indigo-50 hover:text-indigo-800 transition-colors"
              >
                {preset.label}
              </button>
            ))}
          </div>

          {/* 输入表单 */}
          <div className="grid gap-3 md:grid-cols-12">
            <div className="md:col-span-6">
              <label className="block text-[11px] font-medium text-slate-600 mb-1">
                情报标题
              </label>
              <input
                type="text"
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                placeholder="输入公告/新闻标题..."
                className="w-full rounded-md border border-slate-200 px-3 py-1.5 text-sm text-slate-800 focus:border-indigo-400 focus:outline-none"
              />
            </div>

            <div className="md:col-span-2">
              <label className="block text-[11px] font-medium text-slate-600 mb-1">
                关联标的（可选）
              </label>
              <select
                value={thscode}
                onChange={(e) => setThscode(e.target.value)}
                className="w-full rounded-md border border-slate-200 bg-white px-2.5 py-1.5 text-sm text-slate-800 focus:border-indigo-400 focus:outline-none"
              >
                <option value="">自动识别 / 测试消歧</option>
                {watchlist.map((w) => (
                  <option key={w.thscode} value={w.thscode}>
                    {w.display_name} ({w.thscode})
                  </option>
                ))}
              </select>
            </div>

            <div className="md:col-span-2">
              <label className="block text-[11px] font-medium text-slate-600 mb-1">
                来源渠道
              </label>
              <select
                value={sourceChannel}
                onChange={(e) => setSourceChannel(e.target.value)}
                className="w-full rounded-md border border-slate-200 bg-white px-2.5 py-1.5 text-sm text-slate-800 focus:border-indigo-400 focus:outline-none"
              >
                <option value="ifind_notice">交易所正式公告</option>
                <option value="ifind_qa">互动易 / 监管问答</option>
                <option value="ifind_news">财经媒体 / 资讯快讯</option>
                <option value="kuaicha_notice_meta">仅标题元信息 (快查)</option>
              </select>
            </div>

            <div className="md:col-span-2">
              <label className="block text-[11px] font-medium text-slate-600 mb-1">
                发布来源
              </label>
              <input
                type="text"
                value={publisher}
                onChange={(e) => setPublisher(e.target.value)}
                placeholder="例如：巨潮资讯网"
                className="w-full rounded-md border border-slate-200 px-2.5 py-1.5 text-sm text-slate-800 focus:border-indigo-400 focus:outline-none"
              />
            </div>

            <div className="md:col-span-12">
              <label className="block text-[11px] font-medium text-slate-600 mb-1">
                情报原文正文
              </label>
              <textarea
                rows={3}
                value={contentText}
                onChange={(e) => setContentText(e.target.value)}
                placeholder="粘贴公告、快讯或互动易回复原文..."
                className="w-full rounded-md border border-slate-200 px-3 py-2 text-sm text-slate-800 leading-relaxed focus:border-indigo-400 focus:outline-none"
              />
            </div>
          </div>

          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="text-[11px] text-slate-500">
              提示：首次分析仅做实时推理演练（不写库）；确认无误后可一键归并至已有事件或生成新事件档案。
            </div>
            <button
              type="button"
              disabled={analyzing || committing}
              onClick={() => runAnalyze({ commit: false })}
              className="inline-flex items-center gap-1.5 rounded-md bg-indigo-600 px-4 py-1.5 text-xs font-medium text-white hover:bg-indigo-700 disabled:opacity-60 transition-colors"
            >
              {analyzing ? (
                <>
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  <span>正在研判中...</span>
                </>
              ) : (
                <>
                  <Cpu className="h-3.5 w-3.5" />
                  <span>运行 AI 实时研判</span>
                </>
              )}
            </button>
          </div>

          {errorMsg && (
            <div className="rounded-md border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-800">
              {errorMsg}
            </div>
          )}

          {/* 研判结果 */}
          {result && (
            <div className="rounded-lg border border-slate-200 bg-slate-50/70 p-4 space-y-4">
              {/* 顶部摘要元信息 */}
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 pb-3">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-xs font-semibold text-slate-800">
                    研判结论
                  </span>
                  <StateBadge state={result.solo_projected_state} />
                  <EvidenceTierBadge tier={result.solo_projected_tier} />
                  {result.entity && (
                    <span className="rounded border border-slate-200 bg-white px-2 py-0.5 text-xs text-slate-700">
                      {result.entity.canonical_name} ({result.entity.thscode})
                    </span>
                  )}
                </div>

                <div className="flex flex-wrap items-center gap-2 text-[11px] text-slate-500 tabular-nums">
                  <span className="rounded bg-white px-2 py-0.5 border border-slate-200">
                    {result.llm_used
                      ? result.from_cache
                        ? "DeepSeek (命中缓存)"
                        : "DeepSeek 实时推理"
                      : "规则引擎兜底"}
                  </span>
                  <span>耗时 {result.latency_ms} ms</span>
                  {(result.tokens_in > 0 || result.tokens_out > 0) && (
                    <span>
                      Tokens {result.tokens_in}/{result.tokens_out}
                    </span>
                  )}
                </div>
              </div>

              {result.degraded && (
                <div className="flex items-start gap-2 rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900">
                  <AlertTriangle className="h-4 w-4 text-amber-600 shrink-0 mt-0.5" />
                  <div>
                    已触发安全降级：{result.degraded_reasons.join("；") || "模型未响应，使用确定性规则"}
                  </div>
                </div>
              )}

              {result.ambiguous_mention && (
                <div className="flex items-start gap-2 rounded-md border border-amber-300 bg-amber-50 px-3 py-2.5 text-xs text-amber-950">
                  <AlertTriangle className="h-4 w-4 text-amber-600 shrink-0 mt-0.5" />
                  <div className="space-y-1">
                    <div className="font-semibold">
                      检测到歧义简称「{result.ambiguous_mention.raw_mention}」，已阻止自动并表
                    </div>
                    <div className="text-amber-900">
                      候选主体：{result.ambiguous_mention.candidates.join(" / ")} ·{" "}
                      {result.ambiguous_mention.reason}
                    </div>
                  </div>
                </div>
              )}

              {result.committed_event_id && (
                <div className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-emerald-300 bg-emerald-50 px-3 py-2.5 text-xs text-emerald-950">
                  <div className="flex items-center gap-2 font-medium">
                    <CheckCircle2 className="h-4 w-4 text-emerald-600 shrink-0" />
                    <span>
                      已成功入库并更新只读模型（事件 ID：{result.committed_event_id}）
                    </span>
                  </div>
                  <Link
                    href={`/events/${result.committed_event_id}`}
                    className="inline-flex items-center gap-1 rounded bg-emerald-700 px-2.5 py-1 text-xs font-medium text-white hover:bg-emerald-800"
                  >
                    <span>查看事件时间线</span>
                    <ArrowRight className="h-3.5 w-3.5" />
                  </Link>
                </div>
              )}

              {/* 抽取出的 Claims + Span 高亮 */}
              <div className="space-y-2">
                <div className="text-xs font-semibold text-slate-700">
                  抽取结构化事实主张 ({result.claims.length} 条)
                </div>
                {result.claims.length === 0 ? (
                  <div className="rounded border border-dashed border-slate-300 bg-white p-3 text-xs text-slate-500">
                    未能从输入文本中抽取到有效陈述，请补充完整主谓宾句子后重试。
                  </div>
                ) : (
                  <div className="space-y-2.5">
                    {result.claims.map((c) => (
                      <div
                        key={c.claim_id}
                        className="rounded-lg border border-slate-200 bg-white p-3 space-y-2"
                      >
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <div className="flex flex-wrap items-center gap-1.5 text-xs">
                            <EvidenceTierBadge tier={c.evidence_tier} compact />
                            <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[11px] font-medium text-slate-700">
                              {CLAIM_TYPE_LABELS[c.claim_type] || c.claim_type}
                            </span>
                            <span className="rounded bg-indigo-50 px-1.5 py-0.5 text-[11px] font-medium text-indigo-700">
                              {POLARITY_LABELS[c.polarity] || c.polarity}
                            </span>
                            {c.amount_raw && (
                              <span className="rounded bg-emerald-50 px-1.5 py-0.5 text-[11px] font-medium text-emerald-800">
                                量化：{c.amount_raw}
                                {c.amount_scope ? ` (${c.amount_scope})` : ""}
                              </span>
                            )}
                          </div>
                          <span className="text-[11px] text-slate-500 tabular-nums">
                            置信度 {Math.round(c.confidence * 100)}%
                          </span>
                        </div>

                        <div className="text-sm font-medium text-slate-900">
                          {c.subject} · {c.action_code} → {c.object_text}
                        </div>

                        <SpanViewer
                          contentText={c.source_text_for_span}
                          title={title}
                          spanStart={c.span_start}
                          spanEnd={c.span_end}
                          titleOnly={result.title_only}
                        />
                      </div>
                    ))}
                  </div>
                )}
              </div>

              {/* 语义归并候选事件 & 一键入库 */}
              <div className="space-y-2">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="text-xs font-semibold text-slate-700">
                    语义事件归并判别（Top-{result.candidate_events.length} 已有档案对比）
                  </div>
                  {!result.committed_event_id && result.claims.length > 0 && (
                    <button
                      type="button"
                      disabled={committing || Boolean(result.ambiguous_mention)}
                      onClick={() => runAnalyze({ commit: true })}
                      className="inline-flex items-center gap-1 rounded border border-slate-300 bg-white px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-100 disabled:opacity-50"
                    >
                      <PlusCircle className="h-3.5 w-3.5" />
                      <span>{committing ? "入库中..." : "独立创建为新事件"}</span>
                    </button>
                  )}
                </div>

                {result.candidate_events.length === 0 ? (
                  <div className="rounded border border-slate-200 bg-white px-3 py-2.5 text-xs text-slate-500">
                    库内暂无同主体相似事件，若需追踪可点击上方「独立创建为新事件」。
                  </div>
                ) : (
                  <div className="space-y-2">
                    {result.candidate_events.map((cand) => (
                      <div
                        key={cand.event_id}
                        className={`rounded-lg border p-3 space-y-2 ${
                          cand.same_event
                            ? "border-indigo-300 bg-indigo-50/40"
                            : "border-slate-200 bg-white"
                        }`}
                      >
                        <div className="flex flex-wrap items-start justify-between gap-2">
                          <div className="space-y-1">
                            <div className="flex flex-wrap items-center gap-2">
                              <span
                                className={`inline-flex items-center gap-1 rounded px-2 py-0.5 text-[11px] font-semibold ${
                                  cand.same_event
                                    ? "bg-indigo-600 text-white"
                                    : "bg-slate-100 text-slate-600"
                                }`}
                              >
                                <GitMerge className="h-3 w-3" />
                                {cand.same_event ? "判定为同一事件" : "独立事件（不合并）"}
                              </span>
                              <span className="text-[11px] text-slate-500 tabular-nums">
                                归并置信度 {Math.round(cand.confidence * 100)}%
                              </span>
                              {cand.triggers_version_flip && (
                                <span className="rounded bg-amber-100 px-2 py-0.5 text-[11px] font-medium text-amber-900">
                                  将触发版本跃迁：{cand.current_state} → {cand.projected_state}
                                </span>
                              )}
                            </div>

                            <Link
                              href={`/events/${cand.event_id}`}
                              className="block text-sm font-medium text-slate-900 hover:text-indigo-700"
                            >
                              {cand.title}
                            </Link>
                          </div>

                          {!result.committed_event_id && (
                            <button
                              type="button"
                              disabled={committing || Boolean(result.ambiguous_mention)}
                              onClick={() =>
                                runAnalyze({ commit: true, targetEventId: cand.event_id })
                              }
                              className="inline-flex items-center gap-1 rounded bg-indigo-600 px-3 py-1 text-xs font-medium text-white hover:bg-indigo-700 disabled:opacity-50 shrink-0"
                            >
                              {committing ? "写入中..." : "确认并入时间线"}
                            </button>
                          )}
                        </div>

                        <div className="text-xs text-slate-700 leading-relaxed">
                          <span className="font-medium text-slate-800">AI 归并理由：</span>
                          {cand.reason}
                        </div>

                        {cand.differing_aspects.length > 0 && (
                          <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
                            <span className="text-slate-500">要素差异：</span>
                            {cand.differing_aspects.map((aspect) => (
                              <span
                                key={aspect}
                                className="rounded border border-slate-200 bg-white px-1.5 py-0.5 text-slate-700"
                              >
                                {aspect}
                              </span>
                            ))}
                          </div>
                        )}
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </div>
          )}
        </div>
      )}
    </section>
  );
}
