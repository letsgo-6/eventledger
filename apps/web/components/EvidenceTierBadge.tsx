import React from "react";

export type EvidenceTier = "E1" | "E2" | "E3" | "E4" | "E5";

const TIER_STYLES: Record<EvidenceTier, { cls: string; label: string }> = {
  E1: {
    cls: "bg-emerald-700 text-white border border-emerald-700",
    label: "E1 监管一手",
  },
  E2: {
    cls: "bg-emerald-50/60 text-emerald-800 border border-emerald-300",
    label: "E2 官方确认",
  },
  E3: {
    cls: "bg-sky-50 text-sky-800 border border-sky-200",
    label: "E3 权威媒体",
  },
  E4: {
    cls: "bg-amber-50 text-amber-800 border border-amber-200",
    label: "E4 二手转述",
  },
  E5: {
    cls: "bg-stone-100 text-stone-600 border border-dashed border-stone-300",
    label: "E5 传闻线索",
  },
};

export function EvidenceTierBadge({
  tier,
  compact = false,
}: {
  tier: EvidenceTier;
  compact?: boolean;
}) {
  const cfg = TIER_STYLES[tier];
  return (
    <span
      className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-[11px] font-medium whitespace-nowrap ${cfg.cls}`}
    >
      <span>{compact && tier !== "E5" ? tier : cfg.label}</span>
    </span>
  );
}
