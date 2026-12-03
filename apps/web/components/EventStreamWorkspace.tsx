"use client";

import React, { useMemo, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { ArrowRight, RotateCcw, Search } from "lucide-react";
import type {
  EventListItem,
  HealthSummary,
  WatchlistOption,
} from "@/lib/queries";
import { HealthBar } from "./HealthBar";
import { LiveIntelAnalyzer } from "./LiveIntelAnalyzer";
import { StateBadge, type EventState } from "./StateBadge";
import { EvidenceTierBadge, type EvidenceTier } from "./EvidenceTierBadge";

export interface StreamInitialFilters {
  q?: string;
  thscode?: string;
  state?: string;
  tier?: string;
  only_conflict?: boolean;
  only_multi_version?: boolean;
  sort?: string;
}

const STATE_OPTIONS: { value: EventState | ""; label: string }[] = [
  { value: "", label: "全部状态" },
  { value: "disputed", label: "存在争议" },
  { value: "corrected", label: "已更正" },
  { value: "denied", label: "已否认" },
  { value: "confirmed", label: "已确认" },
  { value: "corroborated", label: "已印证" },
  { value: "pending", label: "待核实" },
];

const TIER_OPTIONS: { value: EvidenceTier | ""; label: string }[] = [
  { value: "", label: "全部证据" },
  { value: "E1", label: "E1 监管一手" },
  { value: "E2", label: "E2 官方确认" },
  { value: "E3", label: "E3 权威媒体" },
  { value: "E4", label: "E4 二手转述" },
  { value: "E5", label: "E5 传闻线索" },
];

const SHANGHAI_FMT = new Intl.DateTimeFormat("zh-CN", {
  timeZone: "Asia/Shanghai",
  month: "2-digit",
  day: "2-digit",
  hour: "2-digit",
  minute: "2-digit",
  hour12: false,
});

function formatCompactTime(v: string | Date | null | undefined): string {
  if (!v) return "未知";
  const d = typeof v === "string" ? new Date(v) : v;
  if (Number.isNaN(d.getTime())) return "未知";
  return SHANGHAI_FMT.format(d);
}

function syncUrlParams(next: {
  q: string;
  thscode: string;
  state: string;
  tier: string;
  onlyConflict: boolean;
  onlyMultiVersion: boolean;
  sort: string;
}) {
  if (typeof window === "undefined") return;
  const params = new URLSearchParams();
  if (next.q.trim()) params.set("q", next.q.trim());
  if (next.thscode) params.set("thscode", next.thscode);
  if (next.state) params.set("state", next.state);
  if (next.tier) params.set("tier", next.tier);
  if (next.onlyConflict) params.set("only_conflict", "true");
  if (next.onlyMultiVersion) params.set("only_multi_version", "true");
  if (next.sort && next.sort !== "last_update") params.set("sort", next.sort);
  const qs = params.toString();
  const basePath = window.location.pathname || "/events";
  window.history.replaceState(null, "", qs ? `${basePath}?${qs}` : basePath);
}

export function EventStreamWorkspace({
  health,
  allEvents,
  watchlist,
  initialFilters,
  showAnalyzer = true,
}: {
  health: HealthSummary;
  allEvents: EventListItem[];
  watchlist: WatchlistOption[];
  initialFilters?: StreamInitialFilters;
  showAnalyzer?: boolean;
}) {
  const router = useRouter();
  const [q, setQ] = useState(initialFilters?.q ?? "");
  const [thscode, setThscode] = useState(initialFilters?.thscode ?? "");
  const [stateFilter, setStateFilter] = useState(initialFilters?.state ?? "");
  const [tierFilter, setTierFilter] = useState(initialFilters?.tier ?? "");
  const [onlyConflict, setOnlyConflict] = useState(
    Boolean(initialFilters?.only_conflict)
  );
  const [onlyMultiVersion, setOnlyMultiVersion] = useState(
    Boolean(initialFilters?.only_multi_version)
  );
  const [sortBy, setSortBy] = useState(initialFilters?.sort ?? "last_update");

  const hasSystemFailure =
    health.failedFetchCount > 0 || health.latestRun?.status === "failed";

  const stats = useMemo(
    () => ({
      total: allEvents.length,
      multiVersion: allEvents.filter((e) => e.current_version_no > 1).length,
      conflictCount: allEvents.filter((e) => e.open_conflict_count > 0).length,
      e1Count: allEvents.filter((e) => e.evidence_tier === "E1").length,
    }),
    [allEvents]
  );

  const filteredEvents = useMemo(() => {
    const kw = q.trim().toLowerCase();
    const list = allEvents.filter((ev) => {
      if (thscode && ev.primary_thscode !== thscode) return false;
      if (stateFilter && ev.state !== stateFilter) return false;
      if (tierFilter && ev.evidence_tier !== tierFilter) return false;
      if (onlyConflict && ev.open_conflict_count <= 0) return false;
      if (onlyMultiVersion && ev.current_version_no <= 1) return false;
      if (kw) {
        const hay = `${ev.title} ${ev.one_liner} ${ev.primary_entity_name} ${ev.primary_thscode}`.toLowerCase();
        if (!hay.includes(kw)) return false;
      }
      return true;
    });

    const sorted = [...list];
    sorted.sort((a, b) => {
      if (sortBy === "event_time") {
        return (
          new Date(b.event_time ?? 0).getTime() -
          new Date(a.event_time ?? 0).getTime()
        );
      }
      if (sortBy === "conflicts" && b.open_conflict_count !== a.open_conflict_count) {
        return b.open_conflict_count - a.open_conflict_count;
      }
      if (sortBy === "version" && b.current_version_no !== a.current_version_no) {
        return b.current_version_no - a.current_version_no;
      }
      return (
        new Date(b.last_update_time ?? 0).getTime() -
        new Date(a.last_update_time ?? 0).getTime()
      );
    });
    return sorted;
  }, [allEvents, q, thscode, stateFilter, tierFilter, onlyConflict, onlyMultiVersion, sortBy]);

  const updateFilterState = (patch: Partial<{
    q: string;
    thscode: string;
    state: string;
    tier: string;
    onlyConflict: boolean;
    onlyMultiVersion: boolean;
    sort: string;
  }>) => {
    const next = {
      q: patch.q ?? q,
      thscode: patch.thscode ?? thscode,
      state: patch.state ?? stateFilter,
      tier: patch.tier ?? tierFilter,
      onlyConflict: patch.onlyConflict ?? onlyConflict,
      onlyMultiVersion: patch.onlyMultiVersion ?? onlyMultiVersion,
      sort: patch.sort ?? sortBy,
    };
    setQ(next.q);
    setThscode(next.thscode);
    setStateFilter(next.state);
    setTierFilter(next.tier);
    setOnlyConflict(next.onlyConflict);
    setOnlyMultiVersion(next.onlyMultiVersion);
    setSortBy(next.sort);
    syncUrlParams(next);
  };

  const resetAll = () => {
    updateFilterState({
      q: "",
      thscode: "",
      state: "",
      tier: "",
      onlyConflict: false,
      onlyMultiVersion: false,
      sort: "last_update",
    });
  };

  const hasActiveFilter = Boolean(
    q.trim() ||
      thscode ||
      stateFilter ||
      tierFilter ||
      onlyConflict ||
      onlyMultiVersion ||
      sortBy !== "last_update"
  );

  return (
    <div className="space-y-4">
      {hasSystemFailure && <HealthBar health={health} />}

      {showAnalyzer && <LiveIntelAnalyzer watchlist={watchlist} />}

      {/* 紧凑统计切面胶囊 */}
      <div className="flex flex-wrap items-center gap-2 text-xs">
        <button
          type="button"
          onClick={resetAll}
          className={`rounded-full border px-3 py-1 font-medium transition-colors ${
            !hasActiveFilter
              ? "border-zinc-900 bg-zinc-900 text-white"
              : "border-zinc-200 bg-white text-zinc-700 hover:bg-zinc-50"
          }`}
        >
          全部档案 ({stats.total})
        </button>

        <button
          type="button"
          onClick={() => updateFilterState({ onlyMultiVersion: !onlyMultiVersion })}
          className={`rounded-full border px-3 py-1 font-medium transition-colors ${
            onlyMultiVersion
              ? "border-blue-300 bg-blue-50 text-blue-700"
              : "border-zinc-200 bg-white text-zinc-700 hover:bg-zinc-50"
          }`}
        >
          多版本演化 ({stats.multiVersion})
        </button>

        <button
          type="button"
          onClick={() => updateFilterState({ onlyConflict: !onlyConflict })}
          className={`rounded-full border px-3 py-1 font-medium transition-colors ${
            onlyConflict
              ? "border-amber-300 bg-amber-50 text-amber-900"
              : "border-zinc-200 bg-white text-zinc-700 hover:bg-zinc-50"
          }`}
        >
          存在冲突 ({stats.conflictCount})
        </button>

        <button
          type="button"
          onClick={() =>
            updateFilterState({ tier: tierFilter === "E1" ? "" : "E1" })
          }
          className={`rounded-full border px-3 py-1 font-medium transition-colors ${
            tierFilter === "E1"
              ? "border-emerald-400 bg-emerald-50 text-emerald-800"
              : "border-zinc-200 bg-white text-zinc-700 hover:bg-zinc-50"
          }`}
        >
          E1 监管一手 ({stats.e1Count})
        </button>
      </div>

      {/* 单行清爽筛选栏 */}
      <section className="rounded-2xl border border-zinc-200/80 bg-[#F9F9F8] p-2.5 flex flex-wrap items-center gap-2">
        <div className="relative flex-1 min-w-[200px]">
          <Search className="pointer-events-none absolute left-3 top-2.5 h-3.5 w-3.5 text-zinc-400" />
          <input
            type="text"
            value={q}
            onChange={(e) => updateFilterState({ q: e.target.value })}
            placeholder="检索公司、代码或事件摘要..."
            className="w-full rounded-xl border border-zinc-200 bg-white pl-8 pr-3 py-1.5 text-xs text-zinc-800 focus:border-blue-500 focus:outline-none"
          />
        </div>

        <select
          value={thscode}
          onChange={(e) => updateFilterState({ thscode: e.target.value })}
          className="rounded-xl border border-zinc-200 bg-white px-2.5 py-1.5 text-xs text-zinc-700 focus:border-blue-500 focus:outline-none"
        >
          <option value="">全部标的 ({watchlist.length})</option>
          {watchlist.map((w) => (
            <option key={w.thscode} value={w.thscode}>
              {w.display_name} ({w.thscode})
            </option>
          ))}
        </select>

        <select
          value={stateFilter}
          onChange={(e) => updateFilterState({ state: e.target.value })}
          className="rounded-xl border border-zinc-200 bg-white px-2.5 py-1.5 text-xs text-zinc-700 focus:border-blue-500 focus:outline-none"
        >
          {STATE_OPTIONS.map((opt) => (
            <option key={opt.value} value={opt.value}>
              {opt.label}
            </option>
          ))}
        </select>

        <select
          value={tierFilter}
          onChange={(e) => updateFilterState({ tier: e.target.value })}
          className="rounded-xl border border-zinc-200 bg-white px-2.5 py-1.5 text-xs text-zinc-700 focus:border-blue-500 focus:outline-none"
        >
          {TIER_OPTIONS.map((opt) => (
            <option key={opt.value} value={opt.value}>
              {opt.label}
            </option>
          ))}
        </select>

        <select
          value={sortBy}
          onChange={(e) => updateFilterState({ sort: e.target.value })}
          className="rounded-xl border border-zinc-200 bg-white px-2.5 py-1.5 text-xs text-zinc-700 focus:border-blue-500 focus:outline-none"
        >
          <option value="last_update">按最近演化</option>
          <option value="event_time">按发生时间</option>
          <option value="conflicts">按开放冲突</option>
          <option value="version">按版本跨度</option>
        </select>

        {hasActiveFilter && (
          <button
            type="button"
            onClick={resetAll}
            className="inline-flex items-center gap-1 rounded-xl border border-zinc-300 bg-white px-2.5 py-1.5 text-xs font-medium text-zinc-700 hover:bg-zinc-100"
          >
            <RotateCcw className="h-3 w-3" />
            <span>重置</span>
          </button>
        )}

        <span className="ml-auto px-1 text-[11px] text-zinc-400 tabular-nums">
          {filteredEvents.length} / {allEvents.length}
        </span>
      </section>

      {/* 精简 3 层事件卡片列表 */}
      {filteredEvents.length === 0 ? (
        <div className="rounded-2xl border border-dashed border-zinc-300 bg-white p-10 text-center text-xs text-zinc-500">
          未命中匹配档案，请调整筛选条件。
        </div>
      ) : (
        <div className="space-y-2.5">
          {filteredEvents.map((ev) => (
            <article
              key={ev.event_id}
              className="rounded-2xl border border-zinc-200/85 bg-white p-4 hover:border-zinc-300 transition-colors"
            >
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div className="space-y-1.5 min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-1.5">
                    <span className="rounded-full bg-zinc-100 px-2.5 py-0.5 text-[11px] font-medium text-zinc-800">
                      {ev.primary_entity_name} ({ev.primary_thscode})
                    </span>
                    <StateBadge state={ev.state} isStale={ev.is_stale} />
                    <EvidenceTierBadge tier={ev.evidence_tier} />
                    {ev.current_version_no > 1 && (
                      <span className="rounded-full border border-zinc-200 bg-zinc-50 px-2 py-0.5 text-[11px] font-medium text-zinc-600 tabular-nums">
                        v{ev.current_version_no} 演化
                      </span>
                    )}
                    {ev.open_conflict_count > 0 && (
                      <span className="rounded-full border border-amber-200 bg-amber-50 px-2 py-0.5 text-[11px] font-medium text-amber-800 tabular-nums">
                        {ev.open_conflict_count} 冲突
                      </span>
                    )}
                  </div>

                  <Link
                    href={`/events/${ev.event_id}`}
                    prefetch
                    onMouseEnter={() => router.prefetch(`/events/${ev.event_id}`)}
                    className="block text-sm font-semibold text-zinc-900 hover:text-blue-600 transition-colors"
                  >
                    {ev.title}
                  </Link>

                  <p className="text-xs leading-relaxed text-zinc-600 line-clamp-2">
                    {ev.one_liner}
                  </p>
                </div>

                <Link
                  href={`/events/${ev.event_id}`}
                  prefetch
                  onMouseEnter={() => router.prefetch(`/events/${ev.event_id}`)}
                  className="inline-flex items-center gap-1.5 rounded-xl border border-blue-200 bg-blue-50/90 px-3 py-1.5 text-xs font-medium text-blue-700 hover:bg-blue-100 hover:border-blue-300 shrink-0 transition-colors"
                >
                  <span>查看时间线</span>
                  <ArrowRight className="h-3.5 w-3.5" />
                </Link>
              </div>

              <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2 border-t border-zinc-100 pt-2 text-[11px] text-zinc-400 tabular-nums">
                <div className="flex flex-wrap items-center gap-3">
                  <span>{ev.claim_count} 条主张</span>
                  <span>{ev.independent_source_count} 独立信源</span>
                  <span>
                    可信度{" "}
                    {ev.credibility === "high"
                      ? "高"
                      : ev.credibility === "medium"
                        ? "中"
                        : "低"}
                  </span>
                </div>
                <div>
                  披露 {formatCompactTime(ev.first_disclose_time)} · 更新{" "}
                  {formatCompactTime(ev.last_update_time)}
                </div>
              </div>
            </article>
          ))}
        </div>
      )}
    </div>
  );
}
