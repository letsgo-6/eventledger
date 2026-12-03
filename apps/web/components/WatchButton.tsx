"use client";

import React, { useState } from "react";
import { Bell, BellOff } from "lucide-react";

export function WatchButton({
  targetType,
  targetId,
  initialWatched,
}: {
  targetType: "event" | "entity";
  targetId: string;
  initialWatched: boolean;
}) {
  const [watched, setWatched] = useState(initialWatched);
  const [busy, setBusy] = useState(false);

  const toggle = async () => {
    if (busy) return;
    const next = !watched;
    setWatched(next); // 仅对关注按钮做乐观更新（§7.4）
    setBusy(true);
    try {
      const resp = await fetch("/api/watches", {
        method: next ? "POST" : "DELETE",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ target_type: targetType, target_id: targetId }),
      });
      if (!resp.ok) {
        setWatched(!next);
      }
    } catch {
      setWatched(!next);
    } finally {
      setBusy(false);
    }
  };

  return (
    <button
      type="button"
      onClick={toggle}
      disabled={busy}
      className={`inline-flex items-center gap-1.5 rounded border px-3 py-1.5 text-xs font-medium transition-colors ${
        watched
          ? "border-slate-900 bg-slate-900 text-white hover:bg-slate-800"
          : "border-slate-300 bg-white text-slate-700 hover:bg-slate-50"
      }`}
    >
      {watched ? <Bell className="h-3.5 w-3.5" /> : <BellOff className="h-3.5 w-3.5" />}
      <span>{watched ? "已关注事件变更" : "关注事件变更"}</span>
    </button>
  );
}
