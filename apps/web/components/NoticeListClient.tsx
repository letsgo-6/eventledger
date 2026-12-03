"use client";

import React, { useMemo, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { ArrowRight, CheckCheck, Layers } from "lucide-react";
import type { NoticeItem } from "@/lib/queries";

const CHANGE_BADGE: Record<NoticeItem["change_type"], { label: string; cls: string }> = {
  denied: { label: "官方否认/澄清", cls: "border-rose-300 bg-rose-50 text-rose-800" },
  corrected: { label: "披露更正", cls: "border-indigo-300 bg-indigo-50 text-indigo-800" },
  new_conflict: { label: "新增冲突", cls: "border-amber-400 bg-amber-50 text-amber-900" },
  state_flip: { label: "状态翻转", cls: "border-blue-300 bg-blue-50 text-blue-800" },
  new_e1: { label: "新增 E1 披露", cls: "border-emerald-300 bg-emerald-50 text-emerald-800" },
  stale: { label: "事件已过期", cls: "border-slate-300 bg-slate-100 text-slate-700" },
};

const WEBHOOK_ENABLED = process.env.NEXT_PUBLIC_ENABLE_WEBHOOK_NOTIFY === "true";

export function NoticeListClient({
  initialNotices,
  initialUnreadCount,
  publicDemo,
}: {
  initialNotices: NoticeItem[];
  initialUnreadCount: number;
  publicDemo: boolean;
}) {
  const router = useRouter();
  const [notices, setNotices] = useState(initialNotices);
  const [unreadCount, setUnreadCount] = useState(initialUnreadCount);
  const [onlyUnread, setOnlyUnread] = useState(false);
  const [typeFilter, setTypeFilter] = useState<string>("all");
  const [groupByEvent, setGroupByEvent] = useState(false);

  const markRead = async (noticeId: number) => {
    setNotices((prev) =>
      prev.map((n) => (n.notice_id === noticeId ? { ...n, is_read: true } : n))
    );
    setUnreadCount((c) => Math.max(0, c - 1));
    await fetch(`/api/notices/${noticeId}/read`, { method: "POST" });
  };

  const markAllRead = async () => {
    setNotices((prev) => prev.map((n) => ({ ...n, is_read: true })));
    setUnreadCount(0);
    await fetch(`/api/notices/read-all`, { method: "POST" });
  };

  const shown = useMemo(() => {
    return notices.filter((n) => {
      if (onlyUnread && n.is_read) return false;
      if (typeFilter !== "all" && n.change_type !== typeFilter) return false;
      return true;
    });
  }, [notices, onlyUnread, typeFilter]);

  const grouped = useMemo(() => {
    const map = new Map<string, { event_id: string; title: string; items: NoticeItem[] }>();
    for (const n of shown) {
      const entry = map.get(n.event_id) || {
        event_id: n.event_id,
        title: n.event_title,
        items: [],
      };
      entry.items.push(n);
      map.set(n.event_id, entry);
    }
    return Array.from(map.values());
  }, [shown]);

  const renderNoticeCard = (n: NoticeItem) => {
    const badge = CHANGE_BADGE[n.change_type] ?? CHANGE_BADGE.state_flip;
    return (
      <div
        key={n.notice_id}
        className={`rounded-2xl border p-4 space-y-2.5 transition-colors ${
          n.is_read
            ? "border-zinc-200/85 bg-white"
            : "border-blue-300 bg-white ring-1 ring-blue-500/15"
        }`}
      >
        <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
          <div className="flex flex-wrap items-center gap-2">
            {!n.is_read && (
              <span className="inline-block h-2 w-2 rounded-full bg-blue-600" aria-label="未读" />
            )}
            <span className={`rounded-full border px-2.5 py-0.5 text-[11px] font-medium ${badge.cls}`}>
              {badge.label}
            </span>
            <span className="text-zinc-600 tabular-nums">
              {n.entity_name} ({n.thscode}) · v{n.version_no}
            </span>
            {n.trigger_count > 1 && (
              <span className="inline-flex items-center gap-1 rounded-full border border-zinc-200 bg-zinc-50 px-2 py-0.5 text-[11px] text-zinc-600 tabular-nums">
                <Layers className="h-3 w-3" />
                <span>合并 {n.trigger_count} 次</span>
              </span>
            )}
          </div>

          <div className="flex items-center gap-2.5 tabular-nums text-[11px] text-zinc-400">
            <span>
              {new Date(n.created_at).toLocaleString("zh-CN", { timeZone: "Asia/Shanghai" })}
            </span>
            {!publicDemo && !n.is_read && (
              <button
                type="button"
                onClick={() => markRead(n.notice_id)}
                className="inline-flex items-center gap-1 rounded-lg border border-zinc-300 bg-white px-2.5 py-1 text-zinc-800 font-medium hover:bg-zinc-100 transition-colors"
              >
                <CheckCheck className="h-3 w-3" />
                <span>标为已读</span>
              </button>
            )}
          </div>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="text-sm font-semibold text-zinc-900">{n.event_title}</div>
          <Link
            href={`/events/${encodeURIComponent(n.event_id)}?v=${n.version_no}`}
            prefetch
            onMouseEnter={() =>
              router.prefetch(`/events/${encodeURIComponent(n.event_id)}?v=${n.version_no}`)
            }
            className="inline-flex items-center gap-1 rounded-lg border border-blue-200 bg-blue-50 px-2.5 py-1 text-xs font-medium text-blue-700 hover:bg-blue-100 shrink-0 transition-colors"
          >
            <span>查看 v{n.version_no}</span>
            <ArrowRight className="h-3.5 w-3.5" />
          </Link>
        </div>

        <div className="grid gap-2 md:grid-cols-2 text-xs">
          <div className="rounded-xl border border-zinc-200/80 bg-[#F9F9F8] px-3 py-2 text-zinc-500">
            <span className="text-[10px] text-zinc-400 mr-1.5">变更前</span>
            <span>{n.summary_before || "初始线索观察"}</span>
          </div>
          <div className="rounded-xl border border-zinc-200 bg-[#F9F9F8] px-3 py-2 text-zinc-800 font-medium">
            <span className="text-[10px] text-blue-700 mr-1.5">最新</span>
            <span>{n.summary_after}</span>
          </div>
        </div>
      </div>
    );
  };

  return (
    <div className="space-y-4">
      <div className="rounded-2xl border border-zinc-200/85 bg-[#F9F9F8] px-4 py-3 text-xs space-y-2.5">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-3">
            <span className="font-semibold text-zinc-900">
              未读异动：<span className="tabular-nums text-blue-700">{unreadCount}</span> 条
            </span>
          </div>

          <div className="flex flex-wrap items-center gap-3">
            <label className="inline-flex items-center gap-1.5 cursor-pointer text-zinc-700">
              <input
                type="checkbox"
                checked={onlyUnread}
                onChange={(e) => setOnlyUnread(e.target.checked)}
                className="rounded border-zinc-300"
              />
              <span>仅看未读</span>
            </label>
            <label className="inline-flex items-center gap-1.5 cursor-pointer text-zinc-700">
              <input
                type="checkbox"
                checked={groupByEvent}
                onChange={(e) => setGroupByEvent(e.target.checked)}
                className="rounded border-zinc-300"
              />
              <span>按事件分组</span>
            </label>
            {!publicDemo && unreadCount > 0 && (
              <button
                type="button"
                onClick={markAllRead}
                className="inline-flex items-center gap-1 rounded-lg border border-zinc-300 bg-white px-2.5 py-1 font-medium text-zinc-800 hover:bg-zinc-100"
              >
                <CheckCheck className="h-3.5 w-3.5" />
                <span>全部已读</span>
              </button>
            )}
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-1.5 border-t border-zinc-200/70 pt-2.5">
          <button
            type="button"
            onClick={() => setTypeFilter("all")}
            className={`rounded-full border px-2.5 py-0.5 font-medium ${
              typeFilter === "all"
                ? "border-zinc-900 bg-zinc-900 text-white"
                : "border-zinc-200 bg-white text-zinc-700 hover:bg-zinc-100"
            }`}
          >
            全部 ({notices.length})
          </button>
          {(Object.keys(CHANGE_BADGE) as Array<NoticeItem["change_type"]>).map((ct) => (
            <button
              key={ct}
              type="button"
              onClick={() => setTypeFilter(ct)}
              className={`rounded-full border px-2.5 py-0.5 font-medium ${
                typeFilter === ct
                  ? "border-zinc-900 bg-zinc-900 text-white"
                  : "border-zinc-200 bg-white text-zinc-700 hover:bg-zinc-100"
              }`}
            >
              {CHANGE_BADGE[ct].label}
            </button>
          ))}
        </div>

        {WEBHOOK_ENABLED && (
          <div className="rounded border border-slate-200 bg-slate-50 px-3 py-2 text-[11px] text-slate-600">
            Webhook 推送通道已开启（仅在 NEXT_PUBLIC_ENABLE_WEBHOOK_NOTIFY=true 时激活）。
          </div>
        )}
      </div>

      {shown.length === 0 ? (
        <div className="rounded-lg border border-dashed border-slate-300 bg-white p-10 text-center text-sm text-slate-500">
          当前筛选下暂无通知记录。
        </div>
      ) : groupByEvent ? (
        <div className="space-y-4">
          {grouped.map((g) => (
            <div key={g.event_id} className="rounded-lg border border-slate-200 bg-slate-50/70 p-4 space-y-3">
              <div className="flex items-center justify-between gap-2">
                <div className="text-sm font-semibold text-slate-900">{g.title}</div>
                <span className="text-xs text-slate-500 tabular-nums">{g.items.length} 条变更</span>
              </div>
              <div className="space-y-2.5">{g.items.map(renderNoticeCard)}</div>
            </div>
          ))}
        </div>
      ) : (
        <div className="space-y-3">{shown.map(renderNoticeCard)}</div>
      )}
    </div>
  );
}
