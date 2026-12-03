import Link from "next/link";
import { ArrowRight } from "lucide-react";
import { StateBadge, type EventState } from "@/components/StateBadge";
import { DEMO_REVIEW_CASES } from "@/lib/curated";
import { getAuditDashboardData, listCuratedEvents } from "@/lib/queries";

export async function DemoEvaluation() {
  const [events, audit] = await Promise.all([listCuratedEvents(), getAuditDashboardData()]);
  const eventsById = new Map(events.map((event) => [event.event_id, event]));
  const initialStates = new Map(
    audit.overrides
      .filter((override) => override.actor === "demo-reviewer" && override.field_name === "state")
      .map((override) => [override.target_id, override.old_value as EventState | null]),
  );

  const cases = DEMO_REVIEW_CASES.map((sample) => {
    const current = eventsById.get(sample.event_id)?.state;
    const ruleState = initialStates.get(sample.event_id) ?? current;
    const passed = ruleState === sample.expected_state;
    return { ...sample, current, ruleState, passed };
  });
  const passedCount = cases.filter((sample) => sample.passed).length;
  const failedCount = cases.filter((sample) => sample.ruleState && !sample.passed).length;

  return (
    <section className="space-y-5">
      <div>
        <h1 className="text-xl font-semibold tracking-tight text-zinc-900">AI 评测中心</h1>
        <p className="mt-2 text-sm text-zinc-600">
          逐案对照虚构样本的预期状态与离线规则结果。发生人工纠偏时，评测沿用纠偏前的规则状态。
        </p>
      </div>
      <div className="flex flex-wrap gap-3 text-sm font-medium">
        <span className="rounded-lg border border-zinc-200 px-3 py-2">共 {cases.length} 案</span>
        <span className="rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-emerald-800">通过 {passedCount}</span>
        <span className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-rose-800">失败 {failedCount}</span>
      </div>
      <ul className="space-y-2">
        {cases.map(({ event_id, label, criterion, expected_state, current, ruleState, passed }) => (
          <li key={event_id} className="rounded-lg border border-zinc-200 bg-white p-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="font-medium text-zinc-900">{label}</h2>
              {current && (
                <Link href={"/events/" + event_id} className="inline-flex items-center gap-1 text-sm text-blue-700 hover:underline">
                  查看事件证据 <ArrowRight className="h-3.5 w-3.5" />
                </Link>
              )}
            </div>
            <p className="mt-1 text-sm text-zinc-600">{criterion}</p>
            <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-2 text-xs text-zinc-700">
              <span className="inline-flex items-center gap-1">预期 <StateBadge state={expected_state as EventState} /></span>
              {ruleState ? (
                <>
                  <span className="inline-flex items-center gap-1">规则 <StateBadge state={ruleState} /></span>
                  <span className={passed ? "font-medium text-emerald-700" : "font-medium text-rose-700"}>
                    {passed ? "通过" : "失败"}
                  </span>
                  {current && ruleState !== current && (
                    <span className="inline-flex items-center gap-1">
                      人工复核后 <StateBadge state={current} />
                    </span>
                  )}
                </>
              ) : <span className="text-amber-700">待导入</span>}
            </div>
          </li>
        ))}
      </ul>
      <p className="text-sm text-zinc-600">
        原验收指标来自本地冻结盲测集，适用范围见{" "}
        <a href="https://github.com/letsgo-6/eventledger/blob/main/docs/eval_b3_report.md" className="text-blue-700 hover:underline">
          历史盲测报告
        </a>。
      </p>
    </section>
  );
}
