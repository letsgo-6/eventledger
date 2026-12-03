"use client";

import React from "react";
import { AlertOctagon, RefreshCw } from "lucide-react";

export function SourceError({
  sourceName,
  detail,
  onRetry,
}: {
  sourceName: string;
  detail?: string;
  onRetry?: () => void;
}) {
  return (
    <div className="rounded-lg border border-rose-300 bg-rose-50 p-4 text-sm text-rose-900">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2 font-semibold">
          <AlertOctagon className="h-4 w-4 text-rose-600 shrink-0" />
          <span>数据未获取：{sourceName}</span>
        </div>
        {onRetry ? (
          <button
            type="button"
            onClick={onRetry}
            className="inline-flex items-center gap-1 rounded border border-rose-300 bg-white px-2.5 py-1 text-xs font-medium text-rose-800 hover:bg-rose-100"
          >
            <RefreshCw className="h-3.5 w-3.5" />
            <span>重试采集</span>
          </button>
        ) : (
          <span className="inline-flex items-center gap-1 rounded border border-rose-200 bg-white px-2 py-0.5 text-xs text-rose-700">
            <RefreshCw className="h-3 w-3" />
            <span>可触发重试</span>
          </span>
        )}
      </div>
      <p className="mt-1 text-xs text-rose-800">
        {detail || "上游接口超时或返回异常，系统已拒绝生成正常结论，禁止将采集失败伪装为“暂无异常”。"}
      </p>
    </div>
  );
}
