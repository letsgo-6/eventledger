import React from "react";
import Link from "next/link";
import { Activity, Cpu, Lock, ShieldCheck } from "lucide-react";
import { AuditLogTable } from "@/components/AuditLogTable";
import { EntityDisambiguationQueue } from "@/components/EntityDisambiguationQueue";
import { HealthBar } from "@/components/HealthBar";
import { isPublicDemo } from "@/lib/publicDemo";
import { getAuditDashboardData, getHealthSummary } from "@/lib/queries";

export const dynamic = "force-dynamic";

export default async function AuditPage() {
  const publicDemo = isPublicDemo();
  const [health, data] = await Promise.all([
    getHealthSummary(),
    getAuditDashboardData(),
  ]);

  const totalCalls = data.costSummary.reduce((acc, c) => acc + c.call_count, 0);
  const totalTokensIn = data.costSummary.reduce((acc, c) => acc + c.total_tokens_in, 0);
  const totalTokensOut = data.costSummary.reduce((acc, c) => acc + c.total_tokens_out, 0);
  const unresolvedCount = data.mentions.filter((m) => m.status === "unresolved").length;

  const hasSystemFailure =
    health.failedFetchCount > 0 || health.latestRun?.status === "failed";

  return (
    <div className="space-y-5">
      {hasSystemFailure && <HealthBar health={health} />}

      <div>
        <h1 className="text-xl font-semibold text-zinc-900 tracking-tight">
          AI 审计与实体消歧中心
        </h1>
        <p className="mt-0.5 text-xs text-zinc-500">
          全量 LLM 调用审计（只追加防篡改）、人工锁定台账与多主体简称消歧队列
        </p>
      </div>

      {/* 成本与审计汇总卡 */}
      <section className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4 text-xs">
        <div className="rounded-2xl border border-zinc-200/85 bg-white p-4 space-y-1">
          <div className="text-zinc-500 flex items-center gap-1.5">
            <Activity className="h-3.5 w-3.5" />
            <span>累计审计记录</span>
          </div>
          <div className="text-xl font-semibold text-zinc-900 tabular-nums">{totalCalls} 条</div>
          <div className="text-[11px] text-zinc-400">数据库触发器只追加保护</div>
        </div>

        <div className="rounded-2xl border border-zinc-200/85 bg-white p-4 space-y-1">
          <div className="text-zinc-500 flex items-center gap-1.5">
            <Cpu className="h-3.5 w-3.5" />
            <span>Token 消耗 (In / Out)</span>
          </div>
          <div className="text-xl font-semibold text-zinc-900 tabular-nums">
            {totalTokensIn.toLocaleString("zh-CN")} / {totalTokensOut.toLocaleString("zh-CN")}
          </div>
          <div className="text-[11px] text-zinc-400">结构化缓存已启用</div>
        </div>

        <div className="rounded-2xl border border-zinc-200/85 bg-white p-4 space-y-1">
          <div className="text-zinc-500 flex items-center gap-1.5">
            <Lock className="h-3.5 w-3.5" />
            <span>人工修正锁定</span>
          </div>
          <div className="text-xl font-semibold text-blue-700 tabular-nums">
            {data.overrides.length} 条
          </div>
          <div className="text-[11px] text-zinc-400">流水线重跑自动跳过覆写</div>
        </div>

        <div className="rounded-2xl border border-zinc-200/85 bg-white p-4 space-y-1">
          <div className="text-zinc-500 flex items-center gap-1.5">
            <ShieldCheck className="h-3.5 w-3.5" />
            <span>待消歧实体</span>
          </div>
          <div className="text-xl font-semibold text-amber-800 tabular-nums">
            {unresolvedCount} / {data.mentions.length}
          </div>
          <div className="text-[11px] text-zinc-400">撞车简称需人工指认</div>
        </div>
      </section>

      {/* 按任务阶段统计 Token 与耗时 */}
      <section className="rounded-lg border border-slate-200 bg-white p-4 space-y-3">
        <h2 className="text-sm font-semibold text-slate-900">按任务统计调用次数、Token 与平均耗时</h2>
        <div className="overflow-x-auto">
          <table className="w-full text-xs text-left border-collapse tabular-nums">
            <thead>
              <tr className="border-b border-slate-200 bg-slate-50 text-slate-600">
                <th className="p-2 font-medium">动作 (action)</th>
                <th className="p-2 font-medium">执行者 (actor)</th>
                <th className="p-2 font-medium text-right">次数</th>
                <th className="p-2 font-medium text-right">输入 Tokens</th>
                <th className="p-2 font-medium text-right">输出 Tokens</th>
                <th className="p-2 font-medium text-right">平均耗时 (ms)</th>
              </tr>
            </thead>
            <tbody>
              {data.costSummary.map((cs) => (
                <tr key={`${cs.action}-${cs.actor}`} className="border-b border-slate-100">
                  <td className="p-2 font-mono font-medium text-slate-900">{cs.action}</td>
                  <td className="p-2 text-slate-600">{cs.actor}</td>
                  <td className="p-2 text-right font-semibold">{cs.call_count}</td>
                  <td className="p-2 text-right">{cs.total_tokens_in.toLocaleString("zh-CN")}</td>
                  <td className="p-2 text-right">{cs.total_tokens_out.toLocaleString("zh-CN")}</td>
                  <td className="p-2 text-right">{cs.avg_latency_ms}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      {/* 实体消歧队列（#disambiguation） */}
      <section id="disambiguation" className="space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-base font-semibold text-slate-900">
            实体消歧待确认队列（简称撞车显式候选）
          </h2>
          <span className="text-xs text-slate-500">
            {publicDemo ? "选择虚构候选公司后查看对应档案，选择仅在此页面有效。" : "规则：发现简称歧义（如“曙光”）时列出全部候选，严禁默认选中首项"}
          </span>
        </div>
        <EntityDisambiguationQueue initialMentions={data.mentions} publicDemo={publicDemo} />
      </section>

      {/* 人工修正锁定清单与原因码分布 */}
      <section className="rounded-lg border border-slate-200 bg-white p-4 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-sm font-semibold text-slate-900">人工修正与重跑保护台账 (human_overrides)</h2>
          <div className="flex flex-wrap gap-1.5 text-[11px]">
            {Object.entries(data.reasonBreakdown).map(([rc, cnt]) => (
              <span key={rc} className="rounded border border-slate-200 bg-slate-50 px-2 py-0.5 text-slate-700 tabular-nums">
                {rc}: {cnt}
              </span>
            ))}
          </div>
        </div>

        {data.overrides.length === 0 ? (
          <p className="text-xs text-slate-500 py-4 text-center">
            暂无人工修正记录。可在任意事件详情页触发“修正结论/合并/拆分/断言纠偏”并锁定。
          </p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-xs text-left border-collapse">
              <thead>
                <tr className="border-b border-slate-200 bg-slate-50 text-slate-600">
                  <th className="p-2 font-medium">ID / 对象</th>
                  <th className="p-2 font-medium">字段</th>
                  <th className="p-2 font-medium">原值 → 修正值</th>
                  <th className="p-2 font-medium">原因码 / 备注</th>
                  <th className="p-2 font-medium">操作者 / 时间</th>
                </tr>
              </thead>
              <tbody>
                {data.overrides.map((ov) => (
                  <tr key={ov.override_id} className="border-b border-slate-100 hover:bg-slate-50/70">
                    <td className="p-2 font-mono text-[11px]">
                      <div>#{ov.override_id} · {ov.target_type}:{ov.target_id}</div>
                      {ov.target_type === "event" && (
                        <Link
                          href={`/events/${encodeURIComponent(ov.target_id)}`}
                          className="inline-flex items-center gap-1 rounded-md border border-blue-200 bg-blue-50 px-2 py-0.5 text-[11px] font-medium text-blue-700 hover:bg-blue-100 font-sans mt-1"
                        >
                          查看事件 →
                        </Link>
                      )}
                    </td>
                    <td className="p-2 font-mono text-slate-700">{ov.field_name}</td>
                    <td className="p-2">
                      <span className="line-through text-slate-400">{ov.old_value || "空"}</span>
                      <span className="mx-1 text-slate-400">→</span>
                      <span className="font-semibold text-slate-900">{ov.new_value}</span>
                    </td>
                    <td className="p-2 text-slate-700">
                      <span className="rounded border border-indigo-200 bg-indigo-50 px-1.5 py-0.5 font-mono text-[11px] text-indigo-800 mr-1.5">
                        {ov.reason_code}
                      </span>
                      <span>{ov.note || "—"}</span>
                    </td>
                    <td className="p-2 text-slate-500 tabular-nums whitespace-nowrap">
                      <div>{ov.actor}</div>
                      <div>{new Date(ov.created_at).toLocaleString("zh-CN", { timeZone: "Asia/Shanghai" })}</div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {/* AI 决策审计明细表 */}
      <section className="space-y-3">
        <h2 className="text-base font-semibold text-slate-900">AI 决策与系统保护审计流水（最近 120 条）</h2>
        <AuditLogTable logs={data.logs} />
      </section>
    </div>
  );
}
