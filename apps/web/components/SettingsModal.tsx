"use client";

import React, { useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import {
  Activity,
  AlertTriangle,
  CheckCircle2,
  Cpu,
  Database,
  Eye,
  EyeOff,
  Globe,
  KeyRound,
  Loader2,
  RotateCcw,
  Save,
  Sliders,
  Trash2,
  X,
} from "lucide-react";

type SettingsGroup = "llm" | "datasource" | "infra" | "runtime";

interface FieldItem {
  key: string;
  group: SettingsGroup;
  label: string;
  description: string;
  isSecret: boolean;
  isDbUrl?: boolean;
  defaultValue: string;
  placeholder: string;
  inputType: "password" | "url" | "text" | "select" | "toggle";
  options?: Array<{ value: string; label: string }>;
  configured: boolean;
  masked: string;
  value: string;
}

interface ConnectivityCheck {
  status: "ok" | "offline" | "error";
  latency_ms: number;
  message: string;
}

const GROUP_META: Array<{
  id: SettingsGroup;
  title: string;
  subtitle: string;
  Icon: React.ComponentType<{ className?: string }>;
}> = [
  {
    id: "llm",
    title: "大模型 API 配置",
    subtitle: "支持接入 DeepSeek 或任意 OpenAI 兼容网关、Model 与 Key",
    Icon: Cpu,
  },
  {
    id: "datasource",
    title: "iFinD MCP & 扶摇金融数据源",
    subtitle: "接入自己的同花顺数据凭证与接口地址，用于实时拉取公告与行情",
    Icon: Globe,
  },
  {
    id: "infra",
    title: "数据库与后端服务 URL",
    subtitle: "修改 PostgreSQL 连接串或 FastAPI Pipeline 地址与管理 Token",
    Icon: Database,
  },
  {
    id: "runtime",
    title: "运行模式与故障演示开关",
    subtitle: "切换离线缓存演示模式或注入降级故障验证可观测性",
    Icon: Sliders,
  },
];

export function SettingsModal({
  open,
  onClose,
}: {
  open: boolean;
  onClose: () => void;
}) {
  const router = useRouter();
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [testing, setTesting] = useState(false);
  const [clearingAll, setClearingAll] = useState(false);
  const [confirmClearAll, setConfirmClearAll] = useState(false);

  const [envPath, setEnvPath] = useState("");
  const [envExists, setEnvExists] = useState(true);
  const [fields, setFields] = useState<FieldItem[]>([]);
  const [draftValues, setDraftValues] = useState<Record<string, string>>({});
  const [clearQueue, setClearQueue] = useState<Record<string, boolean>>({});
  const [visibleSecrets, setVisibleSecrets] = useState<Record<string, boolean>>({});

  const [activeGroup, setActiveGroup] = useState<SettingsGroup | "all">("all");
  const [notice, setNotice] = useState<{
    type: "success" | "error" | "warn";
    text: string;
  } | null>(null);
  const [checks, setChecks] = useState<Record<string, ConnectivityCheck> | null>(null);

  const applyServerSnapshot = useCallback(
    (payload: { envPath?: string; envExists?: boolean; fields?: FieldItem[] }) => {
      if (payload.envPath) setEnvPath(payload.envPath);
      if (typeof payload.envExists === "boolean") setEnvExists(payload.envExists);
      const list = Array.isArray(payload.fields) ? payload.fields : [];
      setFields(list);
      const nextDraft: Record<string, string> = {};
      for (const f of list) {
        nextDraft[f.key] = f.isSecret ? "" : f.value;
      }
      setDraftValues(nextDraft);
      setClearQueue({});
    },
    []
  );

  const loadSettings = useCallback(async () => {
    setLoading(true);
    setNotice(null);
    try {
      const resp = await fetch("/api/settings", { cache: "no-store" });
      const data = await resp.json();
      if (!resp.ok || !data.ok) {
        setNotice({
          type: "error",
          text: data.message || `读取配置失败 (${resp.status})`,
        });
        return;
      }
      applyServerSnapshot(data);
    } catch (err) {
      setNotice({
        type: "error",
        text: err instanceof Error ? err.message : "配置读取请求失败",
      });
    } finally {
      setLoading(false);
    }
  }, [applyServerSnapshot]);

  useEffect(() => {
    if (!open) return;
    setChecks(null);
    setConfirmClearAll(false);
    loadSettings();
  }, [open, loadSettings]);

  useEffect(() => {
    if (!open) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !saving && !testing && !clearingAll) {
        onClose();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [open, saving, testing, clearingAll, onClose]);

  if (!open) return null;

  const handleSave = async () => {
    setSaving(true);
    setNotice(null);
    try {
      const updates: Record<string, string> = {};
      const clearKeys: string[] = [];

      for (const f of fields) {
        if (clearQueue[f.key]) {
          clearKeys.push(f.key);
          continue;
        }
        const val = (draftValues[f.key] ?? "").trim();
        if (f.isSecret) {
          if (val !== "") {
            updates[f.key] = val;
          }
        } else {
          if (val !== f.value) {
            updates[f.key] = val;
          }
        }
      }

      const resp = await fetch("/api/settings", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ updates, clearKeys }),
      });
      const data = await resp.json();
      if (!resp.ok || !data.ok) {
        setNotice({
          type: "error",
          text: data.message || `保存失败 (${resp.status})`,
        });
        return;
      }
      applyServerSnapshot(data);

      const parts: string[] = [];
      parts.push(
        data.persistedToFile
          ? "已写入 .env 并同步内存配置"
          : `已同步内存配置（.env 写入受限：${data.persistError || "只读"}）`
      );
      parts.push(
        data.pipelineReloaded
          ? "FastAPI 后端已热重载生效"
          : `FastAPI 暂未热重载（${data.pipelineDetail || "请确认 8000 服务运行"}）`
      );
      setNotice({
        type: data.persistedToFile && data.pipelineReloaded ? "success" : "warn",
        text: parts.join(" · "),
      });
      router.refresh();
    } catch (err) {
      setNotice({
        type: "error",
        text: err instanceof Error ? err.message : "保存请求异常",
      });
    } finally {
      setSaving(false);
    }
  };

  const handleClearAllSecrets = async () => {
    setClearingAll(true);
    setConfirmClearAll(false);
    setNotice(null);
    try {
      const resp = await fetch("/api/settings", {
        method: "DELETE",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ scope: "secrets" }),
      });
      const data = await resp.json();
      if (!resp.ok || !data.ok) {
        setNotice({
          type: "error",
          text: data.message || "清空密钥失败",
        });
        return;
      }
      applyServerSnapshot(data);
      setNotice({
        type: "warn",
        text: `已清空 ${(data.clearedKeys as string[] | undefined)?.length ?? 0} 项 API 密钥，可填入自己的 Key 后保存热生效。`,
      });
      router.refresh();
    } catch (err) {
      setNotice({
        type: "error",
        text: err instanceof Error ? err.message : "清空操作异常",
      });
    } finally {
      setClearingAll(false);
    }
  };

  const handleTestConnectivity = async () => {
    setTesting(true);
    setNotice(null);
    try {
      const resp = await fetch("/api/settings/test", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ target: "all" }),
      });
      const data = await resp.json();
      if (data.checks && typeof data.checks === "object") {
        setChecks(data.checks as Record<string, ConnectivityCheck>);
      }
      if (!resp.ok && !data.checks) {
        setNotice({
          type: "error",
          text: data.error || `连通性探测失败 (${resp.status})`,
        });
      }
    } catch (err) {
      setNotice({
        type: "error",
        text: err instanceof Error ? err.message : "连通性测试异常",
      });
    } finally {
      setTesting(false);
    }
  };

  const visibleGroups =
    activeGroup === "all"
      ? GROUP_META
      : GROUP_META.filter((g) => g.id === activeGroup);

  const checkLabelMap: Record<string, string> = {
    db: "PostgreSQL",
    llm: "大模型网关",
    ifind: "iFinD MCP",
    fuyao: "扶摇 API",
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-zinc-950/40 backdrop-blur-[2px] p-4"
      onClick={() => {
        if (!saving && !testing && !clearingAll) onClose();
      }}
    >
      <div
        className="w-full max-w-3xl max-h-[90vh] flex flex-col rounded-2xl border border-zinc-200 bg-white shadow-2xl overflow-hidden"
        onClick={(e) => e.stopPropagation()}
      >
        {/* 头部 */}
        <div className="border-b border-zinc-200/80 bg-[#F9F9F8] px-5 py-4 flex items-start justify-between gap-3">
          <div>
            <div className="flex items-center gap-2">
              <KeyRound className="h-4 w-4 text-blue-600" />
              <h2 className="text-base font-semibold text-zinc-900">
                系统设置与 .env / 接口密钥管理
              </h2>
            </div>
            <p className="mt-1 text-[11px] text-zinc-500 flex flex-wrap items-center gap-1.5">
              <span>
                直接修改、清除或接入自己的 API 密钥与 URL，保存后前后端热重载生效（密钥仅展示脱敏状态）
              </span>
              {envPath && (
                <code className="rounded bg-zinc-200/70 px-1.5 py-0.5 text-[10px] text-zinc-700">
                  {envPath}
                  {!envExists ? "（待新建）" : ""}
                </code>
              )}
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1.5 text-zinc-400 hover:bg-zinc-200/70 hover:text-zinc-800"
            aria-label="关闭设置"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* 分组快速筛选栏 */}
        <div className="border-b border-zinc-100 bg-white px-5 py-2 flex flex-wrap items-center gap-1.5 text-xs">
          <button
            type="button"
            onClick={() => setActiveGroup("all")}
            className={`rounded-full px-3 py-1 font-medium transition-colors ${
              activeGroup === "all"
                ? "bg-zinc-900 text-white"
                : "bg-zinc-100 text-zinc-600 hover:bg-zinc-200/70"
            }`}
          >
            全部配置 ({fields.length})
          </button>
          {GROUP_META.map((g) => (
            <button
              key={g.id}
              type="button"
              onClick={() => setActiveGroup(g.id)}
              className={`rounded-full px-3 py-1 font-medium transition-colors ${
                activeGroup === g.id
                  ? "bg-blue-600 text-white"
                  : "bg-zinc-100 text-zinc-600 hover:bg-zinc-200/70"
              }`}
            >
              {g.title}
            </button>
          ))}
        </div>

        {/* 主体表单滚动区 */}
        <div className="flex-1 overflow-y-auto p-5 space-y-5">
          {notice && (
            <div
              className={`rounded-xl border px-3.5 py-2.5 text-xs flex items-start gap-2 ${
                notice.type === "success"
                  ? "border-emerald-300 bg-emerald-50 text-emerald-900"
                  : notice.type === "warn"
                    ? "border-amber-300 bg-amber-50 text-amber-900"
                    : "border-rose-200 bg-rose-50 text-rose-800"
              }`}
            >
              {notice.type === "success" ? (
                <CheckCircle2 className="h-4 w-4 text-emerald-600 shrink-0 mt-0.5" />
              ) : (
                <AlertTriangle className="h-4 w-4 shrink-0 mt-0.5" />
              )}
              <span>{notice.text}</span>
            </div>
          )}

          {/* 连通性检测结果 */}
          {checks && (
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5 rounded-xl border border-zinc-200 bg-[#F9F9F8] p-3">
              {Object.entries(checks).map(([key, c]) => (
                <div
                  key={key}
                  className="rounded-lg border border-zinc-200 bg-white px-3 py-2 text-xs space-y-0.5"
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-semibold text-zinc-800">
                      {checkLabelMap[key] || key}
                    </span>
                    <span
                      className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[10px] font-medium ${
                        c.status === "ok"
                          ? "bg-emerald-100 text-emerald-800"
                          : c.status === "offline"
                            ? "bg-zinc-100 text-zinc-600"
                            : "bg-rose-100 text-rose-800"
                      }`}
                    >
                      {c.status === "ok"
                        ? `连通 · ${c.latency_ms}ms`
                        : c.status === "offline"
                          ? "离线模式"
                          : "异常"}
                    </span>
                  </div>
                  <div className="text-[11px] text-zinc-500 truncate" title={c.message}>
                    {c.message}
                  </div>
                </div>
              ))}
            </div>
          )}

          {loading ? (
            <div className="flex items-center justify-center py-12 text-xs text-zinc-500 gap-2">
              <Loader2 className="h-4 w-4 animate-spin text-blue-600" />
              <span>正在读取 .env 与运行配置...</span>
            </div>
          ) : (
            visibleGroups.map(({ id, title, subtitle, Icon }) => {
              const groupFields = fields.filter((f) => f.group === id);
              if (groupFields.length === 0) return null;

              return (
                <section
                  key={id}
                  className="rounded-2xl border border-zinc-200/85 bg-white overflow-hidden"
                >
                  <div className="border-b border-zinc-100 bg-[#F9F9F8] px-4 py-2.5 flex items-center gap-2">
                    <Icon className="h-4 w-4 text-zinc-600 shrink-0" />
                    <div>
                      <h3 className="text-xs font-semibold text-zinc-900">{title}</h3>
                      <p className="text-[11px] text-zinc-500">{subtitle}</p>
                    </div>
                  </div>

                  <div className="divide-y divide-zinc-100">
                    {groupFields.map((f) => {
                      const isPendingClear = Boolean(clearQueue[f.key]);
                      const draft = draftValues[f.key] ?? "";
                      const isVisible = Boolean(visibleSecrets[f.key]);

                      return (
                        <div key={f.key} className="p-4 space-y-2">
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <div className="flex flex-wrap items-center gap-2 min-w-0">
                              <span className="text-xs font-semibold text-zinc-900">
                                {f.label}
                              </span>
                              <code className="rounded bg-zinc-100 px-1.5 py-0.5 text-[10px] font-mono text-zinc-600">
                                {f.key}
                              </code>
                              {f.isSecret && (
                                <span
                                  className={`rounded-full px-2 py-0.5 text-[10px] font-medium ${
                                    isPendingClear
                                      ? "bg-amber-100 text-amber-900"
                                      : f.configured
                                        ? "bg-emerald-50 text-emerald-700 border border-emerald-200"
                                        : "bg-zinc-100 text-zinc-500"
                                  }`}
                                >
                                  {isPendingClear
                                    ? "将在保存后清除"
                                    : f.configured
                                      ? `已配置：${f.masked}`
                                      : "未配置"}
                                </span>
                              )}
                            </div>

                            <div className="flex items-center gap-1.5">
                              {!f.isSecret && f.defaultValue !== "" && (
                                <button
                                  type="button"
                                  onClick={() => {
                                    setClearQueue((prev) => ({ ...prev, [f.key]: false }));
                                    setDraftValues((prev) => ({
                                      ...prev,
                                      [f.key]: f.defaultValue,
                                    }));
                                  }}
                                  className="inline-flex items-center gap-1 rounded-md border border-zinc-200 bg-white px-2 py-0.5 text-[11px] text-zinc-600 hover:bg-zinc-50"
                                >
                                  <RotateCcw className="h-2.5 w-2.5" />
                                  <span>恢复默认</span>
                                </button>
                              )}

                              <button
                                type="button"
                                onClick={() => {
                                  if (f.isSecret) {
                                    const nextState = !isPendingClear;
                                    setClearQueue((prev) => ({
                                      ...prev,
                                      [f.key]: nextState,
                                    }));
                                    if (nextState) {
                                      setDraftValues((prev) => ({ ...prev, [f.key]: "" }));
                                    }
                                  } else {
                                    setDraftValues((prev) => ({ ...prev, [f.key]: "" }));
                                    setClearQueue((prev) => ({ ...prev, [f.key]: true }));
                                  }
                                }}
                                className={`inline-flex items-center gap-1 rounded-md border px-2 py-0.5 text-[11px] font-medium transition-colors ${
                                  isPendingClear
                                    ? "border-amber-300 bg-amber-50 text-amber-900 hover:bg-amber-100"
                                    : "border-zinc-200 bg-white text-zinc-600 hover:border-rose-200 hover:bg-rose-50 hover:text-rose-700"
                                }`}
                              >
                                <Trash2 className="h-2.5 w-2.5" />
                                <span>{isPendingClear ? "撤销清除" : "清除"}</span>
                              </button>
                            </div>
                          </div>

                          <p className="text-[11px] text-zinc-500">{f.description}</p>

                          {f.inputType === "toggle" ? (
                            <div className="flex items-center gap-2">
                              <button
                                type="button"
                                onClick={() => {
                                  setClearQueue((prev) => ({ ...prev, [f.key]: false }));
                                  setDraftValues((prev) => ({
                                    ...prev,
                                    [f.key]:
                                      (prev[f.key] ?? "false").toLowerCase() === "true"
                                        ? "false"
                                        : "true",
                                  }));
                                }}
                                className={`inline-flex items-center gap-2 rounded-xl border px-3 py-1.5 text-xs font-medium transition-colors ${
                                  draft.toLowerCase() === "true"
                                    ? "border-amber-300 bg-amber-50 text-amber-900"
                                    : "border-emerald-300 bg-emerald-50 text-emerald-800"
                                }`}
                              >
                                <span>
                                  {draft.toLowerCase() === "true"
                                    ? "已开启离线演示模式 (DEMO_MODE=true)"
                                    : "已关闭离线模式 · 直连实时 API (DEMO_MODE=false)"}
                                </span>
                              </button>
                            </div>
                          ) : f.inputType === "select" && f.options ? (
                            <select
                              value={draft}
                              onChange={(e) => {
                                setClearQueue((prev) => ({ ...prev, [f.key]: false }));
                                setDraftValues((prev) => ({
                                  ...prev,
                                  [f.key]: e.target.value,
                                }));
                              }}
                              className="w-full rounded-xl border border-zinc-200 bg-white px-3 py-2 text-xs text-zinc-900 focus:border-blue-500 focus:outline-none"
                            >
                              {f.options.map((opt) => (
                                <option key={opt.value} value={opt.value}>
                                  {opt.label}
                                </option>
                              ))}
                            </select>
                          ) : (
                            <div className="relative">
                              <input
                                type={f.isSecret && !isVisible ? "password" : "text"}
                                disabled={f.isSecret && isPendingClear}
                                value={draft}
                                onChange={(e) => {
                                  setClearQueue((prev) => ({ ...prev, [f.key]: false }));
                                  setDraftValues((prev) => ({
                                    ...prev,
                                    [f.key]: e.target.value,
                                  }));
                                }}
                                placeholder={
                                  isPendingClear ? "已标记为保存时清空" : f.placeholder
                                }
                                autoComplete="off"
                                className="w-full rounded-xl border border-zinc-200 bg-white px-3 py-2 pr-9 text-xs font-mono text-zinc-900 placeholder:font-sans placeholder:text-zinc-400 focus:border-blue-500 focus:outline-none disabled:bg-zinc-50 disabled:text-zinc-400"
                              />
                              {f.isSecret && (
                                <button
                                  type="button"
                                  onClick={() =>
                                    setVisibleSecrets((prev) => ({
                                      ...prev,
                                      [f.key]: !prev[f.key],
                                    }))
                                  }
                                  className="absolute right-2.5 top-2 text-zinc-400 hover:text-zinc-700"
                                  aria-label={isVisible ? "隐藏输入" : "显示输入"}
                                >
                                  {isVisible ? (
                                    <EyeOff className="h-4 w-4" />
                                  ) : (
                                    <Eye className="h-4 w-4" />
                                  )}
                                </button>
                              )}
                            </div>
                          )}
                        </div>
                      );
                    })}
                  </div>
                </section>
              );
            })
          )}
        </div>

        {/* 底部固定操作栏 */}
        <div className="border-t border-zinc-200/80 bg-[#F9F9F8] px-5 py-3 flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-2">
            {!confirmClearAll ? (
              <button
                type="button"
                disabled={saving || clearingAll || loading}
                onClick={() => setConfirmClearAll(true)}
                className="inline-flex items-center gap-1.5 rounded-xl border border-rose-200 bg-white px-3 py-2 text-xs font-medium text-rose-700 hover:bg-rose-50 disabled:opacity-50"
              >
                <Trash2 className="h-3.5 w-3.5" />
                <span>清空全部密钥</span>
              </button>
            ) : (
              <div className="inline-flex items-center gap-1.5 rounded-xl border border-rose-300 bg-rose-50 px-2.5 py-1.5 text-xs">
                <span className="text-rose-900 font-medium">确认清空 4 项 API 密钥？</span>
                <button
                  type="button"
                  disabled={clearingAll}
                  onClick={handleClearAllSecrets}
                  className="rounded-lg bg-rose-600 px-2.5 py-1 font-medium text-white hover:bg-rose-700"
                >
                  {clearingAll ? "清空中..." : "确认"}
                </button>
                <button
                  type="button"
                  onClick={() => setConfirmClearAll(false)}
                  className="rounded-lg border border-zinc-200 bg-white px-2 py-1 text-zinc-700 hover:bg-zinc-50"
                >
                  取消
                </button>
              </div>
            )}

            <button
              type="button"
              disabled={testing || saving || loading}
              onClick={handleTestConnectivity}
              className="inline-flex items-center gap-1.5 rounded-xl border border-zinc-300 bg-white px-3 py-2 text-xs font-medium text-zinc-800 hover:bg-zinc-50 disabled:opacity-50"
            >
              {testing ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin text-blue-600" />
              ) : (
                <Activity className="h-3.5 w-3.5 text-blue-600" />
              )}
              <span>{testing ? "探测中..." : "测试接口连通性"}</span>
            </button>
          </div>

          <div className="flex items-center gap-2">
            <button
              type="button"
              disabled={saving || clearingAll}
              onClick={onClose}
              className="rounded-xl border border-zinc-200 bg-white px-3.5 py-2 text-xs font-medium text-zinc-700 hover:bg-zinc-50"
            >
              关闭
            </button>
            <button
              type="button"
              disabled={saving || clearingAll || loading}
              onClick={handleSave}
              className="inline-flex items-center gap-1.5 rounded-xl bg-blue-600 px-4 py-2 text-xs font-medium text-white hover:bg-blue-700 disabled:opacity-50"
            >
              {saving ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <Save className="h-3.5 w-3.5" />
              )}
              <span>{saving ? "保存并重载中..." : "保存并热生效"}</span>
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
