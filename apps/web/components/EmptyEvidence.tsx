"use client";

import React, { useState } from "react";
import { ChevronDown, ChevronUp, Info } from "lucide-react";

export function EmptyEvidence({
  clueCount,
  clues = [],
}: {
  clueCount: number;
  clues?: Array<{ id: string; title: string; quote: string }>;
}) {
  const [open, setOpen] = useState(false);

  return (
    <div className="rounded-lg border border-dashed border-slate-300 bg-slate-50 p-4 text-sm text-slate-700">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2 font-medium text-slate-800">
          <Info className="h-4 w-4 text-slate-500" />
          <span>暂无有效证据，仅有 {clueCount} 条未经证实线索</span>
        </div>
        {clues.length > 0 && (
          <button
            type="button"
            onClick={() => setOpen((v) => !v)}
            className="inline-flex items-center gap-1 rounded border border-slate-300 bg-white px-2.5 py-1 text-xs text-slate-700 hover:bg-slate-100"
          >
            <span>{open ? "收起传闻线索" : "展开查看传闻线索"}</span>
            {open ? <ChevronUp className="h-3.5 w-3.5" /> : <ChevronDown className="h-3.5 w-3.5" />}
          </button>
        )}
      </div>
      <p className="mt-1 text-xs text-slate-500">
        当前事件尚未出现 E1–E3 有效信源，所有 E4/E5 线索仅作观察提示，不可视作已核实事实。
      </p>

      {open && clues.length > 0 && (
        <ul className="mt-3 space-y-2 border-t border-slate-200 pt-2 text-xs">
          {clues.map((c) => (
            <li key={c.id} className="rounded border border-dashed border-slate-300 bg-white p-2.5">
              <div className="font-medium text-slate-800">{c.title}</div>
              <div className="mt-1 text-slate-600">{c.quote}</div>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
