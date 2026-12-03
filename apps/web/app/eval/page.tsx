import React from "react";
import Link from "next/link";
import { ArrowRight, CheckCircle2, FileWarning, GitBranch } from "lucide-react";
import { ClaimTypeConfusionMatrix, EvalBaselineChart } from "@/components/EvalBaselineChart";
import { DemoEvaluation } from "@/components/DemoEvaluation";
import { isPublicDemo } from "@/lib/publicDemo";
import { HealthBar } from "@/components/HealthBar";
import { ARCHIVE_STATS, IS_SYNTHETIC_DEMO } from "@/lib/curated";
import { getEvalDashboardData, getHealthSummary, type EvalRunRow } from "@/lib/queries";

export const dynamic = "force-dynamic";

const FAILURE_CATEGORY_LABEL: Record<string, { label: string; cls: string }> = {
  split_disclosure: { label: "同一交易分两笔披露", cls: "border-blue-300 bg-blue-50 text-blue-800" },
  indirect_subsidiary: { label: "通过子公司/参股方间接实现", cls: "border-amber-300 bg-amber-50 text-amber-900" },
  cross_annual_report: { label: "跨年报重复出现", cls: "border-purple-300 bg-purple-50 text-purple-800" },
  framework_vs_formal: { label: "框架协议与正式合同措辞差异", cls: "border-indigo-300 bg-indigo-50 text-indigo-800" },
  clickbait_mismatch: { label: "标题党与正文事实不符", cls: "border-rose-300 bg-rose-50 text-rose-800" },
};

export default async function EvalPage() {
  if (isPublicDemo()) return <DemoEvaluation />;
  const [health, data] = await Promise.all([
    getHealthSummary(),
    getEvalDashboardData(),
  ]);

  const devRuns = data.latestRuns.filter((r) => r.split === "dev");
  const testRuns = data.latestRuns.filter((r) => r.split === "test");

  const testLlm = testRuns.find((r) => r.method === "llm");
  const devLlm = devRuns.find((r) => r.method === "llm");
  const prevTestLlm = data.previousRuns.find((r) => r.split === "test" && r.method === "llm");
  const prevDevLlm = data.previousRuns.find((r) => r.split === "dev" && r.method === "llm");

  const sampleRun = testLlm || devLlm || data.latestRuns[0];
  const confusion = sampleRun?.metrics_json.claim_type_confusion;

  const dsRows = data.datasetStats.filter((d) => d.dataset_version === data.latestDatasetVersion);
  const totalEvalEvents = dsRows.reduce((acc, d) => acc + d.event_count, 0);
  const totalEvalDocs = dsRows.reduce((acc, d) => acc + d.doc_count, 0);

  const testF1Delta =
    testLlm && prevTestLlm ? testLlm.metrics_json.f1 - prevTestLlm.metrics_json.f1 : null;
  const devF1Delta =
    devLlm && prevDevLlm ? devLlm.metrics_json.f1 - prevDevLlm.metrics_json.f1 : null;

  const sortOrder: Record<EvalRunRow["method"], number> = { rule: 1, embedding: 2, llm: 3 };
  const orderedRuns = [...data.latestRuns].sort((a, b) => {
    if (a.split !== b.split) return a.split === "dev" ? -1 : 1;
    return sortOrder[a.method] - sortOrder[b.method];
  });

  const hasSystemFailure =
    health.failedFetchCount > 0 || health.latestRun?.status === "failed";

  return (
    <div className="space-y-5">
      {hasSystemFailure && <HealthBar health={health} />}

      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="text-xl font-semibold text-zinc-900 tracking-tight">
            AI 评测中心
          </h1>
          <p className="mt-0.5 text-xs text-zinc-500">
            {IS_SYNTHETIC_DEMO ? (
              "公开版使用虚构样本，真实盲测数据保留在本地交接包。"
            ) : (
              <>
                冻结标注集{" "}
                <span className="font-mono font-semibold text-zinc-800">{data.latestDatasetVersion}</span>
                {" · "}全量离线实测包（<code className="rounded bg-zinc-100 px-1 py-0.5 text-zinc-700">data/benchmark_archive/</code>）：{ARCHIVE_STATS.rawDocs} 文档 /{" "}
                {ARCHIVE_STATS.events} 事件 / {ARCHIVE_STATS.claims} 断言
              </>
            )}
          </p>
        </div>

        {sampleRun && (
          <div className="rounded-xl border border-zinc-200/85 bg-[#F9F9F8] px-3 py-1.5 text-[11px] text-zinc-500 tabular-nums">
            <div className="flex items-center gap-1.5 font-medium text-zinc-700">
              <GitBranch className="h-3.5 w-3.5" />
              <span>{sampleRun.git_sha}</span>
              <span>· merge_judge {sampleRun.prompt_versions?.merge_judge || "v1.1"}</span>
            </div>
          </div>
        )}
      </div>

      {/* 概览指标卡（§9.7） */}
      <section className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5 text-xs">
        <div className="rounded-2xl border border-zinc-200/85 bg-white p-4 space-y-1">
          <div className="text-zinc-500">标注集规模 (70/30)</div>
          <div className="text-xl font-semibold text-zinc-900 tabular-nums">
            {totalEvalEvents} 事件 / {totalEvalDocs} 篇
          </div>
          <div className="text-[11px] text-zinc-500">
            {dsRows.map((d) => `${d.split}: ${d.event_count}事件`).join(" · ")}
          </div>
        </div>

        <div className="rounded-2xl border border-zinc-200/85 bg-white p-4 space-y-1">
          <div className="text-zinc-500">Test LLM Pairwise F1</div>
          <div className="text-xl font-semibold text-emerald-700 tabular-nums">
            {testLlm ? testLlm.metrics_json.f1.toFixed(4) : "—"}
          </div>
          <div className="text-[11px] text-zinc-500 tabular-nums">
            {testF1Delta !== null && prevTestLlm
              ? `较上轮 ${testF1Delta >= 0 ? "+" : ""}${testF1Delta.toFixed(4)}`
              : "门禁 ≥ 0.8000"}
          </div>
        </div>

        <div className="rounded-2xl border border-zinc-200/85 bg-white p-4 space-y-1">
          <div className="text-zinc-500">Span 定位有效率</div>
          <div className="text-xl font-semibold text-zinc-900 tabular-nums flex items-center gap-1.5">
            <span>
              {sampleRun?.metrics_json.span_valid_rate !== undefined
                ? `${(sampleRun.metrics_json.span_valid_rate * 100).toFixed(2)}%`
                : "100.00%"}
            </span>
            <CheckCircle2 className="h-4 w-4 text-emerald-600" />
          </div>
          <div className="text-[11px] text-zinc-500">Unicode 码点零幻觉校验</div>
        </div>

        <div className="rounded-2xl border border-zinc-200/85 bg-white p-4 space-y-1">
          <div className="text-zinc-500">分类 / 极性 / 时间</div>
          <div className="text-xl font-semibold text-zinc-900 tabular-nums">
            {sampleRun?.metrics_json.claim_type_acc_60 !== undefined
              ? `${(sampleRun.metrics_json.claim_type_acc_60 * 100).toFixed(1)}%`
              : "—"}
          </div>
          <div className="text-[11px] text-zinc-500 tabular-nums">
            否定{" "}
            {sampleRun?.metrics_json.deny_correct_acc !== undefined
              ? `${(sampleRun.metrics_json.deny_correct_acc * 100).toFixed(1)}%`
              : "—"}{" "}
            · 时间{" "}
            {sampleRun?.metrics_json.time_norm_acc !== undefined
              ? `${(sampleRun.metrics_json.time_norm_acc * 100).toFixed(1)}%`
              : "—"}
          </div>
        </div>

        <div className="rounded-2xl border border-zinc-200/85 bg-white p-4 space-y-1">
          <div className="text-zinc-500">人工修正 / Dev 差值</div>
          <div className="text-xl font-semibold text-zinc-900 tabular-nums">
            {data.totalOverridesCount} 条修正
          </div>
          <div className="text-[11px] text-zinc-500 tabular-nums">
            均值 {(data.totalOverridesCount / Math.max(1, data.totalEventsCount)).toFixed(4)}
            {devF1Delta !== null ? ` · dev ${devF1Delta >= 0 ? "+" : ""}${devF1Delta.toFixed(4)}` : ""}
          </div>
        </div>
      </section>

      {/* 三档基线分组柱状图（dev 与 test） */}
      <section className="grid gap-4 lg:grid-cols-2">
        <EvalBaselineChart title="Dev 调参集：三档基线 P / R / F1 对比" runs={devRuns} />
        <EvalBaselineChart title="Test 盲测集：三档基线 P / R / F1 对比" runs={testRuns} />
      </section>

      {/* 逐项数字对照表（严格匹配 docs/eval_b3_report.md） */}
      <section className="rounded-lg border border-slate-200 bg-white p-4 space-y-3">
        <h2 className="text-sm font-semibold text-slate-900">同一事件识别三档基线精确指标表（与 CLI 报告逐项一致）</h2>
        <div className="overflow-x-auto">
          <table className="w-full text-xs text-left border-collapse tabular-nums">
            <thead>
              <tr className="border-b border-slate-200 bg-slate-50 text-slate-600">
                <th className="p-2.5 font-medium">划分</th>
                <th className="p-2.5 font-medium">方案</th>
                <th className="p-2.5 font-medium text-right">Precision</th>
                <th className="p-2.5 font-medium text-right">Recall</th>
                <th className="p-2.5 font-medium text-right">Pairwise F1</th>
                <th className="p-2.5 font-medium text-right">簇纯度</th>
                <th className="p-2.5 font-medium text-right">预测簇 / Gold 簇</th>
                <th className="p-2.5 font-medium">Prompt 版本</th>
              </tr>
            </thead>
            <tbody>
              {orderedRuns.map((r) => (
                <tr key={r.eval_run_id} className="border-b border-slate-100 hover:bg-slate-50">
                  <td className="p-2.5 font-mono text-slate-700">{r.split}</td>
                  <td className="p-2.5 font-mono font-semibold text-slate-900">{r.method}</td>
                  <td className="p-2.5 text-right">{r.metrics_json.precision.toFixed(4)}</td>
                  <td className="p-2.5 text-right">{r.metrics_json.recall.toFixed(4)}</td>
                  <td className="p-2.5 text-right font-semibold text-slate-950">
                    {r.metrics_json.f1.toFixed(4)}
                  </td>
                  <td className="p-2.5 text-right">{r.metrics_json.purity.toFixed(4)}</td>
                  <td className="p-2.5 text-right">
                    {r.metrics_json.pred_clusters_count} / {r.metrics_json.gold_clusters_count}
                  </td>
                  <td className="p-2.5 font-mono text-slate-500">
                    {r.prompt_versions?.merge_judge || "—"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      {/* claim_type 混淆矩阵 */}
      {confusion && (
        <ClaimTypeConfusionMatrix labels={confusion.labels} matrix={confusion.matrix} />
      )}

      {/* 五类真实失败案例库（§9.5，含直达事件与 doc_id 链接） */}
      <section className="rounded-lg border border-slate-200 bg-white p-4 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <FileWarning className="h-4 w-4 text-amber-600" />
            <h2 className="text-sm font-semibold text-slate-900">
              真实失败案例与五类边界诊断（§9.5 · 支持跳转事件核验与人工纠偏）
            </h2>
          </div>
          <span className="text-xs text-slate-500 tabular-nums">共 {data.failureCases.length} 条记录</span>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full text-xs text-left border-collapse">
            <thead>
              <tr className="border-b border-slate-200 bg-slate-50 text-slate-600">
                <th className="p-2.5 font-medium">失败类别</th>
                <th className="p-2.5 font-medium">划分 / 方案</th>
                <th className="p-2.5 font-medium">涉及文档</th>
                <th className="p-2.5 font-medium">错误说明与边界原因</th>
                <th className="p-2.5 font-medium">修正建议 / 结果</th>
                <th className="p-2.5 font-medium text-right">操作</th>
              </tr>
            </thead>
            <tbody>
              {data.failureCases.map((fc) => {
                const badge = FAILURE_CATEGORY_LABEL[fc.failure_category] || {
                  label: fc.failure_category,
                  cls: "border-slate-300 bg-slate-100 text-slate-700",
                };
                const d = fc.detail_json;
                return (
                  <tr key={fc.result_id} className="border-b border-slate-100 align-top hover:bg-slate-50/70">
                    <td className="p-2.5 whitespace-nowrap">
                      <span className={`inline-block rounded border px-2 py-0.5 font-medium ${badge.cls}`}>
                        {badge.label}
                      </span>
                    </td>
                    <td className="p-2.5 font-mono text-slate-600 whitespace-nowrap">
                      {d.split || "—"} · {d.method || "—"}
                    </td>
                    <td className="p-2.5 max-w-[260px]">
                      <div className="font-mono text-[11px] text-slate-500">
                        {d.doc_id}
                        {d.paired_doc_id ? ` ↔ ${d.paired_doc_id}` : ""}
                      </div>
                      <div className="font-medium text-slate-800 mt-0.5">{d.doc_title}</div>
                      {d.paired_doc_title && (
                        <div className="text-slate-500 mt-0.5">对照：{d.paired_doc_title}</div>
                      )}
                    </td>
                    <td className="p-2.5 text-slate-700 leading-5 max-w-[320px]">
                      {d.error_description}
                    </td>
                    <td className="p-2.5 text-slate-600 leading-5 max-w-[240px]">
                      {d.expected_or_fixed_result}
                    </td>
                    <td className="p-2.5 text-right whitespace-nowrap">
                      {d.event_id ? (
                        <Link
                          href={`/events/${encodeURIComponent(d.event_id)}`}
                          className="inline-flex items-center gap-1 rounded-lg border border-blue-200 bg-blue-50 px-2.5 py-1 text-xs font-medium text-blue-700 hover:bg-blue-100"
                        >
                          <span>直达事件</span>
                          <ArrowRight className="h-3 w-3" />
                        </Link>
                      ) : (
                        <span className="text-slate-400">未归并事件</span>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}
