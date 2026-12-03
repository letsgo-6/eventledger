"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import {
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  ExternalLink,
  FileText,
  GitMerge,
  Globe,
  Loader2,
  PlusCircle,
  Search,
  Sparkles,
  TrendingUp,
  Upload,
  X,
} from "lucide-react";
import type { WatchlistOption } from "@/lib/queries";
import { EvidenceTierBadge, type EvidenceTier } from "./EvidenceTierBadge";
import { StateBadge, type EventState } from "./StateBadge";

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
  amount_scope: string | null;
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
  projected_state: EventState;
  triggers_version_flip: boolean;
}

interface AnalyzeResponse {
  ok: boolean;
  entity: {
    entity_id: string;
    canonical_name: string;
    thscode: string;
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
  degraded_reasons?: string[];
  message?: string;
}

interface LiveIfindItem {
  item_id: string;
  source_channel: "ifind_notice" | "ifind_news";
  publisher: string;
  title: string;
  content_text: string;
  url: string;
  disclose_time: string | null;
  evidence_tier: EvidenceTier;
  quote: string;
  span_start: number;
  span_end: number;
  thscode: string | null;
  company_name: string;
}

interface MarketSnapshot {
  status: string;
  thscode: string | null;
  company_name?: string | null;
  latest_date: string | null;
  latest_close: number | null;
  window_return_pct: number | null;
  bars_count: number;
  disclaimer: string;
  error?: string | null;
}

interface LiveFetchResponse {
  ok: boolean;
  query: string;
  target: {
    thscode: string | null;
    company_name: string | null;
    search_keyword: string;
  };
  market_snapshot: MarketSnapshot;
  items: LiveIfindItem[];
  notice_count: number;
  news_count: number;
  degraded: boolean;
  degraded_reason: string | null;
  latency_ms: number;
}

const CHANNEL_OPTIONS = [
  { value: "ifind_notice", label: "交易所官方公告 (E1/E2)" },
  { value: "ifind_qa", label: "深沪互动易回复 (E2)" },
  { value: "ifind_news", label: "主流财经新闻 / 传闻源 (E3/E4)" },
  { value: "kuaicha_notice_meta", label: "快查仅标题公告元数据 (E3)" },
] as const;

const EXTERNAL_QUICK_PICKS = ["贵州茅台", "宁德时代", "比亚迪", "中芯国际"];

export function ImportEventModal({
  open,
  onClose,
  watchlist,
}: {
  open: boolean;
  onClose: () => void;
  watchlist: WatchlistOption[];
}) {
  const router = useRouter();
  const [activeTab, setActiveTab] = useState<"text" | "live">("text");

  // Tab 1 状态：文本/文件导入
  const [title, setTitle] = useState("");
  const [contentText, setContentText] = useState("");
  const [sourceChannel, setSourceChannel] = useState<string>("ifind_notice");
  const [publisher, setPublisher] = useState("巨潮资讯网");
  const [useCustomEntity, setUseCustomEntity] = useState(false);
  const [selectedThscode, setSelectedThscode] = useState("");
  const [customCompanyName, setCustomCompanyName] = useState("");
  const [customThscode, setCustomThscode] = useState("");

  const [analyzing, setAnalyzing] = useState(false);
  const [committing, setCommitting] = useState(false);
  const [textError, setTextError] = useState<string | null>(null);
  const [analysis, setAnalysis] = useState<AnalyzeResponse | null>(null);
  const [committedEventId, setCommittedEventId] = useState<string | null>(null);

  // Tab 2 状态：实时查 iFinD / 扶摇导入
  const [liveQuery, setLiveQuery] = useState("");
  const [fetchingLive, setFetchingLive] = useState(false);
  const [liveError, setLiveError] = useState<string | null>(null);
  const [liveResult, setLiveResult] = useState<LiveFetchResponse | null>(null);
  const [importingItemId, setImportingItemId] = useState<string | null>(null);
  const [importedMap, setImportedMap] = useState<Record<string, string>>({});

  useEffect(() => {
    if (!open) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !analyzing && !committing && !fetchingLive) {
        onClose();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [open, analyzing, committing, fetchingLive, onClose]);

  if (!open) return null;

  const effectiveThscode = useCustomEntity
    ? customThscode.trim() || undefined
    : selectedThscode.trim() || undefined;
  const effectiveCompanyName = useCustomEntity
    ? customCompanyName.trim() || undefined
    : undefined;

  const handleFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = () => {
      const txt = typeof reader.result === "string" ? reader.result : "";
      if (!title.trim()) {
        setTitle(file.name.replace(/\.(txt|md|markdown)$/i, "").slice(0, 80));
      }
      setContentText(txt.slice(0, 12000));
      setAnalysis(null);
      setCommittedEventId(null);
      setTextError(null);
    };
    reader.readAsText(file, "utf-8");
  };

  const runPreviewAnalyze = async () => {
    if (!title.trim() && !contentText.trim()) {
      setTextError("请至少填写情报标题或正文内容，或上传 .txt/.md 文件。");
      return;
    }
    setAnalyzing(true);
    setTextError(null);
    setCommittedEventId(null);
    try {
      const resp = await fetch("/api/ai/analyze", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          title: title.trim(),
          content_text: contentText.trim(),
          thscode: effectiveThscode,
          company_name: effectiveCompanyName,
          source_channel: sourceChannel,
          publisher: publisher.trim() || "用户手工导入",
          commit: false,
          use_llm: true,
        }),
      });
      const data = (await resp.json()) as AnalyzeResponse;
      if (!resp.ok || !data.ok) {
        setTextError(data.message || `解析失败 (${resp.status})`);
        return;
      }
      setAnalysis(data);
    } catch (err) {
      setTextError(err instanceof Error ? err.message : "网络请求失败");
    } finally {
      setAnalyzing(false);
    }
  };

  const commitTextImport = async (opts: { forceNew: boolean; targetEventId?: string }) => {
    setCommitting(true);
    setTextError(null);
    try {
      const resp = await fetch("/api/ai/analyze", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          title: title.trim(),
          content_text: contentText.trim(),
          thscode: effectiveThscode,
          company_name: effectiveCompanyName,
          source_channel: sourceChannel,
          publisher: publisher.trim() || "用户手工导入",
          commit: true,
          force_new_event: opts.forceNew,
          target_event_id: opts.targetEventId || undefined,
          use_llm: true,
        }),
      });
      const data = (await resp.json()) as AnalyzeResponse;
      if (!resp.ok || !data.ok || !data.committed_event_id) {
        setTextError(data.message || "建档写入未生成有效事件 ID，请检查文本或标的绑定。");
        return;
      }
      setCommittedEventId(data.committed_event_id);
      router.refresh();
    } catch (err) {
      setTextError(err instanceof Error ? err.message : "入库请求失败");
    } finally {
      setCommitting(false);
    }
  };

  const runLiveFetch = async (overrideQuery?: string) => {
    const qVal = (overrideQuery ?? liveQuery).trim();
    if (!qVal) {
      setLiveError("请输入任意上市公司名称或 6 位股票代码。");
      return;
    }
    if (overrideQuery) setLiveQuery(overrideQuery);
    setFetchingLive(true);
    setLiveError(null);
    try {
      const resp = await fetch("/api/live/fetch", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ query: qVal, notice_size: 4, news_size: 6 }),
      });
      const data = (await resp.json()) as LiveFetchResponse & { message?: string };
      if (!resp.ok || !data.ok) {
        setLiveError(data.message || `外部检索失败 (${resp.status})`);
        return;
      }
      setLiveResult(data);
    } catch (err) {
      setLiveError(err instanceof Error ? err.message : "实时接口请求异常");
    } finally {
      setFetchingLive(false);
    }
  };

  const importLiveItem = async (item: LiveIfindItem) => {
    setImportingItemId(item.item_id);
    setLiveError(null);
    try {
      const resp = await fetch("/api/ai/analyze", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          title: item.title,
          content_text: item.content_text,
          thscode: item.thscode || liveResult?.target?.thscode || undefined,
          company_name: item.company_name || liveResult?.target?.company_name || undefined,
          source_channel: item.source_channel,
          publisher: item.publisher,
          url: item.url || "",
          disclose_time: item.disclose_time || undefined,
          commit: true,
          force_new_event: true,
          use_llm: true,
        }),
      });
      const data = (await resp.json()) as AnalyzeResponse;
      if (!resp.ok || !data.ok || !data.committed_event_id) {
        setLiveError(data.message || "该条资讯导入档案库失败，请稍后重试。");
        return;
      }
      setImportedMap((prev) => ({
        ...prev,
        [item.item_id]: data.committed_event_id as string,
      }));
      router.refresh();
    } catch (err) {
      setLiveError(err instanceof Error ? err.message : "导入过程发生异常");
    } finally {
      setImportingItemId(null);
    }
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-zinc-950/40 backdrop-blur-[2px] p-4"
      onClick={() => {
        if (!analyzing && !committing && !fetchingLive) onClose();
      }}
    >
      <div
        className="w-full max-w-3xl max-h-[88vh] flex flex-col rounded-2xl border border-zinc-200 bg-white shadow-2xl overflow-hidden"
        onClick={(e) => e.stopPropagation()}
      >
        {/* 头部标题 + Tab 切换 */}
        <div className="border-b border-zinc-200/80 px-5 py-4 flex items-center justify-between gap-3 bg-[#F9F9F8]">
          <div>
            <h2 className="text-base font-semibold text-zinc-900">
              导入新情报 / 构建事件档案
            </h2>
            <p className="mt-0.5 text-xs text-zinc-500">
              支持手工贴文、本地文件上传，或实时调用 iFinD MCP 与扶摇接口一键建档（支持任意库外 A 股标的）
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1.5 text-zinc-400 hover:bg-zinc-200/70 hover:text-zinc-800"
            aria-label="关闭弹窗"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="border-b border-zinc-200/80 px-5 pt-2.5 flex items-center gap-2 bg-white">
          <button
            type="button"
            onClick={() => setActiveTab("text")}
            className={`inline-flex items-center gap-1.5 border-b-2 px-3 py-2 text-xs font-medium transition-colors ${
              activeTab === "text"
                ? "border-blue-600 text-blue-700"
                : "border-transparent text-zinc-500 hover:text-zinc-900"
            }`}
          >
            <FileText className="h-3.5 w-3.5" />
            <span>粘贴文本 / 上传文件</span>
          </button>
          <button
            type="button"
            onClick={() => setActiveTab("live")}
            className={`inline-flex items-center gap-1.5 border-b-2 px-3 py-2 text-xs font-medium transition-colors ${
              activeTab === "live"
                ? "border-blue-600 text-blue-700"
                : "border-transparent text-zinc-500 hover:text-zinc-900"
            }`}
          >
            <Globe className="h-3.5 w-3.5" />
            <span>实时查 iFinD / 扶摇导入</span>
          </button>
        </div>

        {/* 主内容区 */}
        <div className="flex-1 overflow-y-auto p-5 space-y-4">
          {activeTab === "text" ? (
            <>
              <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-zinc-200 bg-[#F9F9F8] px-3.5 py-2.5">
                <span className="text-xs text-zinc-600">
                  从本地导入公告/资讯文本（支持 .txt / .md），系统会自动抽取主张并定位 Span。
                </span>
                <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-lg border border-zinc-300 bg-white px-3 py-1.5 text-xs font-medium text-zinc-800 hover:bg-zinc-50">
                  <Upload className="h-3.5 w-3.5 text-blue-600" />
                  <span>上传本地文件</span>
                  <input
                    type="file"
                    accept=".txt,.md,.markdown"
                    onChange={handleFileChange}
                    className="hidden"
                  />
                </label>
              </div>

              <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                <div>
                  <label className="block text-[11px] font-medium text-zinc-600 mb-1">
                    情报标题
                  </label>
                  <input
                    type="text"
                    value={title}
                    onChange={(e) => setTitle(e.target.value)}
                    placeholder="例如：某公司关于重大合同签署的公告"
                    className="w-full rounded-xl border border-zinc-200 bg-white px-3 py-2 text-xs text-zinc-900 focus:border-blue-500 focus:outline-none"
                  />
                </div>
                <div className="grid grid-cols-2 gap-2">
                  <div>
                    <label className="block text-[11px] font-medium text-zinc-600 mb-1">
                      信源渠道
                    </label>
                    <select
                      value={sourceChannel}
                      onChange={(e) => setSourceChannel(e.target.value)}
                      className="w-full rounded-xl border border-zinc-200 bg-white px-2.5 py-2 text-xs text-zinc-800 focus:border-blue-500 focus:outline-none"
                    >
                      {CHANNEL_OPTIONS.map((opt) => (
                        <option key={opt.value} value={opt.value}>
                          {opt.label}
                        </option>
                      ))}
                    </select>
                  </div>
                  <div>
                    <label className="block text-[11px] font-medium text-zinc-600 mb-1">
                      发布来源
                    </label>
                    <input
                      type="text"
                      value={publisher}
                      onChange={(e) => setPublisher(e.target.value)}
                      placeholder="例如：巨潮资讯网"
                      className="w-full rounded-xl border border-zinc-200 bg-white px-2.5 py-2 text-xs text-zinc-900 focus:border-blue-500 focus:outline-none"
                    />
                  </div>
                </div>
              </div>

              {/* 标的绑定方式 */}
              <div className="rounded-xl border border-zinc-200/80 bg-[#F9F9F8] p-3 space-y-2.5">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="text-[11px] font-medium text-zinc-700">
                    标的实体绑定（支持 Watchlist 或任意库外公司）
                  </span>
                  <div className="inline-flex rounded-lg border border-zinc-200 bg-white p-0.5 text-[11px]">
                    <button
                      type="button"
                      onClick={() => setUseCustomEntity(false)}
                      className={`rounded-md px-2.5 py-1 font-medium ${
                        !useCustomEntity
                          ? "bg-zinc-900 text-white"
                          : "text-zinc-600 hover:text-zinc-900"
                      }`}
                    >
                      观察池自动匹配
                    </button>
                    <button
                      type="button"
                      onClick={() => setUseCustomEntity(true)}
                      className={`rounded-md px-2.5 py-1 font-medium ${
                        useCustomEntity
                          ? "bg-blue-600 text-white"
                          : "text-zinc-600 hover:text-zinc-900"
                      }`}
                    >
                      自定义库外公司
                    </button>
                  </div>
                </div>

                {!useCustomEntity ? (
                  <select
                    value={selectedThscode}
                    onChange={(e) => setSelectedThscode(e.target.value)}
                    className="w-full rounded-xl border border-zinc-200 bg-white px-3 py-2 text-xs text-zinc-800 focus:border-blue-500 focus:outline-none"
                  >
                    <option value="">自动从正文识别标的（推荐）</option>
                    {watchlist.map((w) => (
                      <option key={w.thscode} value={w.thscode}>
                        {w.display_name} ({w.thscode})
                      </option>
                    ))}
                  </select>
                ) : (
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                    <input
                      type="text"
                      value={customCompanyName}
                      onChange={(e) => setCustomCompanyName(e.target.value)}
                      placeholder="公司名称，例如：贵州茅台"
                      className="w-full rounded-xl border border-zinc-200 bg-white px-3 py-2 text-xs text-zinc-900 focus:border-blue-500 focus:outline-none"
                    />
                    <input
                      type="text"
                      value={customThscode}
                      onChange={(e) => setCustomThscode(e.target.value)}
                      placeholder="证券代码，例如：600519.SH"
                      className="w-full rounded-xl border border-zinc-200 bg-white px-3 py-2 text-xs text-zinc-900 focus:border-blue-500 focus:outline-none"
                    />
                  </div>
                )}
              </div>

              <div>
                <label className="block text-[11px] font-medium text-zinc-600 mb-1">
                  原文正文（系统将以 Unicode 码点精确记录 Span 切片）
                </label>
                <textarea
                  rows={5}
                  value={contentText}
                  onChange={(e) => setContentText(e.target.value)}
                  placeholder="粘贴公告片段、媒体新闻、研报摘录或传闻全文..."
                  className="w-full rounded-xl border border-zinc-200 bg-white p-3 text-xs leading-relaxed text-zinc-900 focus:border-blue-500 focus:outline-none"
                />
              </div>

              <div className="flex flex-wrap items-center justify-between gap-2">
                <button
                  type="button"
                  disabled={analyzing || committing}
                  onClick={runPreviewAnalyze}
                  className="inline-flex items-center gap-1.5 rounded-xl bg-blue-600 px-4 py-2 text-xs font-medium text-white hover:bg-blue-700 disabled:opacity-50"
                >
                  {analyzing ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  ) : (
                    <Sparkles className="h-3.5 w-3.5" />
                  )}
                  <span>{analyzing ? "抽取研判中..." : "AI 结构化抽取预演"}</span>
                </button>
                <span className="text-[11px] text-zinc-400">
                  先预演抽取结果与相似事件，确认后再落库建档
                </span>
              </div>

              {textError && (
                <div className="rounded-xl border border-rose-200 bg-rose-50 px-3.5 py-2.5 text-xs text-rose-800">
                  {textError}
                </div>
              )}

              {analysis && (
                <div className="rounded-2xl border border-zinc-200 bg-[#F9F9F8] p-4 space-y-3">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-2 text-xs">
                      <span className="font-semibold text-zinc-900">
                        预演结果：{analysis.entity?.canonical_name || "未识别主体"}
                        {analysis.entity?.thscode ? ` (${analysis.entity.thscode})` : ""}
                      </span>
                      <StateBadge state={analysis.solo_projected_state} />
                      <EvidenceTierBadge tier={analysis.solo_projected_tier} />
                    </div>
                    <span className="text-[11px] text-zinc-500">
                      抽取 {analysis.claims.length} 条主张
                    </span>
                  </div>

                  {analysis.ambiguous_mention && (
                    <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-amber-300 bg-amber-50 px-3 py-2 text-xs text-amber-950">
                      <span>
                        <AlertTriangle className="inline h-3.5 w-3.5 mr-1 text-amber-700" />
                        歧义拦截：「{analysis.ambiguous_mention.raw_mention}」可能指{" "}
                        {analysis.ambiguous_mention.candidates.join(" / ")}
                        ，请切换「自定义库外公司」或在正文填写完整名称/代码。
                      </span>
                      <Link href="/audit" className="text-blue-700 font-medium hover:underline">
                        前往消歧 →
                      </Link>
                    </div>
                  )}

                  {analysis.claims.length > 0 && (
                    <div className="space-y-1.5">
                      {analysis.claims.map((c) => (
                        <div
                          key={c.claim_id}
                          className="rounded-xl border border-zinc-200 bg-white px-3 py-2 text-xs space-y-1"
                        >
                          <div className="flex flex-wrap items-center gap-1.5">
                            <EvidenceTierBadge tier={c.evidence_tier} compact />
                            <span className="font-medium text-zinc-800">
                              {c.subject} · {c.action_code}
                            </span>
                            {c.amount_raw && (
                              <span className="rounded bg-blue-50 px-1.5 py-0.5 text-[10px] text-blue-700">
                                {c.amount_raw}
                              </span>
                            )}
                            <span className="ml-auto text-[10px] text-zinc-400 tabular-nums">
                              Span [{c.span_start}, {c.span_end}]
                            </span>
                          </div>
                          <p className="text-[11px] text-zinc-600 leading-relaxed">
                            “{c.quote}”
                          </p>
                        </div>
                      ))}
                    </div>
                  )}

                  {/* 入库操作按钮组 */}
                  {!committedEventId &&
                    analysis.claims.length > 0 &&
                    !analysis.ambiguous_mention && (
                      <div className="flex flex-wrap items-center gap-2 pt-1 border-t border-zinc-200/80">
                        <button
                          type="button"
                          disabled={committing}
                          onClick={() => commitTextImport({ forceNew: true })}
                          className="inline-flex items-center gap-1.5 rounded-xl bg-zinc-900 px-3.5 py-2 text-xs font-medium text-white hover:bg-zinc-800 disabled:opacity-50"
                        >
                          {committing ? (
                            <Loader2 className="h-3.5 w-3.5 animate-spin" />
                          ) : (
                            <PlusCircle className="h-3.5 w-3.5" />
                          )}
                          <span>作为新事件导入核心档案库</span>
                        </button>

                        {analysis.candidate_events
                          .filter((ce) => ce.same_event)
                          .slice(0, 1)
                          .map((cand) => (
                            <button
                              key={cand.event_id}
                              type="button"
                              disabled={committing}
                              onClick={() =>
                                commitTextImport({
                                  forceNew: false,
                                  targetEventId: cand.event_id,
                                })
                              }
                              className="inline-flex items-center gap-1.5 rounded-xl border border-blue-200 bg-blue-50 px-3.5 py-2 text-xs font-medium text-blue-700 hover:bg-blue-100 disabled:opacity-50"
                            >
                              <GitMerge className="h-3.5 w-3.5" />
                              <span>并入相似事件：{cand.title.slice(0, 20)}…</span>
                            </button>
                          ))}
                      </div>
                    )}

                  {committedEventId && (
                    <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-emerald-300 bg-emerald-50 px-3.5 py-2.5 text-xs text-emerald-900">
                      <span className="inline-flex items-center gap-1.5 font-medium">
                        <CheckCircle2 className="h-4 w-4 text-emerald-600" />
                        已正式建档并刷新档案库（{committedEventId}）
                      </span>
                      <Link
                        href={`/events/${committedEventId}`}
                        onClick={onClose}
                        className="inline-flex items-center gap-1 rounded-lg bg-emerald-700 px-3 py-1.5 font-medium text-white hover:bg-emerald-800"
                      >
                        <span>打开时间线</span>
                        <ArrowRight className="h-3.5 w-3.5" />
                      </Link>
                    </div>
                  )}
                </div>
              )}
            </>
          ) : (
            /* Tab 2：实时查 iFinD / 扶摇导入 */
            <>
              <div className="space-y-2.5">
                <div className="flex flex-wrap items-center gap-2">
                  <div className="relative flex-1 min-w-[220px]">
                    <Search className="pointer-events-none absolute left-3 top-2.5 h-3.5 w-3.5 text-zinc-400" />
                    <input
                      type="text"
                      value={liveQuery}
                      onChange={(e) => setLiveQuery(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === "Enter") {
                          e.preventDefault();
                          runLiveFetch();
                        }
                      }}
                      placeholder="输入任意 A 股公司名或代码，如：贵州茅台、宁德时代、600519"
                      className="w-full rounded-xl border border-zinc-200 bg-white pl-8 pr-3 py-2 text-xs text-zinc-900 focus:border-blue-500 focus:outline-none"
                    />
                  </div>
                  <button
                    type="button"
                    disabled={fetchingLive}
                    onClick={() => runLiveFetch()}
                    className="inline-flex items-center gap-1.5 rounded-xl bg-blue-600 px-4 py-2 text-xs font-medium text-white hover:bg-blue-700 disabled:opacity-50"
                  >
                    {fetchingLive ? (
                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    ) : (
                      <Globe className="h-3.5 w-3.5" />
                    )}
                    <span>{fetchingLive ? "实时拉取中..." : "实时拉取最新资讯"}</span>
                  </button>
                </div>

                <div className="flex flex-wrap items-center gap-1.5 text-[11px] text-zinc-500">
                  <span>库外热搜试一试：</span>
                  {EXTERNAL_QUICK_PICKS.map((name) => (
                    <button
                      key={name}
                      type="button"
                      disabled={fetchingLive}
                      onClick={() => runLiveFetch(name)}
                      className="rounded-full border border-zinc-200 bg-[#F9F9F8] px-2.5 py-0.5 text-zinc-700 hover:border-blue-300 hover:text-blue-700"
                    >
                      {name}
                    </button>
                  ))}
                </div>
              </div>

              {liveError && (
                <div className="rounded-xl border border-rose-200 bg-rose-50 px-3.5 py-2.5 text-xs text-rose-800">
                  {liveError}
                </div>
              )}

              {liveResult && (
                <div className="space-y-3">
                  {/* 扶摇实时行情栏 */}
                  <div className="rounded-xl border border-zinc-200 bg-[#F9F9F8] px-3.5 py-2.5 flex flex-wrap items-center justify-between gap-2 text-xs">
                    <div className="flex flex-wrap items-center gap-2">
                      <TrendingUp className="h-4 w-4 text-blue-600 shrink-0" />
                      {liveResult.market_snapshot.status === "ok" ? (
                        <>
                          <span className="font-semibold text-zinc-900">
                            {liveResult.target.company_name || liveResult.query} (
                            {liveResult.market_snapshot.thscode})
                          </span>
                          <span className="rounded-md bg-white border border-zinc-200 px-2 py-0.5 tabular-nums text-zinc-700">
                            最新收盘 {liveResult.market_snapshot.latest_close} 元（
                            {liveResult.market_snapshot.latest_date}）
                          </span>
                          {liveResult.market_snapshot.window_return_pct !== null && (
                            <span className="rounded-md bg-white border border-zinc-200 px-2 py-0.5 tabular-nums text-zinc-700">
                              近 {liveResult.market_snapshot.bars_count} 日区间{" "}
                              {liveResult.market_snapshot.window_return_pct >= 0 ? "+" : ""}
                              {liveResult.market_snapshot.window_return_pct}%
                            </span>
                          )}
                        </>
                      ) : (
                        <span className="text-zinc-600">
                          扶摇行情：{liveResult.market_snapshot.error || "暂未获取"}
                        </span>
                      )}
                    </div>
                    <span className="text-[11px] text-zinc-400">
                      {liveResult.market_snapshot.disclaimer} · 耗时 {liveResult.latency_ms}ms
                    </span>
                  </div>

                  {liveResult.degraded && liveResult.items.length === 0 && (
                    <div className="rounded-xl border border-amber-300 bg-amber-50 px-3.5 py-2.5 text-xs text-amber-900">
                      iFinD MCP 在线检索降级或无匹配条目（{liveResult.degraded_reason || "无返回"}）。
                    </div>
                  )}

                  {/* iFinD 实时资讯卡片 */}
                  <div className="space-y-2">
                    {liveResult.items.map((item) => {
                      const doneEvtId = importedMap[item.item_id];
                      const isImporting = importingItemId === item.item_id;
                      return (
                        <div
                          key={item.item_id}
                          className="rounded-xl border border-zinc-200 bg-white p-3.5 space-y-2 hover:border-zinc-300 transition-colors"
                        >
                          <div className="flex flex-wrap items-start justify-between gap-2">
                            <div className="space-y-1 min-w-0 flex-1">
                              <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
                                <EvidenceTierBadge tier={item.evidence_tier} compact />
                                <span className="rounded bg-zinc-100 px-1.5 py-0.5 text-zinc-700">
                                  {item.publisher}
                                </span>
                                <span className="text-zinc-400 tabular-nums">
                                  {item.disclose_time
                                    ? item.disclose_time.slice(0, 10)
                                    : "最近"}
                                </span>
                                {item.url && (
                                  <a
                                    href={item.url}
                                    target="_blank"
                                    rel="noreferrer"
                                    className="inline-flex items-center gap-0.5 text-blue-600 hover:underline"
                                  >
                                    <span>来源链接</span>
                                    <ExternalLink className="h-2.5 w-2.5" />
                                  </a>
                                )}
                              </div>
                              <div className="text-xs font-semibold text-zinc-900">
                                {item.title}
                              </div>
                              <p className="text-[11px] leading-relaxed text-zinc-600 line-clamp-3">
                                {item.content_text}
                              </p>
                            </div>

                            {doneEvtId ? (
                              <Link
                                href={`/events/${doneEvtId}`}
                                onClick={onClose}
                                className="inline-flex items-center gap-1 rounded-xl border border-emerald-300 bg-emerald-50 px-3 py-1.5 text-xs font-medium text-emerald-800 hover:bg-emerald-100 shrink-0"
                              >
                                <CheckCircle2 className="h-3.5 w-3.5 text-emerald-600" />
                                <span>已入库 · 查看时间线 →</span>
                              </Link>
                            ) : (
                              <button
                                type="button"
                                disabled={isImporting || Boolean(importingItemId)}
                                onClick={() => importLiveItem(item)}
                                className="inline-flex items-center gap-1.5 rounded-xl border border-blue-200 bg-blue-50 px-3 py-1.5 text-xs font-medium text-blue-700 hover:bg-blue-100 hover:border-blue-300 disabled:opacity-50 shrink-0"
                              >
                                {isImporting ? (
                                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                                ) : (
                                  <PlusCircle className="h-3.5 w-3.5" />
                                )}
                                <span>
                                  {isImporting ? "建档中..." : "一键导入档案库"}
                                </span>
                              </button>
                            )}
                          </div>
                        </div>
                      );
                    })}
                  </div>
                </div>
              )}
            </>
          )}
        </div>
      </div>
    </div>
  );
}

export function ImportEventTriggerButton({
  watchlist,
}: {
  watchlist: WatchlistOption[];
}) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button
        type="button"
        onClick={() => setOpen(true)}
        className="inline-flex items-center gap-1.5 rounded-xl bg-blue-600 px-3.5 py-2 text-xs font-medium text-white hover:bg-blue-700 transition-colors shadow-2xs"
      >
        <PlusCircle className="h-3.5 w-3.5" />
        <span>+ 导入情报 / 建档</span>
      </button>
      <ImportEventModal
        open={open}
        onClose={() => setOpen(false)}
        watchlist={watchlist}
      />
    </>
  );
}
