"use client";

import React from "react";

/**
 * 原文 Span 高亮组件：
 * - 按 Unicode 码点 ([...str]) 切片，避免 JS UTF-16 代理对偏移错位；
 * - 严格纯文本渲染，禁止 innerHTML / dangerouslySetInnerHTML，防范 XSS。
 */
export function SpanViewer({
  contentText,
  title,
  spanStart,
  spanEnd,
  highlightActive = true,
  titleOnly = false,
  isExcerpt = false,
}: {
  contentText: string;
  title: string;
  spanStart: number;
  spanEnd: number;
  highlightActive?: boolean;
  titleOnly?: boolean;
  isExcerpt?: boolean;
}) {
  const effectiveText = titleOnly || !contentText.trim() ? title : contentText;
  const codePoints = Array.from(effectiveText);
  const valid =
    spanStart >= 0 &&
    spanEnd > spanStart &&
    spanEnd <= codePoints.length;

  const before = valid ? codePoints.slice(0, spanStart).join("") : effectiveText;
  const marked = valid ? codePoints.slice(spanStart, spanEnd).join("") : "";
  const after = valid ? codePoints.slice(spanEnd).join("") : "";

  return (
    <div className="rounded border border-slate-200 bg-slate-50 p-3 text-xs leading-6 text-slate-700">
      <div className="mb-1.5 flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-500">
        <span>
          {titleOnly ? "仅标题定位（无正文）" : "原文溯源切片"} · Unicode Span [{spanStart}, {spanEnd}]
        </span>
        {isExcerpt && (
          <span className="rounded border border-amber-200 bg-amber-50 px-1.5 py-0.5 text-amber-800">
            原文为公告/资讯节选片段
          </span>
        )}
      </div>

      <p className="whitespace-pre-wrap break-words font-normal text-slate-800">
        <span>{before}</span>
        {valid && (
          <mark
            className={`rounded px-0.5 ${
              highlightActive
                ? "bg-amber-200/90 text-slate-950 ring-1 ring-amber-400"
                : "bg-amber-100 text-slate-900"
            }`}
          >
            {marked}
          </mark>
        )}
        <span>{after}</span>
      </p>
    </div>
  );
}
