"use client";

import React from "react";
import { AlertTriangle, CheckCircle2 } from "lucide-react";
import type { ClaimDetail, ConflictItem } from "@/lib/queries";
import { EvidenceTierBadge } from "./EvidenceTierBadge";

export function ConflictCard({
  conflicts,
  claimsMap,
  onTraceClaim,
}: {
  conflicts: ConflictItem[];
  claimsMap: Record<string, ClaimDetail>;
  onTraceClaim: (claimId: string) => void;
}) {
  if (!conflicts || conflicts.length === 0) {
    return null;
  }

  return (
    <section className="rounded-lg border border-amber-300 bg-white p-4 space-y-3">
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-2 text-sm font-semibold text-slate-900">
          <AlertTriangle className="h-4 w-4 text-amber-600" />
          <span>证据冲突对照 ({conflicts.length})</span>
        </div>
      </div>

      <div className="space-y-3">
        {conflicts.map((cnf) => {
          const left = claimsMap[cnf.left_claim_id];
          const right = claimsMap[cnf.right_claim_id];
          const isOpen = cnf.status === "open";

          return (
            <div
              key={cnf.conflict_id}
              className={`rounded-lg border p-3 text-xs space-y-2.5 ${
                isOpen ? "border-amber-300 bg-amber-50/40" : "border-slate-200 bg-slate-50"
              }`}
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <span
                    className={`inline-flex items-center gap-1 rounded border px-2 py-0.5 font-medium ${
                      isOpen
                        ? "border-amber-400 bg-amber-50 text-amber-900"
                        : "border-emerald-300 bg-emerald-50 text-emerald-800"
                    }`}
                  >
                    {isOpen ? (
                      <AlertTriangle className="h-3 w-3" />
                    ) : (
                      <CheckCircle2 className="h-3 w-3" />
                    )}
                    <span>
                      {isOpen
                        ? cnf.needs_review
                          ? "未解决冲突 · 待复核"
                          : "未解决冲突 (open)"
                        : "已裁决冲突 (resolved)"}
                    </span>
                  </span>
                  <span className="rounded border border-slate-200 bg-white px-2 py-0.5 text-slate-600">
                    冲突属性：{cnf.attribute}
                  </span>
                </div>
                <span className="font-mono text-[11px] text-slate-400">{cnf.conflict_id}</span>
              </div>

              <div className="grid gap-2.5 md:grid-cols-2">
                {[
                  { label: "左侧断言", claim: left, cid: cnf.left_claim_id },
                  { label: "右侧断言", claim: right, cid: cnf.right_claim_id },
                ].map((side) => {
                  const isAdopted = cnf.adopted_claim_id === side.cid;
                  return (
                    <div
                      key={side.cid}
                      className={`rounded border p-2.5 bg-white space-y-1.5 ${
                        isAdopted ? "border-emerald-500 ring-1 ring-emerald-500/20" : "border-slate-200"
                      }`}
                    >
                      <div className="flex items-center justify-between gap-1">
                        <div className="flex items-center gap-1.5">
                          {side.claim && <EvidenceTierBadge tier={side.claim.evidence_tier} compact />}
                          <span className="font-medium text-slate-700">{side.label}</span>
                        </div>
                        {isAdopted && (
                          <span className="rounded bg-emerald-700 px-1.5 py-0.5 text-[10px] font-medium text-white">
                            已采信
                          </span>
                        )}
                      </div>
                      <p className="text-slate-800 leading-5">
                        {side.claim ? `“${side.claim.quote}”` : side.cid}
                      </p>
                      <button
                        type="button"
                        onClick={() => onTraceClaim(side.cid)}
                        className="text-[11px] text-blue-700 hover:underline"
                      >
                        在时间线中定位
                      </button>
                    </div>
                  );
                })}
              </div>

              {cnf.resolution_reason && (
                <div className="text-slate-700 bg-white rounded border border-slate-200 px-2.5 py-1.5">
                  <span className="font-medium">裁决/复核说明：</span>
                  {cnf.resolution_reason}
                </div>
              )}
            </div>
          );
        })}
      </div>
    </section>
  );
}
