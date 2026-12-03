import React from "react";
import { ArrowDownRight, ArrowUpRight, Minus } from "lucide-react";

interface MarketBar {
  trade_date: string;
  close_price: number | null;
  volume: number | null;
}

export function MarketWindowCard({
  thscode,
  entityName,
  subsector,
  status,
  windowReturnPct,
  bars,
}: {
  thscode: string | null;
  entityName: string | null;
  subsector: string | null;
  status: string;
  windowReturnPct: number | null;
  bars: MarketBar[];
}) {
  const validPrices = bars
    .map((b) => b.close_price)
    .filter((p): p is number => typeof p === "number" && !Number.isNaN(p));

  let polylinePoints = "";
  if (validPrices.length >= 2) {
    const minP = Math.min(...validPrices);
    const maxP = Math.max(...validPrices);
    const span = maxP - minP || 1;
    const width = 280;
    const height = 72;
    polylinePoints = validPrices
      .map((price, idx) => {
        const x = (idx / (validPrices.length - 1)) * width;
        const y = height - ((price - minP) / span) * (height - 12) - 6;
        return `${x.toFixed(1)},${y.toFixed(1)}`;
      })
      .join(" ");
  }

  const ret = windowReturnPct;
  const latestBar = bars.length > 0 ? bars[bars.length - 1] : null;

  return (
    <div className="rounded-lg border border-slate-200 bg-white p-4">
      <div className="flex items-start justify-between gap-2">
        <div>
          <div className="text-xs text-slate-500">关联标的 · {subsector || "AI 算力链"}</div>
          <div className="mt-0.5 text-base font-semibold text-slate-900">
            {entityName || "未识别标的"}{" "}
            {thscode && <span className="text-xs font-normal text-slate-500 tabular-nums">{thscode}</span>}
          </div>
        </div>
        <span className="rounded border border-slate-200 bg-slate-50 px-1.5 py-0.5 text-[11px] text-slate-600">
          {thscode?.startsWith("DEMO") ? "虚构行情快照" : "扶摇历史快照"}
        </span>
      </div>

      {status === "ok" && validPrices.length >= 2 ? (
        <div className="mt-3">
          <div className="flex items-baseline justify-between text-xs mb-2">
            <span className="text-slate-500">事件窗口区间涨跌幅（前复权）</span>
            <span className="inline-flex items-center gap-1 font-semibold tabular-nums text-slate-900">
              {ret !== null && ret > 0 ? (
                <ArrowUpRight className="h-3.5 w-3.5 text-slate-800" />
              ) : ret !== null && ret < 0 ? (
                <ArrowDownRight className="h-3.5 w-3.5 text-slate-800" />
              ) : (
                <Minus className="h-3.5 w-3.5 text-slate-500" />
              )}
              <span>{ret !== null ? `${ret > 0 ? "+" : ""}${ret.toFixed(2)}%` : "—"}</span>
            </span>
          </div>

          <div className="rounded border border-slate-100 bg-slate-50 p-2">
            <svg viewBox="0 0 280 72" className="w-full h-16 overflow-visible" aria-label="历史日线收盘价走势">
              <polyline
                fill="none"
                stroke="#0f172a"
                strokeWidth="1.75"
                points={polylinePoints}
              />
            </svg>
            <div className="mt-1 flex justify-between text-[11px] text-slate-500 tabular-nums">
              <span>{bars[0]?.trade_date}</span>
              <span>
                最新收盘：{latestBar?.close_price !== null && latestBar?.close_price !== undefined ? `${latestBar.close_price.toFixed(2)} 元` : "—"}（{latestBar?.trade_date}）
              </span>
            </div>
          </div>
        </div>
      ) : (
        <div className="mt-3 rounded border border-dashed border-slate-200 bg-slate-50 p-3 text-xs text-slate-600">
          {status === "missing" ? "数据未获取：扶摇历史行情暂缺" : "暂无可用区间行情数据"}
        </div>
      )}

      <p className="mt-2.5 text-[11px] text-slate-400">
        口径说明：前复权日线收盘价，仅展示历史区间表现，不代表未来走势，不构成投资建议。
      </p>
    </div>
  );
}
