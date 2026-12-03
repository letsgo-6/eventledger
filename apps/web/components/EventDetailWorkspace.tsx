"use client";

import React, { Suspense, useMemo, useState } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import {
  ChevronDown,
  ChevronRight,
  Clock,
  ExternalLink,
  Eye,
  FileText,
  Layers,
  MessageSquare,
  Radio,
  Scale,
  ShieldAlert,
  SlidersHorizontal,
} from "lucide-react";
import type { ClaimDetail, EventDetailData } from "@/lib/queries";
import { ConflictCard } from "./ConflictCard";
import { EmptyEvidence } from "./EmptyEvidence";
import { EvidenceTierBadge } from "./EvidenceTierBadge";
import { ClaimHumanEditControls, EventHumanOpsBox } from "./HumanActionsPanel";
import { EventAiAssistant } from "./EventAiAssistant";
import { HumanEditMarker } from "./HumanEditMarker";
import { MarketWindowCard } from "./MarketWindowCard";
import { SourceError } from "./SourceError";
import { SpanViewer } from "./SpanViewer";
import { StateBadge } from "./StateBadge";
import { TimeQuad } from "./TimeQuad";
import { VersionSwitcher } from "./VersionSwitcher";
import { WatchButton } from "./WatchButton";

const POLARITY_LABEL: Record<string, { label: string; cls: string }> = {
  deny: { label: "否认 / 澄清不实", cls: "bg-rose-50 text-rose-800 border-rose-200" },
  correct: { label: "更正 / 调整口径", cls: "bg-indigo-50 text-indigo-800 border-indigo-200" },
  affirm: { label: "确认 / 肯定陈述", cls: "bg-emerald-50 text-emerald-800 border-emerald-200" },
  neutral: { label: "中性陈述", cls: "bg-slate-100 text-slate-700 border-slate-200" },
};

const SHANGHAI_SHORT_FMT = new Intl.DateTimeFormat("zh-CN", {
  timeZone: "Asia/Shanghai",
  month: "2-digit",
  day: "2-digit",
  hour: "2-digit",
  minute: "2-digit",
  hour12: false,
});

function shortTime(iso: string | null | undefined): string {
  if (!iso) return "未知";
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? "未知" : SHANGHAI_SHORT_FMT.format(d);
}

const SCOPE_LABEL: Record<string, string> = {
  new: "新增口径",
  cumulative: "累计/在手口径",
  framework: "框架协议口径",
  intent: "意向/预测口径",
  unknown: "口径未明",
};

function trackStyle(claimType: ClaimDetail["claim_type"]): {
  trackName: string;
  borderCls: string;
  Icon: React.ComponentType<{ className?: string }>;
} {
  if (claimType === "fact") {
    return { trackName: "事实轨", borderCls: "border-solid border-slate-300", Icon: FileText };
  }
  if (claimType === "rumor") {
    return { trackName: "传闻轨", borderCls: "border-dotted border-slate-400", Icon: Radio };
  }
  return { trackName: "观点/推断轨", borderCls: "border-dashed border-slate-300", Icon: MessageSquare };
}

function VersionSwitcherWithUrl({
  versions,
  defaultVersionNo,
  onTraceClaim,
}: {
  versions: NonNullable<EventDetailData["readModel"]["versions"]>;
  defaultVersionNo: number;
  onTraceClaim: (claimId: string) => void;
}) {
  const sp = useSearchParams();
  const vParam = Number(sp.get("v"));
  const selectedV = Number.isInteger(vParam) && vParam > 0 ? vParam : defaultVersionNo;

  return (
    <VersionSwitcher
      versions={versions}
      selectedVersionNo={selectedV}
      onTraceClaim={onTraceClaim}
    />
  );
}

export function EventDetailWorkspace({
  detail,
  publicDemo,
}: {
  detail: EventDetailData;
  publicDemo: boolean;
}) {
  const {
    readModel,
    claims,
    boundaryDocs,
    humanOverrides,
    mentions,
    mergeTargets,
    aiMergeReasons,
    isWatched,
  } = detail;
  const [showMergeReasons, setShowMergeReasons] = useState(false);
  const [showTimeQuad, setShowTimeQuad] = useState(false);
  const [showHumanOps, setShowHumanOps] = useState(false);
  const [showAllClaims, setShowAllClaims] = useState(false);
  const [expandedClaimOps, setExpandedClaimOps] = useState<Record<string, boolean>>({});
  const [selectedClaimId, setSelectedClaimId] = useState<string | null>(
    claims[0]?.claim_id ?? null
  );
  const [expandedDocs, setExpandedDocs] = useState<Record<string, boolean>>(() => {
    const first = claims[0]?.claim_id;
    return first ? { [first]: true } : {};
  });
  const [activeTrackFilter, setActiveTrackFilter] = useState<"all" | "fact" | "opinion_inference" | "rumor">("all");

  const claimsMap = useMemo(() => {
    const m: Record<string, ClaimDetail> = {};
    for (const c of claims) {
      m[c.claim_id] = c;
    }
    return m;
  }, [claims]);

  const handleTraceClaim = (claimId: string) => {
    setShowAllClaims(true);
    setSelectedClaimId(claimId);
    setExpandedDocs((prev) => ({ ...prev, [claimId]: true }));
    setActiveTrackFilter("all");
    if (typeof window !== "undefined") {
      window.requestAnimationFrame(() => {
        const el = document.getElementById(`claim-card-${claimId}`);
        if (el) {
          el.scrollIntoView({ behavior: "smooth", block: "center" });
        }
      });
    }
  };

  const toggleExpand = (claimId: string) => {
    setExpandedDocs((prev) => ({ ...prev, [claimId]: !prev[claimId] }));
  };

  const visibleClaims = useMemo(() => {
    if (activeTrackFilter === "all") return claims;
    if (activeTrackFilter === "fact") return claims.filter((c) => c.claim_type === "fact");
    if (activeTrackFilter === "rumor") return claims.filter((c) => c.claim_type === "rumor");
    return claims.filter((c) => c.claim_type === "opinion" || c.claim_type === "inference");
  }, [claims, activeTrackFilter]);

  const trackCounts = useMemo(
    () => ({
      all: claims.length,
      fact: claims.filter((c) => c.claim_type === "fact").length,
      opinion_inference: claims.filter((c) => c.claim_type === "opinion" || c.claim_type === "inference").length,
      rumor: claims.filter((c) => c.claim_type === "rumor").length,
    }),
    [claims]
  );

  const cluesOnly = !readModel.has_valid_evidence;
  const versions = readModel.versions ?? [];
  const conflicts = readModel.conflicts ?? [];
  const amountGroups = readModel.amount_groups_by_scope ?? {};
  const activeOverrides = humanOverrides && humanOverrides.length > 0 ? humanOverrides : (readModel.human_overrides ?? []);
  const activeMentions = mentions && mentions.length > 0 ? mentions : (readModel.unresolved_mentions ?? []);
  const uniqueDocCount = readModel.total_doc_count ?? new Set(claims.map((c) => c.doc_id)).size;
  const uniqueClusterCount =
    readModel.independent_cluster_count ??
    Math.max(1, new Set(claims.map((c) => c.cluster_id).filter(Boolean)).size);

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-zinc-500">
        <div className="flex items-center gap-2 min-w-0">
          <Link href="/events" className="hover:text-zinc-900">
            核心档案库
          </Link>
          <span>/</span>
          <span className="font-medium text-zinc-800 truncate">
            {readModel.entity.canonical_name} ({readModel.entity.thscode})
          </span>
          <span className="hidden sm:inline font-mono text-[11px] text-zinc-400">
            {readModel.event_id}
          </span>
        </div>
        <div className="tabular-nums text-[11px] text-zinc-400">
          v{readModel.current_version_no} · 更新于 {shortTime(readModel.built_at)}
        </div>
      </div>

      {readModel.degraded && (
        <div className="rounded-2xl border border-amber-300 bg-amber-50 px-4 py-3 text-xs text-amber-900 flex items-start gap-2.5">
          <ShieldAlert className="h-4 w-4 text-amber-600 shrink-0 mt-0.5" />
          <div>
            <div className="font-semibold">当前部分结论采用确定性规则兜底</div>
            <div className="mt-0.5 text-amber-800">
              原因：{readModel.degraded_reasons.join("；") || "规则兜底模式"}
            </div>
          </div>
        </div>
      )}

      <div className="grid gap-6 lg:grid-cols-12 items-start">
        <div className="lg:col-span-8 space-y-5">
          {/* 结论区 */}
          <section className="rounded-2xl border border-zinc-200/85 bg-white p-5 space-y-4">
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div className="space-y-2">
                <div className="flex flex-wrap items-center gap-1.5">
                  <StateBadge state={readModel.state} isStale={readModel.is_stale} />
                  <EvidenceTierBadge tier={readModel.evidence_tier} />
                  <span className="rounded-full border border-zinc-200 bg-zinc-50 px-2.5 py-0.5 text-[11px] text-zinc-600 tabular-nums">
                    {uniqueClusterCount} 独立信源簇 · {uniqueDocCount} 篇
                  </span>
                  <HumanEditMarker overrides={activeOverrides} compact />
                </div>
                <h1 className="text-lg font-semibold text-zinc-900">{readModel.title}</h1>
              </div>

              {!publicDemo && (
                <WatchButton
                  targetType="event"
                  targetId={readModel.event_id}
                  initialWatched={isWatched}
                />
              )}
            </div>

            <p className="rounded-xl border border-zinc-200/80 bg-[#F9F9F8] px-4 py-3 text-sm leading-6 text-zinc-800">
              {readModel.one_liner}
            </p>

            {/* 默认直观外露的一行四维时间条（发生 / 披露 / 抓取 / 更新），可展开详细时差 */}
            <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-zinc-200/80 bg-[#F9F9F8] px-3.5 py-2 text-xs text-zinc-600 tabular-nums">
              <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
                <span className="inline-flex items-center gap-1">
                  <Clock className="h-3.5 w-3.5 text-zinc-400" />
                  <span className="text-zinc-400">发生</span>
                  <span className="font-medium text-zinc-800">
                    {shortTime(readModel.time_quad.event_time)}
                  </span>
                  {readModel.time_quad.is_inferred_time && (
                    <span className="rounded bg-amber-100 px-1 py-0.2 text-[10px] text-amber-800">
                      推算
                    </span>
                  )}
                </span>
                <span>
                  <span className="text-zinc-400">披露</span>{" "}
                  <span className="font-medium text-zinc-800">
                    {shortTime(readModel.time_quad.disclose_time)}
                  </span>
                </span>
                <span>
                  <span className="text-zinc-400">抓取</span>{" "}
                  <span className="font-medium text-zinc-800">
                    {shortTime(readModel.time_quad.fetch_time)}
                  </span>
                </span>
                <span>
                  <span className="text-zinc-400">更新</span>{" "}
                  <span className="font-medium text-zinc-800">
                    {shortTime(readModel.time_quad.update_time)}
                  </span>
                </span>
              </div>

              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => setShowTimeQuad((v) => !v)}
                  className={`inline-flex items-center gap-1 rounded-lg border px-2.5 py-1 text-[11px] font-medium transition-colors ${
                    showTimeQuad
                      ? "border-zinc-900 bg-zinc-900 text-white"
                      : "border-zinc-200 bg-white text-zinc-700 hover:bg-zinc-100"
                  }`}
                >
                  <span>{showTimeQuad ? "收起时差" : "详细时差"}</span>
                </button>

                {!publicDemo && (
                  <button
                    type="button"
                    onClick={() => setShowHumanOps((v) => !v)}
                    className={`inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1 text-[11px] font-medium transition-colors ${
                      showHumanOps
                        ? "border-blue-600 bg-blue-600 text-white"
                        : "border-zinc-300 bg-white text-zinc-800 hover:bg-zinc-100"
                    }`}
                  >
                    <SlidersHorizontal className="h-3 w-3" />
                    <span>人工核验与纠偏工作台</span>
                  </button>
                )}
              </div>
            </div>

            {showTimeQuad && (
              <TimeQuad
                eventTime={readModel.time_quad.event_time}
                discloseTime={readModel.time_quad.disclose_time}
                fetchTime={readModel.time_quad.fetch_time}
                updateTime={readModel.time_quad.update_time}
                isInferredTime={readModel.time_quad.is_inferred_time}
              />
            )}

            <HumanEditMarker overrides={activeOverrides} />

            {!publicDemo && showHumanOps && (
              <EventHumanOpsBox
                eventId={readModel.event_id}
                currentTitle={readModel.title}
                currentOneLiner={readModel.one_liner}
                currentState={readModel.state}
                currentTier={readModel.evidence_tier}
                mergeTargets={mergeTargets ?? []}
              />
            )}

            {cluesOnly && (
              <EmptyEvidence
                clueCount={claims.length}
                clues={claims.map((c) => ({
                  id: c.claim_id,
                  title: c.doc_title,
                  quote: c.quote,
                }))}
              />
            )}

            <div className="grid gap-4 md:grid-cols-2 pt-1">
              <div className="rounded-xl border border-zinc-200/80 bg-white p-3.5">
                <div className="text-xs font-semibold text-zinc-900 mb-2 flex items-center justify-between">
                  <span>已核实事实</span>
                  <span className="text-zinc-400 tabular-nums">{readModel.facts.length}</span>
                </div>
                {readModel.facts.length === 0 ? (
                  <p className="text-xs text-zinc-500">暂无满足 E1–E3 规则护栏的事实结论。</p>
                ) : (
                  <ul className="space-y-2">
                    {readModel.facts.map((f, idx) => (
                      <li key={`${f.claim_id}-${idx}`}>
                        <button
                          type="button"
                          onClick={() => handleTraceClaim(f.claim_id)}
                          className={`w-full text-left rounded-xl border px-3 py-2 text-xs leading-5 transition-colors ${
                            selectedClaimId === f.claim_id
                              ? "border-blue-400 bg-blue-50/40 text-zinc-950"
                              : "border-zinc-200 hover:border-blue-300 text-zinc-700"
                          }`}
                        >
                          <div className="flex items-start justify-between gap-2">
                            <div>
                              <span className="font-medium text-emerald-700 mr-1">[{f.evidence_tier}]</span>
                              <span>{f.text.replace(/^\[E\d\]\s*/, "")}</span>
                            </div>
                            <span className="inline-flex items-center gap-1 rounded-md border border-blue-200 bg-blue-50 px-2 py-0.5 text-[10px] font-medium text-blue-700 shrink-0">
                              <Eye className="h-3 w-3" />
                              定位原文
                            </span>
                          </div>
                        </button>
                      </li>
                    ))}
                  </ul>
                )}
              </div>

              <div className="rounded-xl border border-dashed border-zinc-200 bg-[#F9F9F8] p-3.5">
                <div className="text-xs font-semibold text-zinc-600 mb-2 flex items-center justify-between">
                  <span>推断 / 观点 / 传闻线索</span>
                  <span className="text-zinc-400 tabular-nums">{readModel.inferences.length}</span>
                </div>
                {readModel.inferences.length === 0 ? (
                  <p className="text-xs text-zinc-400">暂无未确认推断或传闻线索。</p>
                ) : (
                  <ul className="space-y-2">
                    {readModel.inferences.map((inf, idx) => (
                      <li key={`${inf.claim_id}-${idx}`}>
                        <button
                          type="button"
                          onClick={() => handleTraceClaim(inf.claim_id)}
                          className={`w-full text-left rounded-xl border border-dashed px-3 py-2 text-xs leading-5 transition-colors ${
                            selectedClaimId === inf.claim_id
                              ? "border-blue-400 bg-white text-zinc-900"
                              : "border-zinc-300 bg-white hover:border-blue-300 text-zinc-600"
                          }`}
                        >
                          <div className="flex items-start justify-between gap-2">
                            <span>{inf.text}</span>
                            <span className="inline-flex items-center gap-1 rounded-md border border-blue-200 bg-blue-50 px-2 py-0.5 text-[10px] font-medium text-blue-700 shrink-0">
                              <Eye className="h-3 w-3" />
                              查看引文
                            </span>
                          </div>
                        </button>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            </div>

            {readModel.unknowns && readModel.unknowns.length > 0 && (
              <div className="rounded border border-slate-200 bg-slate-50 px-3 py-2 text-xs text-slate-600">
                <span className="font-semibold text-slate-700">待核实与信息缺口：</span>
                {readModel.unknowns.join("；")}
              </div>
            )}
          </section>

          {/* 版本切换与 Diff 高亮区 */}
          {versions.length > 0 && (
            <Suspense fallback={<div className="h-32 rounded-lg border border-slate-200 bg-white animate-pulse" />}>
              <VersionSwitcherWithUrl
                versions={versions}
                defaultVersionNo={readModel.current_version_no}
                onTraceClaim={handleTraceClaim}
              />
            </Suspense>
          )}

          {/* 冲突对照卡 */}
          <ConflictCard
            conflicts={conflicts}
            claimsMap={claimsMap}
            onTraceClaim={handleTraceClaim}
          />

          {/* 三轨时间线 */}
          <section className="rounded-2xl border border-zinc-200/85 bg-white p-5 space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <h2 className="text-base font-semibold text-zinc-900">三轨证据时间线</h2>
                <p className="text-xs text-zinc-500 mt-0.5">
                  实线 事实轨 · 虚线 观点/推断轨 · 点线 传闻轨（同簇转载自动折叠不升权）
                </p>
              </div>
              <div className="flex flex-wrap items-center gap-1.5 text-xs">
                {(
                  [
                    ["all", `全部 (${trackCounts.all})`],
                    ["fact", `事实 (${trackCounts.fact})`],
                    ["opinion_inference", `观点 (${trackCounts.opinion_inference})`],
                    ["rumor", `传闻 (${trackCounts.rumor})`],
                  ] as const
                ).map(([key, label]) => (
                  <button
                    key={key}
                    type="button"
                    onClick={() => setActiveTrackFilter(key)}
                    className={`rounded-full border px-2.5 py-1 font-medium transition-colors ${
                      activeTrackFilter === key
                        ? "border-zinc-900 bg-zinc-900 text-white"
                        : "border-zinc-200 bg-white text-zinc-600 hover:bg-zinc-50"
                    }`}
                  >
                    {label}
                  </button>
                ))}
              </div>
            </div>

            <div className="space-y-3">
              {(showAllClaims ? visibleClaims : visibleClaims.slice(0, 8)).map((claim) => {
                const { trackName, borderCls, Icon } = trackStyle(claim.claim_type);
                const isSelected = selectedClaimId === claim.claim_id;
                const isExpanded = Boolean(expandedDocs[claim.claim_id]);
                const isOpsOpen = Boolean(expandedClaimOps[claim.claim_id]);
                const pol = POLARITY_LABEL[claim.polarity] ?? POLARITY_LABEL.neutral;

                return (
                  <article
                    key={claim.claim_id}
                    id={`claim-card-${claim.claim_id}`}
                    className={`rounded-2xl border ${borderCls} p-4 transition-colors ${
                      isSelected ? "ring-2 ring-blue-500/20 bg-blue-50/20" : "bg-white"
                    }`}
                  >
                    <div className="flex flex-wrap items-start justify-between gap-2">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span className="inline-flex items-center gap-1 rounded-full bg-zinc-100 px-2 py-0.5 text-[11px] font-medium text-zinc-700">
                          <Icon className="h-3 w-3" />
                          <span>{trackName}</span>
                        </span>
                        <EvidenceTierBadge tier={claim.evidence_tier} compact />
                        <span className={`rounded-full border px-2 py-0.5 text-[11px] ${pol.cls}`}>
                          {pol.label}
                        </span>
                        {claim.title_only && (
                          <span className="rounded-full border border-amber-200 bg-amber-50 px-2 py-0.5 text-[11px] text-amber-800">
                            仅标题
                          </span>
                        )}
                        {claim.is_reprint && (
                          <span className="rounded-full border border-zinc-200 bg-zinc-100 px-2 py-0.5 text-[11px] text-zinc-600">
                            旧闻/转载
                          </span>
                        )}
                        {claim.cluster_doc_count > 1 && (
                          <span className="inline-flex items-center gap-1 rounded-full border border-zinc-200 bg-zinc-50 px-2 py-0.5 text-[11px] text-zinc-600">
                            <Layers className="h-3 w-3" />
                            <span>同簇 {claim.cluster_doc_count} 篇</span>
                          </span>
                        )}
                      </div>

                      <div className="text-[11px] text-zinc-400 tabular-nums">
                        {claim.publisher} · 披露 {shortTime(claim.disclose_time)}
                      </div>
                    </div>

                    <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2">
                      <h3 className="text-sm font-medium text-zinc-900">{claim.doc_title}</h3>
                      {claim.url && (
                        <a
                          href={claim.url}
                          target="_blank"
                          rel="noreferrer"
                          className="inline-flex items-center gap-1 rounded-md border border-zinc-200 bg-zinc-50 px-2 py-0.5 text-[11px] font-medium text-zinc-700 hover:border-blue-300 hover:text-blue-700"
                        >
                          <span>原文链接</span>
                          <ExternalLink className="h-3 w-3" />
                        </a>
                      )}
                    </div>

                    <p className="mt-2 rounded-xl border-l-2 border-blue-500/60 bg-[#F9F9F8] px-3 py-2 text-xs leading-5 text-zinc-800">
                      “{claim.quote}”
                    </p>

                    {claim.amount_raw && (
                      <div className="mt-2 flex flex-wrap items-center gap-2.5 text-xs text-zinc-600 tabular-nums">
                        <span>金额：{claim.amount_raw}</span>
                        <span className="rounded-full border border-zinc-200 bg-zinc-50 px-2 py-0.5 text-[11px]">
                          {SCOPE_LABEL[claim.amount_scope] ?? claim.amount_scope}
                        </span>
                      </div>
                    )}

                    <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-zinc-100 pt-2.5">
                      <button
                        type="button"
                        onClick={() => {
                          setSelectedClaimId(claim.claim_id);
                          toggleExpand(claim.claim_id);
                        }}
                        className={`inline-flex items-center gap-1.5 rounded-lg border px-3 py-1 text-xs font-medium transition-colors ${
                          isExpanded
                            ? "border-zinc-900 bg-zinc-900 text-white"
                            : "border-blue-200 bg-blue-50/90 text-blue-700 hover:bg-blue-100 hover:border-blue-300"
                        }`}
                      >
                        {isExpanded ? (
                          <ChevronDown className="h-3.5 w-3.5" />
                        ) : (
                          <Eye className="h-3.5 w-3.5" />
                        )}
                        <span>{isExpanded ? "收起 Span 原文" : "查看 Span 原文"}</span>
                      </button>

                      {!publicDemo && (
                        <button
                          type="button"
                          onClick={() =>
                            setExpandedClaimOps((prev) => ({
                              ...prev,
                              [claim.claim_id]: !prev[claim.claim_id],
                            }))
                          }
                          className={`inline-flex items-center gap-1 rounded-lg border px-2.5 py-1 text-xs font-medium transition-colors ${
                            isOpsOpen
                              ? "border-zinc-900 bg-zinc-900 text-white"
                              : "border-zinc-200 bg-white text-zinc-700 hover:bg-zinc-100"
                          }`}
                        >
                          <SlidersHorizontal className="h-3 w-3" />
                          <span>{isOpsOpen ? "收起纠偏" : "纠偏 / 拆分"}</span>
                        </button>
                      )}
                    </div>

                    {isExpanded && (
                      <div className="mt-3">
                        <SpanViewer
                          contentText={claim.content_text}
                          title={claim.doc_title}
                          spanStart={claim.span_start}
                          spanEnd={claim.span_end}
                          highlightActive={isSelected}
                          titleOnly={claim.title_only}
                          isExcerpt={claim.is_excerpt}
                        />
                      </div>
                    )}

                    {!publicDemo && isOpsOpen && (
                      <ClaimHumanEditControls
                        eventId={readModel.event_id}
                        claim={claim}
                        canSplit={claims.length > 1}
                      />
                    )}
                  </article>
                );
              })}
            </div>

            {!showAllClaims && visibleClaims.length > 8 && (
              <div className="pt-1 flex justify-center">
                <button
                  type="button"
                  onClick={() => setShowAllClaims(true)}
                  className="rounded-full border border-zinc-300 bg-white px-4 py-1.5 text-xs font-medium text-zinc-800 hover:bg-zinc-100 transition-colors"
                >
                  展开其余 {visibleClaims.length - 8} 条主张（共 {visibleClaims.length} 条）
                </button>
              </div>
            )}
          </section>
        </div>

        {/* 右栏 */}
        <aside className="lg:col-span-4 space-y-4">
          <EventAiAssistant
            eventId={readModel.event_id}
            hasClaims={claims.length > 0}
            onTraceClaim={handleTraceClaim}
          />

          <section className="rounded-2xl border border-zinc-200/85 bg-white overflow-hidden">
            <button
              type="button"
              onClick={() => setShowMergeReasons((v) => !v)}
              className="flex w-full items-center justify-between px-4 py-3 text-left text-xs font-semibold text-zinc-900 hover:bg-zinc-50"
            >
              <span>AI 事件归并推理依据 ({aiMergeReasons?.length ?? 0})</span>
              <span className="rounded-md border border-blue-200 bg-blue-50 px-2 py-0.5 text-[11px] font-medium text-blue-700">
                {showMergeReasons ? "收起" : "展开查看"}
              </span>
            </button>
            {showMergeReasons && (
              <div className="border-t border-zinc-100 p-3.5 space-y-2.5 text-[11px]">
                {!aiMergeReasons || aiMergeReasons.length === 0 ? (
                  <p className="text-zinc-500">
                    暂无历史 LLM 语义归并裁判记录（当前事件可能由单篇信源直接立档或人工干预）。
                  </p>
                ) : (
                  aiMergeReasons.map((m) => (
                    <div
                      key={m.decision_id}
                      className="rounded-xl border border-zinc-200 bg-[#F9F9F8] p-2.5 space-y-1.5"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-1">
                        <span
                          className={`rounded-full px-2 py-0.5 font-medium ${
                            m.decision === "merge"
                              ? "bg-blue-100 text-blue-800"
                              : "bg-zinc-200 text-zinc-700"
                          }`}
                        >
                          {m.decision === "merge" ? "语义合并" : m.decision} · {m.actor}
                        </span>
                        <span className="text-zinc-500 tabular-nums">
                          置信度{" "}
                          {m.confidence != null
                            ? `${Math.round(m.confidence * 100)}%`
                            : "规则判定"}
                        </span>
                      </div>
                      <p className="text-zinc-700 leading-relaxed">{m.reason}</p>
                      {m.differing_aspects.length > 0 && (
                        <div className="flex flex-wrap gap-1">
                          {m.differing_aspects.map((d) => (
                            <span
                              key={d}
                              className="rounded border border-zinc-200 bg-white px-1.5 py-0.5 text-[10px] text-zinc-600"
                            >
                              {d}
                            </span>
                          ))}
                        </div>
                      )}
                      <div className="flex flex-wrap gap-2 pt-0.5">
                        <button
                          type="button"
                          onClick={() => handleTraceClaim(m.left_claim_id)}
                          className="inline-flex items-center gap-1 rounded-md border border-blue-200 bg-blue-50 px-2 py-0.5 font-medium text-blue-700 hover:bg-blue-100"
                        >
                          <Eye className="h-3 w-3" />
                          左主张
                        </button>
                        <button
                          type="button"
                          onClick={() => handleTraceClaim(m.right_claim_id)}
                          className="inline-flex items-center gap-1 rounded-md border border-blue-200 bg-blue-50 px-2 py-0.5 font-medium text-blue-700 hover:bg-blue-100"
                        >
                          <Eye className="h-3 w-3" />
                          右主张
                        </button>
                      </div>
                    </div>
                  ))
                )}
              </div>
            )}
          </section>
          {readModel.market_window.status === "missing" ? (
            <SourceError
              sourceName="扶摇行情接口 (market_snapshots)"
              detail="当前标的区间行情快照缺失，无法展示涨跌幅窗口。"
            />
          ) : (
            <MarketWindowCard
              thscode={readModel.market_window.thscode}
              entityName={readModel.entity.canonical_name}
              subsector={readModel.entity.subsector}
              status={readModel.market_window.status}
              windowReturnPct={readModel.market_window.window_return_pct}
              bars={readModel.market_window.bars}
            />
          )}

          {/* 多口径金额并列展示（不同口径不相加，§5.7） */}
          {Object.keys(amountGroups).length > 0 && (
            <div className="rounded-lg border border-slate-200 bg-white p-4 space-y-3">
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-1.5 text-sm font-semibold text-slate-900">
                  <Scale className="h-4 w-4 text-slate-600" />
                  <span>金额与口径并列对照</span>
                </div>
                <span className="text-[11px] text-slate-400">不同口径不相加</span>
              </div>
              <div className="space-y-2.5 text-xs">
                {Object.entries(amountGroups).map(([scope, items]) => (
                  <div key={scope} className="rounded border border-slate-200 bg-slate-50 p-2.5 space-y-1.5">
                    <div className="font-semibold text-slate-700">
                      {SCOPE_LABEL[scope] ?? scope} ({items.length})
                    </div>
                    {items.map((it) => (
                      <div key={it.claim_id} className="flex items-center justify-between gap-2 text-slate-700 tabular-nums">
                        <button
                          type="button"
                          onClick={() => handleTraceClaim(it.claim_id)}
                          className="text-blue-700 hover:underline text-left"
                        >
                          [{it.evidence_tier}] {it.amount_raw}
                        </button>
                        <span className="text-slate-500">
                          {it.amount_decimal ? `${Number(it.amount_decimal).toLocaleString("zh-CN")} 元` : "区间/未定"}
                        </span>
                      </div>
                    ))}
                  </div>
                ))}
              </div>
            </div>
          )}

          <div className="rounded-lg border border-slate-200 bg-white p-4 space-y-3">
            <h3 className="text-sm font-semibold text-slate-900">证据来源与等级构成</h3>
            <div className="grid grid-cols-2 gap-2 text-xs">
              {Object.entries(readModel.tier_breakdown).map(([tier, cnt]) => (
                <div
                  key={tier}
                  className="flex items-center justify-between rounded border border-slate-200 bg-slate-50 px-2.5 py-1.5 tabular-nums"
                >
                  <span className="font-medium text-slate-700">{tier}</span>
                  <span className="text-slate-900 font-semibold">{cnt} 条</span>
                </div>
              ))}
            </div>
            <div className="border-t border-slate-100 pt-2.5 space-y-1 text-xs text-slate-600">
              {Object.entries(readModel.source_breakdown).map(([ch, cnt]) => (
                <div key={ch} className="flex justify-between tabular-nums">
                  <span>{ch}</span>
                  <span className="font-medium text-slate-800">{cnt}</span>
                </div>
              ))}
            </div>
          </div>

          {activeMentions.length > 0 && (
            <div className="rounded-lg border border-amber-300 bg-amber-50/70 p-4 space-y-2 text-xs">
              <div className="font-semibold text-amber-900">
                关联简称歧义记录（不默认选择）
              </div>
              <ul className="space-y-1.5">
                {activeMentions.map((m) => (
                  <li key={m.mention_id} className="rounded border border-amber-200 bg-white p-2 space-y-1">
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-semibold text-slate-900">简称：“{m.raw_mention}”</span>
                      <span className="font-mono text-[11px] text-slate-500">{m.status}</span>
                    </div>
                    <div className="text-slate-600">候选：{m.candidate_entity_ids.join(" / ")}</div>
                    <Link
                      href="/audit#disambiguation"
                      className="inline-block text-blue-700 hover:underline font-medium"
                    >
                      前往审计中心消歧确认 →
                    </Link>
                  </li>
                ))}
              </ul>
            </div>
          )}

          {boundaryDocs.length > 0 && (
            <div className="rounded-lg border border-slate-200 bg-white p-4 space-y-2.5">
              <h3 className="text-sm font-semibold text-slate-900">关联边界材料（透明可见）</h3>
              <p className="text-[11px] text-slate-500">
                英文/海外原文标“未处理”（不静默翻译、不参与等级计算）；仅标题文档自动降一档展示。
              </p>
              <ul className="space-y-2 text-xs">
                {boundaryDocs.map((bd) => (
                  <li key={bd.doc_id} className="rounded border border-slate-200 bg-slate-50 p-2.5">
                    <div className="flex flex-wrap items-center gap-1.5 mb-1">
                      {bd.language === "en" && (
                        <span className="rounded border border-slate-300 bg-white px-1.5 py-0.5 text-[11px] font-medium text-slate-700">
                          英文材料 · 未处理（不参与等级计算）
                        </span>
                      )}
                      {bd.title_only && (
                        <span className="rounded border border-amber-300 bg-amber-50 px-1.5 py-0.5 text-[11px] font-medium text-amber-800">
                          仅标题 · 降一档
                        </span>
                      )}
                    </div>
                    <div className="font-medium text-slate-800">{bd.title}</div>
                    <div className="mt-1 text-[11px] text-slate-500">
                      {bd.publisher} · {bd.doc_id}
                    </div>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </aside>
      </div>
    </div>
  );
}
