import React from "react";
import Link from "next/link";
import { ArrowRight, Database } from "lucide-react";
import { getHealthSummary, listCuratedEvents, listWatchlist } from "@/lib/queries";
import { ARCHIVE_STATS, CURATED_EVENT_IDS, IS_SYNTHETIC_DEMO } from "@/lib/curated";
import {
  EventStreamWorkspace,
  type StreamInitialFilters,
} from "@/components/EventStreamWorkspace";
import { ImportEventTriggerButton } from "@/components/ImportEventModal";
import { isPublicDemo } from "@/lib/publicDemo";

export const dynamic = "force-dynamic";

function firstStr(val: string | string[] | undefined): string {
  if (Array.isArray(val)) return val[0] ?? "";
  return val ?? "";
}

export default async function EventsArchivePage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const sp = await searchParams;
  const initialFilters: StreamInitialFilters = {
    q: firstStr(sp.q),
    thscode: firstStr(sp.thscode),
    state: firstStr(sp.state),
    tier: firstStr(sp.tier),
    only_conflict: firstStr(sp.only_conflict) === "true",
    only_multi_version: firstStr(sp.only_multi_version) === "true",
    sort: firstStr(sp.sort) || "last_update",
  };

  const [health, curatedEvents, watchlist] = await Promise.all([
    getHealthSummary(),
    listCuratedEvents(),
    listWatchlist(),
  ]);

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold text-zinc-900 tracking-tight">
            核心事件档案库（精选 {CURATED_EVENT_IDS.length} 典型事件）
          </h1>
          <p className="mt-1 flex flex-wrap items-center gap-1.5 text-xs text-zinc-500">
            <Database className="h-3.5 w-3.5 text-zinc-400" />
            {IS_SYNTHETIC_DEMO ? (
              <span>原创虚构样本 · 可查看版本演化、证据原文和模拟行情</span>
            ) : (
              <span>
                完整覆盖多版本演化、争议冲突与 E1–E5 层级 · 全量 {ARCHIVE_STATS.rawDocs} 文档 /{" "}
                {ARCHIVE_STATS.events} 事件已归档至{" "}
                <code className="rounded bg-zinc-100 px-1 py-0.5 text-zinc-700">data/benchmark_archive/</code>
              </span>
            )}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {!isPublicDemo() && <ImportEventTriggerButton watchlist={watchlist} />}
          <Link
            href="/"
            className="inline-flex items-center gap-1.5 rounded-xl border border-zinc-200 bg-white px-3.5 py-2 text-xs font-medium text-zinc-800 hover:bg-zinc-50 hover:border-zinc-300 transition-colors"
          >
            <span>在 Agent 工作台研判</span>
            <ArrowRight className="h-3.5 w-3.5" />
          </Link>
        </div>
      </div>

      <EventStreamWorkspace
        health={health}
        allEvents={curatedEvents}
        watchlist={watchlist}
        initialFilters={initialFilters}
        showAnalyzer={false}
      />
    </div>
  );
}
