"use client";

import React from "react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { ArrowRight, GitBranch } from "lucide-react";
import type { EventVersionItem } from "@/lib/queries";
import { EvidenceTierBadge } from "./EvidenceTierBadge";
import { StateBadge } from "./StateBadge";

export function VersionSwitcher({
  versions,
  selectedVersionNo,
  onTraceClaim,
}: {
  versions: EventVersionItem[];
  selectedVersionNo: number;
  onTraceClaim: (claimId: string) => void;
}) {
  const router = useRouter();
  const pathname = usePathname();
  const searchParams = useSearchParams();

  if (!versions || versions.length === 0) {
    return null;
  }

  const active =
    versions.find((v) => v.version_no === selectedVersionNo) ??
    versions[versions.length - 1];

  const handleSelect = (vno: number) => {
    const next = new URLSearchParams(searchParams.toString());
    next.set("v", String(vno));
    router.replace(`${pathname}?${next.toString()}`, { scroll: false });
  };

  const added = active.diff_json?.added ?? [];
  const overturned = active.diff_json?.overturned ?? [];
  const replaced = active.diff_json?.replaced ?? [];

  return (
    <section className="rounded-lg border border-slate-200 bg-white p-4 space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2 text-sm font-semibold text-slate-900">
          <GitBranch className="h-4 w-4 text-slate-600" />
          <span>版本演化与 Diff 对比（共 {versions.length} 个版本）</span>
        </div>

        <div className="flex flex-wrap items-center gap-1.5">
          {versions.map((v) => {
            const isCur = v.version_no === active.version_no;
            return (
              <button
                key={v.version_no}
                type="button"
                onClick={() => handleSelect(v.version_no)}
                className={`rounded border px-2.5 py-1 text-xs font-medium tabular-nums transition-colors ${
                  isCur
                    ? "border-slate-900 bg-slate-900 text-white"
                    : "border-slate-200 bg-slate-50 text-slate-700 hover:bg-slate-100"
                }`}
              >
                v{v.version_no} ({v.state_after})
              </button>
            );
          })}
        </div>
      </div>

      <div className="rounded border border-slate-200 bg-slate-50 p-3 space-y-2.5 text-xs">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-2">
            {active.state_before ? (
              <>
                <span className="rounded border border-slate-300 bg-white px-2 py-0.5 text-slate-600">
                  {active.state_before}
                </span>
                <ArrowRight className="h-3.5 w-3.5 text-slate-400" />
              </>
            ) : null}
            <StateBadge state={active.state_after} />
            <EvidenceTierBadge tier={active.evidence_tier_after} compact />
            {active.day_key && (
              <span className="text-slate-500 tabular-nums">演化日：{active.day_key}</span>
            )}
          </div>

          {active.trigger_claim_id && (
            <button
              type="button"
              onClick={() => onTraceClaim(active.trigger_claim_id!)}
              className="rounded border border-blue-200 bg-white px-2 py-0.5 text-blue-700 hover:bg-blue-50"
            >
              定位触发断言 ({active.trigger_claim_id})
            </button>
          )}
        </div>

        {active.one_liner_before && active.one_liner_before !== active.one_liner_after && (
          <div className="rounded border border-slate-200 bg-white p-2 text-slate-500 line-through">
            变更前：{active.one_liner_before}
          </div>
        )}
        <div className="rounded border border-slate-200 bg-white p-2 text-slate-900 font-medium">
          v{active.version_no} 结论：{active.one_liner_after}
        </div>

        <div className="flex flex-wrap gap-2 pt-0.5">
          {added.length > 0 && (
            <span className="rounded border border-emerald-200 bg-emerald-50 px-2 py-0.5 text-emerald-800">
              新增证据 +{added.length}
            </span>
          )}
          {overturned.length > 0 && (
            <button
              type="button"
              onClick={() => onTraceClaim(overturned[0])}
              className="rounded border border-rose-300 bg-rose-50 px-2 py-0.5 text-rose-800 hover:bg-rose-100"
            >
              推翻旧断言 ({overturned.length} 条 · 点击查看)
            </button>
          )}
          {replaced.length > 0 && (
            <button
              type="button"
              onClick={() => onTraceClaim(replaced[0])}
              className="rounded border border-indigo-300 bg-indigo-50 px-2 py-0.5 text-indigo-800 hover:bg-indigo-100"
            >
              更正替代旧口径 ({replaced.length} 条 · 点击查看)
            </button>
          )}
        </div>
      </div>
    </section>
  );
}
