"use client";

import React from "react";
import { useRouter, useSearchParams } from "next/navigation";
import type { WatchlistOption } from "@/lib/queries";

export function EventStreamFilters({ watchlist }: { watchlist: WatchlistOption[] }) {
  const router = useRouter();
  const searchParams = useSearchParams();

  const updateParam = (key: string, val: string | null) => {
    const next = new URLSearchParams(searchParams.toString());
    if (!val) {
      next.delete(key);
    } else {
      next.set(key, val);
    }
    const qs = next.toString();
    router.push(qs ? `/?${qs}` : "/");
  };

  const ticker = searchParams.get("ticker") || "";
  const state = searchParams.get("state") || "";
  const tier = searchParams.get("tier") || "";
  const sort = searchParams.get("sort") || "updated";
  const onlyConflicts = searchParams.get("onlyConflicts") === "1";
  const onlyE12 = searchParams.get("onlyE12") === "1";
  const onlyMultiVer = searchParams.get("onlyMultiVer") === "1";

  return (
    <div className="rounded-lg border border-slate-200 bg-white p-3.5 space-y-3">
      <div className="flex flex-wrap items-center gap-2.5 text-xs">
        <select
          aria-label="筛选标的"
          value={ticker}
          onChange={(e) => updateParam("ticker", e.target.value || null)}
          className="rounded border border-slate-300 bg-white px-2.5 py-1.5 text-slate-800"
        >
          <option value="">全部标的 (20)</option>
          {watchlist.map((w) => (
            <option key={w.thscode} value={w.thscode}>
              {w.display_name} ({w.thscode})
            </option>
          ))}
        </select>

        <select
          aria-label="筛选事件状态"
          value={state}
          onChange={(e) => updateParam("state", e.target.value || null)}
          className="rounded border border-slate-300 bg-white px-2.5 py-1.5 text-slate-800"
        >
          <option value="">全部状态</option>
          <option value="denied">已否认 (denied)</option>
          <option value="corrected">已更正 (corrected)</option>
          <option value="disputed">存在争议 (disputed)</option>
          <option value="confirmed">已确认 (confirmed)</option>
          <option value="corroborated">已印证 (corroborated)</option>
          <option value="pending">待核实 (pending)</option>
        </select>

        <select
          aria-label="筛选证据等级"
          value={tier}
          onChange={(e) => updateParam("tier", e.target.value || null)}
          className="rounded border border-slate-300 bg-white px-2.5 py-1.5 text-slate-800"
        >
          <option value="">全部等级 (E1–E5)</option>
          <option value="E1">E1 监管一手量化</option>
          <option value="E2">E2 官方口径确认</option>
          <option value="E3">E3 权威具名转述</option>
          <option value="E4">E4 二手转述</option>
          <option value="E5">E5 未经证实线索</option>
        </select>

        <select
          aria-label="排序方式"
          value={sort}
          onChange={(e) => updateParam("sort", e.target.value === "updated" ? null : e.target.value)}
          className="rounded border border-slate-300 bg-white px-2.5 py-1.5 text-slate-800"
        >
          <option value="updated">排序：按最近变更（默认）</option>
          <option value="disclosed">排序：按首次披露时间</option>
        </select>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
        <div className="flex flex-wrap items-center gap-3">
          <label className="inline-flex items-center gap-1.5 cursor-pointer text-slate-700">
            <input
              type="checkbox"
              checked={onlyMultiVer}
              onChange={(e) => updateParam("onlyMultiVer", e.target.checked ? "1" : null)}
              className="rounded border-slate-300"
            />
            <span>仅看多版本演化 (v2+)</span>
          </label>

          <label className="inline-flex items-center gap-1.5 cursor-pointer text-slate-700">
            <input
              type="checkbox"
              checked={onlyConflicts}
              onChange={(e) => updateParam("onlyConflicts", e.target.checked ? "1" : null)}
              className="rounded border-slate-300"
            />
            <span>仅看存在开放冲突</span>
          </label>

          <label className="inline-flex items-center gap-1.5 cursor-pointer text-slate-700">
            <input
              type="checkbox"
              checked={onlyE12}
              onChange={(e) => updateParam("onlyE12", e.target.checked ? "1" : null)}
              className="rounded border-slate-300"
            />
            <span>仅看 E1 / E2 一手披露</span>
          </label>
        </div>

        {(ticker || state || tier || onlyConflicts || onlyE12 || onlyMultiVer || sort !== "updated") && (
          <button
            type="button"
            onClick={() => router.push("/")}
            className="text-slate-500 hover:text-slate-900 underline"
          >
            重置筛选
          </button>
        )}
      </div>
    </div>
  );
}
