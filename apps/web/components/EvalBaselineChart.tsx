import React from "react";
import type { EvalRunRow } from "@/lib/queries";

const METHOD_META: Record<
  EvalRunRow["method"],
  { label: string; color: string; bgCls: string }
> = {
  rule: { label: "纯规则 (Rule)", color: "#64748b", bgCls: "bg-slate-500" },
  embedding: { label: "向量 (Embedding)", color: "#2563eb", bgCls: "bg-blue-600" },
  llm: { label: "LLM 判定 (merge_judge)", color: "#059669", bgCls: "bg-emerald-600" },
};

export function EvalBaselineChart({
  title,
  runs,
}: {
  title: string;
  runs: EvalRunRow[];
}) {
  const byMethod = new Map(runs.map((r) => [r.method, r]));
  const methods: EvalRunRow["method"][] = ["rule", "embedding", "llm"];
  const metrics = [
    { key: "precision" as const, label: "Precision" },
    { key: "recall" as const, label: "Recall" },
    { key: "f1" as const, label: "Pairwise F1" },
  ];

  const ruleF1 = byMethod.get("rule")?.metrics_json.f1 ?? 0;
  const embF1 = byMethod.get("embedding")?.metrics_json.f1 ?? 0;
  const llmF1 = byMethod.get("llm")?.metrics_json.f1 ?? 0;

  return (
    <div className="rounded-lg border border-slate-200 bg-white p-4 space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-sm font-semibold text-slate-900">{title}</h3>
        <div className="flex flex-wrap items-center gap-3 text-xs">
          {methods.map((m) => (
            <div key={m} className="inline-flex items-center gap-1.5 text-slate-700">
              <span className={`inline-block h-2.5 w-2.5 rounded-sm ${METHOD_META[m].bgCls}`} />
              <span>{METHOD_META[m].label}</span>
            </div>
          ))}
        </div>
      </div>

      {/* 无障碍 SVG 分组柱状图，每根柱上方标精确数值（不靠颜色单独传递信息） */}
      <div className="overflow-x-auto">
        <svg viewBox="0 0 540 210" className="w-full min-w-[440px] h-52" role="img" aria-label={title}>
          {[0, 0.25, 0.5, 0.75, 1.0].map((tick) => {
            const y = 170 - tick * 140;
            return (
              <g key={tick}>
                <line x1="48" y1={y} x2="520" y2={y} stroke="#e2e8f0" strokeDasharray={tick === 0 ? undefined : "3 3"} />
                <text x="40" y={y + 4} textAnchor="end" fontSize="10" fill="#64748b">
                  {(tick * 100).toFixed(0)}%
                </text>
              </g>
            );
          })}

          {metrics.map((metric, mIdx) => {
            const groupX = 80 + mIdx * 155;
            return (
              <g key={metric.key}>
                {methods.map((method, idx) => {
                  const row = byMethod.get(method);
                  const val = row ? row.metrics_json[metric.key] : 0;
                  const barH = Math.max(2, val * 140);
                  const x = groupX + idx * 36;
                  const y = 170 - barH;
                  return (
                    <g key={method}>
                      <rect x={x} y={y} width="28" height={barH} rx="2" fill={METHOD_META[method].color} />
                      <text x={x + 14} y={y - 5} textAnchor="middle" fontSize="9.5" fontWeight="600" fill="#0f172a">
                        {(val * 100).toFixed(1)}
                      </text>
                    </g>
                  );
                })}
                <text x={groupX + 50} y="192" textAnchor="middle" fontSize="11" fontWeight="600" fill="#334155">
                  {metric.label}
                </text>
              </g>
            );
          })}
        </svg>
      </div>

      {/* 文字摘要（满足 §9.7：所有图表带文字摘要，不只靠颜色） */}
      <p className="rounded border border-slate-200 bg-slate-50 px-3 py-2 text-xs text-slate-700 leading-5 tabular-nums">
        文字摘要：LLM Pairwise F1 = <strong>{(llmF1 * 100).toFixed(2)}%</strong>，较纯规则基线（{(ruleF1 * 100).toFixed(2)}%）提升{" "}
        <strong>+{((llmF1 - ruleF1) * 100).toFixed(2)} pt</strong>，较向量基线（{(embF1 * 100).toFixed(2)}%）提升{" "}
        <strong>+{((llmF1 - embF1) * 100).toFixed(2)} pt</strong>。
      </p>
    </div>
  );
}

export function ClaimTypeConfusionMatrix({
  labels,
  matrix,
}: {
  labels: string[];
  matrix: number[][];
}) {
  const total = matrix.reduce((acc, row) => acc + row.reduce((a, b) => a + b, 0), 0);
  const diag = matrix.reduce((acc, row, idx) => acc + (row[idx] || 0), 0);

  return (
    <div className="rounded-lg border border-slate-200 bg-white p-4 space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-sm font-semibold text-slate-900">claim_type 抽样混淆矩阵（人工预期行 × 模型预测列）</h3>
        <span className="text-xs text-slate-600 tabular-nums">
          总样本 {total} 条 · 对角命中 {diag} 条
        </span>
      </div>

      <div className="overflow-x-auto">
        <table className="w-full text-xs border-collapse tabular-nums">
          <thead>
            <tr className="border-b border-slate-200 bg-slate-50 text-slate-600">
              <th className="p-2 text-left font-medium">真实 \ 预测</th>
              {labels.map((lbl) => (
                <th key={lbl} className="p-2 text-right font-mono font-semibold">
                  {lbl}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {labels.map((rowLabel, rIdx) => (
              <tr key={rowLabel} className="border-b border-slate-100">
                <td className="p-2 font-mono font-semibold text-slate-800">{rowLabel}</td>
                {labels.map((colLabel, cIdx) => {
                  const val = matrix[rIdx]?.[cIdx] ?? 0;
                  const isDiag = rIdx === cIdx;
                  return (
                    <td
                      key={colLabel}
                      className={`p-2 text-right ${
                        isDiag && val > 0
                          ? "bg-emerald-50 font-semibold text-emerald-900"
                          : val > 0
                          ? "bg-rose-50 font-semibold text-rose-800"
                          : "text-slate-400"
                      }`}
                    >
                      {val}
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <p className="text-xs text-slate-600">
        文字摘要：抽样 {total} 条断言中，对角线正确分类 {diag}/{total} 条（非对角误判 {total - diag} 条）。
      </p>
    </div>
  );
}
