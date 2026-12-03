import React from "react";
import Link from "next/link";
import { EmptyEvidence } from "@/components/EmptyEvidence";
import { EvidenceTierBadge } from "@/components/EvidenceTierBadge";
import { HumanEditMarker } from "@/components/HumanEditMarker";
import { SourceError } from "@/components/SourceError";
import { SpanViewer } from "@/components/SpanViewer";
import { StateBadge } from "@/components/StateBadge";
import { TimeQuad } from "@/components/TimeQuad";

export default function DevStatesPage() {
  const sampleText =
    "至今未发生任何算力设备及相关商品被海关扣留、滞留等无法通关的情形。截至本公告披露日，公司在手算力长期3-5年订单规模约150.82亿元。";

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold text-slate-900">状态陈列室 (/dev/states)</h1>
        <p className="mt-1 text-sm text-slate-600">
          用于 QA 与演示现场展示全部关键边界态、降级态与证据编码，确保 0 静默降级。
        </p>
      </div>

      <div className="grid gap-4 md:grid-cols-2">
        {/* 1. 加载骨架 */}
        <section className="rounded-lg border border-slate-200 bg-white p-4 space-y-3">
          <h2 className="text-sm font-semibold text-slate-900">1. 加载骨架 (Skeleton)</h2>
          <div className="animate-pulse space-y-2">
            <div className="h-4 w-1/3 rounded bg-slate-200" />
            <div className="h-5 w-3/4 rounded bg-slate-200" />
            <div className="h-14 w-full rounded bg-slate-100" />
          </div>
        </section>

        {/* 2. 空事件流 */}
        <section className="rounded-lg border border-slate-200 bg-white p-4 space-y-3">
          <h2 className="text-sm font-semibold text-slate-900">2. 空事件流</h2>
          <div className="rounded border border-dashed border-slate-300 bg-slate-50 p-6 text-center text-xs text-slate-600">
            当前筛选条件下暂无归并事件（非数据源故障；如需同步请点击触发 sync）。
          </div>
        </section>

        {/* 3. 无有效证据（仅有线索） */}
        <section className="rounded-lg border border-slate-200 bg-white p-4 space-y-3">
          <h2 className="text-sm font-semibold text-slate-900">3. 无有效证据（仅有 E5 线索）</h2>
          <EmptyEvidence
            clueCount={2}
            clues={[
              {
                id: "demo_clue_1",
                title: "网传某算力硬件供应商设备通关受阻",
                quote: "社交媒体流传未经证实小作文，提及算力卡交付受阻。",
              },
            ]}
          />
        </section>

        {/* 4. 接口失败 */}
        <section className="rounded-lg border border-slate-200 bg-white p-4 space-y-3">
          <h2 className="text-sm font-semibold text-slate-900">4. 接口失败（明确接口名，不伪装成空）</h2>
          <SourceError
            sourceName="iFinD MCP (hexin-ifind-ds-mcp)"
            detail="错误码 SOURCE_TIMEOUT：上游连接 30s 超时，已阻断空白结果覆盖现有档案。"
          />
        </section>

        {/* 5. AI 降级 */}
        <section className="rounded-lg border border-slate-200 bg-white p-4 space-y-3">
          <h2 className="text-sm font-semibold text-slate-900">5. AI 降级（规则结果横幅）</h2>
          <div className="rounded border border-amber-300 bg-amber-50 p-3 text-xs text-amber-900">
            <div className="font-semibold">AI 判定不可用，当前为规则结果</div>
            <div className="mt-1">降级原因：LLM_TIMEOUT（已自动回退规则抽取并标注 degraded=true）</div>
          </div>
        </section>

        {/* 6. 部分抽取失败 */}
        <section className="rounded-lg border border-slate-200 bg-white p-4 space-y-3">
          <h2 className="text-sm font-semibold text-slate-900">6. 部分抽取失败（单卡标记）</h2>
          <div className="rounded border border-amber-200 bg-white p-3 text-xs space-y-1.5">
            <div className="flex items-center justify-between">
              <span className="font-medium text-slate-800">某长公告文本片段</span>
              <span className="rounded border border-rose-200 bg-rose-50 px-1.5 py-0.5 text-rose-700">
                抽取失败 · SPAN_INVALID
              </span>
            </div>
            <p className="text-slate-600">模型引文未命中原文 Unicode 切片，已丢弃断言并保留原文为背景材料。</p>
          </div>
        </section>

        {/* 7. 未解决冲突 & 状态双徽章 */}
        <section className="rounded-lg border border-slate-200 bg-white p-4 space-y-3">
          <h2 className="text-sm font-semibold text-slate-900">7. 未解决冲突 &amp; Stale 双徽章</h2>
          <div className="space-y-2">
            <StateBadge state="disputed" isStale />
            <div className="grid grid-cols-2 gap-2 text-xs">
              <div className="rounded border border-slate-200 bg-slate-50 p-2">
                <EvidenceTierBadge tier="E2" compact /> 框架协议 100 亿（框架口径）
              </div>
              <div className="rounded border border-slate-200 bg-slate-50 p-2">
                <EvidenceTierBadge tier="E1" compact /> 实际到账 1 亿（新增口径）
              </div>
            </div>
          </div>
        </section>

        {/* 8. 仅标题 & 9. 英文未处理 & 模糊时间 */}
        <section className="rounded-lg border border-slate-200 bg-white p-4 space-y-3">
          <h2 className="text-sm font-semibold text-slate-900">8/9. 仅标题降档 &amp; 英文未处理 &amp; 模糊时间</h2>
          <div className="flex flex-wrap gap-2 text-xs">
            <EvidenceTierBadge tier="E3" />
            <span className="rounded border border-amber-300 bg-amber-50 px-2 py-0.5 text-amber-800">
              仅标题（无正文已降档）
            </span>
            <span className="rounded border border-slate-300 bg-slate-100 px-2 py-0.5 text-slate-700">
              英文材料 · 未处理 (NVDA Form 10-Q)
            </span>
          </div>
          <TimeQuad
            compact
            eventTime="2026-08-09T00:00:00Z"
            discloseTime="2026-08-12T00:00:00Z"
            fetchTime="2026-12-02T14:25:48Z"
            updateTime="2026-12-02T14:25:48Z"
            isInferredTime
          />
        </section>

        {/* 10. 人工修正后 & 原文 Span 高亮 */}
        <section className="rounded-lg border border-slate-200 bg-white p-4 space-y-3 md:col-span-2">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-semibold text-slate-900">10. 人工修正标记 &amp; 原文 Unicode Span 高亮</h2>
            <HumanEditMarker
              compact
              overrides={[
                {
                  override_id: 999,
                  target_type: "event",
                  target_id: "evt_demo",
                  field_name: "one_liner",
                  old_value: "原模型摘要",
                  new_value: "人工锁定摘要",
                  reason_code: "wrong_type",
                  note: "演示锁定",
                  actor: "demo-admin",
                  locked: true,
                  created_at: "2026-12-02T15:00:00Z",
                },
              ]}
            />
          </div>
          <SpanViewer
            contentText={sampleText}
            title="行云科技澄清公告"
            spanStart={35}
            spanEnd={60}
            highlightActive
          />
        </section>

        {/* 11. 简称撞车（实体消歧不默认选择） */}
        <section className="rounded-lg border border-amber-300 bg-amber-50/50 p-4 space-y-2 md:col-span-2 text-xs">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="text-sm font-semibold text-slate-900">
              11. 简称撞车显式候选（禁止默认选择首项）
            </h2>
            <Link href="/audit#disambiguation" className="text-blue-700 hover:underline font-medium">
              前往消歧队列处理 →
            </Link>
          </div>
          <p className="text-slate-700">
            歧义简称 <span className="font-semibold">“曙光”</span> 同时匹配多个实体，系统保持 <span className="font-mono">unresolved</span> 状态并列出候选，必须由人工确认：
          </p>
          <div className="grid gap-2 sm:grid-cols-2">
            <div className="rounded border border-slate-300 bg-white px-3 py-2 text-slate-700">
              ○ 候选 A：中科曙光 (603019.SH)
            </div>
            <div className="rounded border border-slate-300 bg-white px-3 py-2 text-slate-700">
              ○ 候选 B：曙光股份 (600303.SH)
            </div>
          </div>
        </section>
      </div>
    </div>
  );
}
