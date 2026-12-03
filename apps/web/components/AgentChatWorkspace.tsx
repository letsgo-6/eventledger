"use client";

import React, { useEffect, useRef, useState } from "react";
import Link from "next/link";
import {
  AlertTriangle,
  ArrowRight,
  ArrowUp,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  ExternalLink,
  Eye,
  FileSearch,
  FolderOpen,
  GitMerge,
  Globe,
  Loader2,
  Newspaper,
  Plus,
  PlusCircle,
  Scale,
  Settings,
  ShieldAlert,
  TrendingUp,
  X,
} from "lucide-react";
import { AGENT_PROJECTS, ARCHIVE_STATS, CURATED_EVENT_IDS, IS_SYNTHETIC_DEMO } from "@/lib/curated";
import { BrandLogo } from "./BrandLogo";
import { EvidenceTierBadge, type EvidenceTier } from "./EvidenceTierBadge";
import { StateBadge, type EventState } from "./StateBadge";
import { SpanViewer } from "./SpanViewer";

interface SpanCardData {
  label: string;
  event_id: string;
  event_title: string;
  state: EventState;
  claim_id: string;
  quote: string;
  evidence_tier: EvidenceTier;
  polarity: string;
  doc_title: string;
  publisher: string;
  source_channel: string;
  content_text: string;
  title_only: boolean;
  is_excerpt: boolean;
  span_start: number;
  span_end: number;
}

interface AnalyzedClaim {
  claim_id: string;
  subject: string;
  action_code: string;
  object_text: string;
  quote: string;
  span_start: number;
  span_end: number;
  claim_type: string;
  polarity: string;
  evidence_tier: EvidenceTier;
  confidence: number;
  amount_raw: string | null;
  amount_scope: string | null;
  source_text_for_span: string;
}

interface CandidateEventMatch {
  event_id: string;
  title: string;
  current_state: EventState;
  current_tier: EvidenceTier;
  current_version_no: number;
  same_event: boolean;
  confidence: number;
  reason: string;
  differing_aspects: string[];
  projected_state: EventState;
  triggers_version_flip: boolean;
}

interface AnalyzeResultData {
  run_id: string;
  title_only: boolean;
  entity: {
    entity_id: string;
    canonical_name: string;
    thscode: string;
  } | null;
  ambiguous_mention: {
    raw_mention: string;
    candidates: string[];
    reason: string;
  } | null;
  solo_projected_state: EventState;
  solo_projected_tier: EvidenceTier;
  claims: AnalyzedClaim[];
  candidate_events: CandidateEventMatch[];
  committed_event_id: string | null;
}

interface LiveIfindItem {
  item_id: string;
  source_channel: "ifind_notice" | "ifind_news";
  publisher: string;
  title: string;
  content_text: string;
  url: string;
  disclose_time: string | null;
  evidence_tier: EvidenceTier;
  quote: string;
  span_start: number;
  span_end: number;
  thscode: string | null;
  company_name: string;
}

interface MarketSnapshot {
  status: string;
  thscode: string | null;
  company_name?: string | null;
  latest_date: string | null;
  latest_close: number | null;
  window_return_pct: number | null;
  bars_count: number;
  disclaimer: string;
  error?: string | null;
}

interface AgentChatPayload {
  ok: boolean;
  route?: "chat" | "event_agent";
  kind: "chat" | "briefing" | "qa" | "live_analyze" | "ambiguity_guard" | "live_search";
  scope_label: string;
  steps: string[];
  answer: string;
  key_points: string[];
  citations: Array<{ label: string; event_id: string; claim_id: string }>;
  span_cards: SpanCardData[];
  live_items?: LiveIfindItem[];
  market_snapshot?: MarketSnapshot | null;
  uncertainties: string[];
  followups: string[];
  analyze_result: AnalyzeResultData | null;
  degraded: boolean;
  degraded_reason: string | null;
  model: string;
  from_cache: boolean;
  latency_ms: number;
}

interface LiveStepItem {
  id: string;
  title: string;
  status: "pending" | "in_progress" | "done";
  detail?: string;
  observation?: string;
}

interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  text: string;
  route?: "chat" | "event_agent";
  scopeLabel?: string;
  liveSteps?: LiveStepItem[];
  streaming?: boolean;
  data?: AgentChatPayload;
  committedEventId?: string | null;
  error?: string;
}

interface StoredChatSession {
  id: string;
  title: string;
  updatedAt: number;
  projectId: string;
  messages: ChatMessage[];
}

const STORAGE_KEY = "el_recent_chats_v1";

interface PresetWorkflow {
  id: string;
  label: string;
  prompt: string;
  Icon: React.ComponentType<{ className?: string }>;
  mode?: "auto" | "chat" | "qa" | "analyze" | "live";
}

const PRESET_WORKFLOWS: PresetWorkflow[] = [
  {
    id: "daily_briefing",
    label: "生成今日投研异动简报",
    prompt: "生成今日投研异动简报，重点梳理多版本翻转与争议事件",
    Icon: Newspaper,
  },
  {
    id: "rumor_vs_official",
    label: IS_SYNTHETIC_DEMO ? "循光微栈（虚构）订单传闻复盘" : "复盘谣言 vs 官宣：光迅科技澄清证据链",
    prompt: IS_SYNTHETIC_DEMO
      ? "请复盘循光微栈订单传闻与澄清的证据链"
      : "请复盘光迅科技传闻与官方澄清的证据链冲突与级别变化",
    Icon: Scale,
  },
  {
    id: "live_external_ifind",
    label: "实时查库外公司：拉取贵州茅台最新公告与扶摇行情",
    prompt: "帮我查一下贵州茅台 600519 最近的公告、资讯与扶摇行情",
    Icon: Globe,
    mode: "live",
  },
  {
    id: "live_rumor_check",
    label: "实时研判新传闻：检测是否触发状态翻转",
    prompt:
      "行云科技澄清“高端算力板卡被海关扣留”传闻：目前生产经营与进出口通关正常。针对近日部分自媒体传播公司核心算力板卡在华南口岸被海关滞留的消息，公司郑重声明：截至本公告日，公司所有在途原材料及算力板卡产品均正常报关放行，未发生任何算力设备被海关扣留情形。相关传闻与事实严重不符，当前产能利用率维持在88%以上。",
    Icon: FileSearch,
    mode: "analyze",
  },
  {
    id: "ambiguity_guard",
    label: "多实体歧义拦截：测试「曙光」简称消歧",
    prompt: "测试“曙光”多实体简称歧义拦截与防误并表保护",
    Icon: ShieldAlert,
  },
];

const QUICK_SAMPLE_TEXTS = [
  {
    label: "贴入：算力传闻官方澄清原文",
    text: "针对近日部分自媒体传播公司核心算力板卡在华南口岸被海关滞留的消息，公司郑重声明：截至本公告日，公司所有在途原材料及算力板卡产品均正常报关放行，未发生任何算力设备被海关扣留情形。相关传闻与事实严重不符，当前产能利用率维持在88%以上。",
    mode: "analyze" as const,
  },
  {
    label: "贴入：交易所年报问询函量化回复",
    text: "公司回复交易所问询函显示，报告期内高速铜连接及光模块互连产品实现营业收入18.40亿元，占通信互联板块收入比重提升至26.5%。相关核心客户认证已于2025年第一季度完成并进入批量交付阶段，以上数据经审计机构复核。",
    mode: "analyze" as const,
  },
];

function FourDotSpinner() {
  return (
    <span className="inline-grid grid-cols-2 gap-[2px] w-3.5 h-3.5 p-[1px] shrink-0">
      <span className="rounded-full bg-blue-600 animate-pulse" />
      <span className="rounded-full bg-zinc-400 animate-pulse" />
      <span className="rounded-full bg-zinc-400 animate-pulse" />
      <span className="rounded-full bg-zinc-900 animate-pulse" />
    </span>
  );
}

function saveSessionToStorage(sessionObj: StoredChatSession) {
  if (typeof window === "undefined") return;
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    const list: StoredChatSession[] = raw ? JSON.parse(raw) : [];
    const cleanMessages = sessionObj.messages.map((m) => ({
      ...m,
      streaming: false,
    }));
    const nextItem: StoredChatSession = { ...sessionObj, messages: cleanMessages };
    const merged = [
      nextItem,
      ...(Array.isArray(list) ? list.filter((x) => x.id !== sessionObj.id) : []),
    ].slice(0, 15);
    window.localStorage.setItem(STORAGE_KEY, JSON.stringify(merged));
    window.dispatchEvent(
      new CustomEvent("el-chats-updated", { detail: { activeId: sessionObj.id } })
    );
  } catch {
    // ignore quota errors
  }
}

function loadSessionFromStorage(chatId: string): StoredChatSession | null {
  if (typeof window === "undefined") return null;
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    if (!raw) return null;
    const list = JSON.parse(raw);
    if (!Array.isArray(list)) return null;
    return list.find((x: StoredChatSession) => x.id === chatId) ?? null;
  } catch {
    return null;
  }
}

export function AgentChatWorkspace({ publicDemo }: { publicDemo: boolean }) {
  const workflows = publicDemo
    ? PRESET_WORKFLOWS.filter(({ id }) => id === "daily_briefing" || id === "rumor_vs_official")
    : PRESET_WORKFLOWS;
  const [chatId, setChatId] = useState<string>(() => `chat_${Date.now()}`);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [input, setInput] = useState("");
  const [projectId, setProjectId] = useState("all");
  const [mode, setMode] = useState<"auto" | "chat" | "qa" | "analyze" | "live">("auto");
  const [sending, setSending] = useState(false);
  const [committingMsgId, setCommittingMsgId] = useState<string | null>(null);
  const [importingItemKey, setImportingItemKey] = useState<string | null>(null);
  const [importedItemMap, setImportedItemMap] = useState<Record<string, string>>({});
  const [showInsertMenu, setShowInsertMenu] = useState(false);
  const [collapsedSteps, setCollapsedSteps] = useState<Record<string, boolean>>({});
  const [activeSpan, setActiveSpan] = useState<SpanCardData | null>(null);

  const scrollEndRef = useRef<HTMLDivElement | null>(null);
  const drawerScrollRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    drawerScrollRef.current?.scrollTo({ top: 0 });
  }, [activeSpan?.claim_id]);

  // 监听新对话与历史对话切换事件
  useEffect(() => {
    const onNewChat = () => {
      setChatId(`chat_${Date.now()}`);
      setMessages([]);
      setInput("");
      setActiveSpan(null);
      setShowInsertMenu(false);
      setMode("auto");
    };
    const onSelectChat = (ev: Event) => {
      const targetId = (ev as CustomEvent<{ id?: string }>).detail?.id;
      if (!targetId) return;
      const found = loadSessionFromStorage(targetId);
      if (found) {
        setChatId(found.id);
        setProjectId(found.projectId || "all");
        setMessages(found.messages || []);
        setActiveSpan(null);
      }
    };
    window.addEventListener("el-new-chat", onNewChat);
    window.addEventListener("el-select-chat", onSelectChat);

    // 处理从子页面点击 Recents 跳回 / 的会话恢复
    const pendingId = window.sessionStorage.getItem("el_pending_chat_id");
    if (pendingId) {
      window.sessionStorage.removeItem("el_pending_chat_id");
      const found = loadSessionFromStorage(pendingId);
      if (found) {
        setChatId(found.id);
        setProjectId(found.projectId || "all");
        setMessages(found.messages || []);
      }
    }

    return () => {
      window.removeEventListener("el-new-chat", onNewChat);
      window.removeEventListener("el-select-chat", onSelectChat);
    };
  }, []);

  // 非阻塞预热全站核心 20 档案及详情页缓存
  useEffect(() => {
    fetch("/api/health").catch(() => {});
  }, []);

  useEffect(() => {
    scrollEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, sending]);

  // 当会话结束生成时自动存入本地最近对话 Recents
  useEffect(() => {
    if (sending || messages.length === 0) return;
    const firstUser = messages.find((m) => m.role === "user");
    if (!firstUser) return;
    saveSessionToStorage({
      id: chatId,
      title: firstUser.text.slice(0, 22),
      updatedAt: Date.now(),
      projectId,
      messages,
    });
  }, [sending, messages, chatId, projectId]);

  const sendMessage = async (opts?: {
    text?: string;
    workflowId?: string;
    overrideMode?: "auto" | "chat" | "qa" | "analyze" | "live";
    displayLabel?: string;
  }) => {
    const rawText = (opts?.text ?? input).trim();
    if (!rawText && !opts?.workflowId) return;
    if (sending) return;

    const historyPayload = messages
      .slice(-12)
      .filter((m) => m.text.trim().length > 0)
      .map((m) => ({ role: m.role, content: m.text }));

    const userMsgId = `u_${Date.now()}`;
    const assistantId = `a_${Date.now() + 1}`;
    const displayText = opts?.displayLabel || rawText;

    setMessages((prev) => [
      ...prev,
      { id: userMsgId, role: "user", text: displayText },
      {
        id: assistantId,
        role: "assistant",
        text: "",
        streaming: true,
        liveSteps: [],
      },
    ]);
    if (!opts?.text) setInput("");
    setShowInsertMenu(false);
    setSending(true);

    try {
      const selectedProj = AGENT_PROJECTS.find((p) => p.id === projectId);
      const resp = await fetch("/api/agent/chat/stream", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          message: rawText,
          project_id: projectId,
          thscode: selectedProj?.thscode ?? null,
          mode: opts?.overrideMode ?? mode,
          workflow_id: opts?.workflowId ?? null,
          history: historyPayload,
          use_llm: true,
        }),
      });

      if (!resp.ok || !resp.body) {
        const errTxt = await resp.text().catch(() => `请求失败 (${resp.status})`);
        setMessages((prev) =>
          prev.map((m) =>
            m.id === assistantId
              ? { ...m, streaming: false, error: errTxt || `请求失败 (${resp.status})` }
              : m
          )
        );
        return;
      }

      const reader = resp.body.getReader();
      const decoder = new TextDecoder("utf-8");
      let buffer = "";

      const handleEvent = (eventName: string, dataRaw: string) => {
        let payload: Record<string, unknown>;
        try {
          payload = JSON.parse(dataRaw);
        } catch {
          return;
        }

        if (eventName === "route") {
          const rType = payload.route === "chat" ? "chat" : "event_agent";
          const steps = Array.isArray(payload.steps)
            ? (payload.steps as LiveStepItem[])
            : [];
          const scopeLbl =
            typeof payload.scope_label === "string" ? payload.scope_label : "";
          setMessages((prev) =>
            prev.map((m) =>
              m.id === assistantId
                ? { ...m, route: rType, scopeLabel: scopeLbl, liveSteps: steps }
                : m
            )
          );
          return;
        }

        if (eventName === "step") {
          const sid = String(payload.id || "");
          const st = payload.status as LiveStepItem["status"];
          const detail =
            typeof payload.detail === "string" ? payload.detail : undefined;
          const observation =
            typeof payload.observation === "string" ? payload.observation : undefined;
          setMessages((prev) =>
            prev.map((m) => {
              if (m.id !== assistantId) return m;
              const nextSteps = (m.liveSteps ?? []).map((s) =>
                s.id === sid
                  ? {
                      ...s,
                      status: st,
                      detail: detail ?? s.detail,
                      observation: observation ?? s.observation,
                    }
                  : s
              );
              return { ...m, liveSteps: nextSteps };
            })
          );
          return;
        }

        if (eventName === "delta") {
          const chunk = typeof payload.text === "string" ? payload.text : "";
          if (!chunk) return;
          setMessages((prev) =>
            prev.map((m) =>
              m.id === assistantId ? { ...m, text: m.text + chunk } : m
            )
          );
          return;
        }

        if (eventName === "replace") {
          const rep = typeof payload.text === "string" ? payload.text : "";
          setMessages((prev) =>
            prev.map((m) => (m.id === assistantId ? { ...m, text: rep } : m))
          );
          return;
        }

        if (eventName === "result") {
          const finalData = payload as unknown as AgentChatPayload;
          setMessages((prev) =>
            prev.map((m) =>
              m.id === assistantId
                ? {
                    ...m,
                    text: finalData.answer || m.text,
                    data: finalData,
                    route: finalData.route ?? m.route,
                    streaming: false,
                  }
                : m
            )
          );
          if (finalData.span_cards && finalData.span_cards.length > 0) {
            setActiveSpan(finalData.span_cards[0]);
          }
          return;
        }

        if (eventName === "error") {
          const msg =
            typeof payload.message === "string" ? payload.message : "执行异常";
          setMessages((prev) =>
            prev.map((m) =>
              m.id === assistantId ? { ...m, streaming: false, error: msg } : m
            )
          );
          return;
        }

        if (eventName === "done") {
          setMessages((prev) =>
            prev.map((m) =>
              m.id === assistantId ? { ...m, streaming: false } : m
            )
          );
        }
      };

      while (true) {
        const { value, done } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        buffer = buffer.replace(/\r\n/g, "\n");
        const frames = buffer.split("\n\n");
        buffer = frames.pop() ?? "";
        for (const frame of frames) {
          if (!frame.trim()) continue;
          let evName = "message";
          const dataLines: string[] = [];
          for (const line of frame.split("\n")) {
            if (line.startsWith("event:")) {
              evName = line.slice(6).trim();
            } else if (line.startsWith("data:")) {
              dataLines.push(line.slice(5).trim());
            }
          }
          if (dataLines.length > 0) {
            handleEvent(evName, dataLines.join("\n"));
          }
        }
      }
    } catch (err) {
      setMessages((prev) =>
        prev.map((m) =>
          m.id === assistantId
            ? {
                ...m,
                streaming: false,
                error: err instanceof Error ? err.message : "流式连接异常",
              }
            : m
        )
      );
    } finally {
      setMessages((prev) =>
        prev.map((m) =>
          m.id === assistantId ? { ...m, streaming: false } : m
        )
      );
      setSending(false);
    }
  };

  const commitAnalyzeFromChat = async (
    msgId: string,
    rawTitle: string,
    rawContent: string,
    thscode: string | undefined,
    targetEventId?: string,
    forceNew?: boolean,
    companyName?: string
  ) => {
    setCommittingMsgId(msgId);
    try {
      const resp = await fetch("/api/ai/analyze", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          title: rawTitle,
          content_text: rawContent,
          thscode: thscode || undefined,
          company_name: companyName || undefined,
          source_channel: "ifind_qa",
          publisher: "Agent 工作台核验录入",
          commit: true,
          target_event_id: forceNew ? undefined : targetEventId || undefined,
          force_new_event: Boolean(forceNew),
          use_llm: true,
        }),
      });
      const data = await resp.json();
      if (resp.ok && data.ok && data.committed_event_id) {
        setMessages((prev) =>
          prev.map((m) =>
            m.id === msgId
              ? { ...m, committedEventId: String(data.committed_event_id) }
              : m
          )
        );
      }
    } finally {
      setCommittingMsgId(null);
    }
  };

  const commitLiveItemFromChat = async (item: LiveIfindItem) => {
    setImportingItemKey(item.item_id);
    try {
      const resp = await fetch("/api/ai/analyze", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          title: item.title,
          content_text: item.content_text,
          thscode: item.thscode || undefined,
          company_name: item.company_name || undefined,
          source_channel: item.source_channel,
          publisher: item.publisher,
          url: item.url || "",
          disclose_time: item.disclose_time || undefined,
          commit: true,
          force_new_event: true,
          use_llm: true,
        }),
      });
      const data = await resp.json();
      if (resp.ok && data.ok && data.committed_event_id) {
        setImportedItemMap((prev) => ({
          ...prev,
          [item.item_id]: String(data.committed_event_id),
        }));
      }
    } finally {
      setImportingItemKey(null);
    }
  };

  const openLiveItemSpan = (item: LiveIfindItem) => {
    setActiveSpan({
      label: `[${item.evidence_tier}] ${item.title.slice(0, 28)}`,
      event_id: "",
      event_title: item.title,
      state: "pending",
      claim_id: item.item_id,
      quote: item.quote,
      evidence_tier: item.evidence_tier,
      polarity: "neutral",
      doc_title: item.title,
      publisher: item.publisher,
      source_channel: item.source_channel,
      content_text: item.content_text,
      title_only: !item.content_text.trim(),
      is_excerpt: true,
      span_start: item.span_start,
      span_end: item.span_end,
    });
  };

  const openClaimSpan = (c: AnalyzedClaim, docTitle: string) => {
    setActiveSpan({
      label: `${c.subject} · ${c.action_code}`,
      event_id: "",
      event_title: docTitle,
      state: "pending",
      claim_id: c.claim_id,
      quote: c.quote,
      evidence_tier: c.evidence_tier,
      polarity: c.polarity,
      doc_title: docTitle,
      publisher: "实时研判输入",
      source_channel: "live",
      content_text: c.source_text_for_span,
      title_only: false,
      is_excerpt: false,
      span_start: c.span_start,
      span_end: c.span_end,
    });
  };

  const renderComposerCard = (compact: boolean) => (
    <div className={compact ? "w-full max-w-3xl mx-auto" : "w-full max-w-[660px] mx-auto"}>
      <div className="relative rounded-[22px] border border-zinc-200 bg-white shadow-[0_2px_14px_rgba(0,0,0,0.05)] transition-shadow focus-within:border-zinc-300 focus-within:shadow-[0_4px_20px_rgba(0,0,0,0.07)]">
        {!publicDemo && showInsertMenu && (
          <div className="absolute bottom-full left-0 mb-2 w-72 rounded-xl border border-zinc-200 bg-white p-1.5 shadow-lg z-20">
            <div className="px-2.5 py-1 text-[11px] font-medium text-zinc-400">
              快捷插入示例情报
            </div>
            {QUICK_SAMPLE_TEXTS.map((s) => (
              <button
                key={s.label}
                type="button"
                onClick={() => {
                  setInput(s.text);
                  setMode(s.mode);
                  setShowInsertMenu(false);
                }}
                className="w-full rounded-lg px-2.5 py-1.5 text-left text-xs text-zinc-700 hover:bg-zinc-100"
              >
                {s.label}
              </button>
            ))}
          </div>
        )}

        <textarea
          rows={compact ? 2 : 3}
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey) {
              e.preventDefault();
              sendMessage();
            }
          }}
          placeholder={publicDemo ? "输入问题，核验公开演示档案" : "自由提问聊知识，或输入公司名 / 粘贴公告原文启动事件核验..."}
          className="w-full resize-none bg-transparent px-4 pt-3.5 pb-2 text-sm text-zinc-900 placeholder:text-zinc-400 focus:outline-none"
        />

        <div className="flex items-center justify-between gap-2 px-3 pb-2.5">
          {!publicDemo && (
            <button
              type="button"
              onClick={() => setShowInsertMenu((v) => !v)}
              title="插入示例原文"
              className="inline-flex h-8 w-8 items-center justify-center rounded-lg text-zinc-500 hover:bg-zinc-100 hover:text-zinc-900 transition-colors"
            >
              <Plus className="h-4 w-4" />
            </button>
          )}

          <div className="ml-auto flex items-center gap-2">
            {!publicDemo && (
              <select
                value={mode}
                onChange={(e) =>
                  setMode(
                    e.target.value as "auto" | "chat" | "qa" | "analyze" | "live"
                  )
                }
                className="rounded-lg bg-transparent px-2 py-1 text-xs font-medium text-zinc-500 hover:bg-zinc-100 hover:text-zinc-900 focus:outline-none cursor-pointer"
              >
                <option value="auto">智能路由</option>
                <option value="chat">自由聊天</option>
                <option value="qa">证据问答</option>
                <option value="live">实时查资讯 (iFinD)</option>
                <option value="analyze">新情报研判</option>
              </select>
            )}

            <button
              type="button"
              disabled={sending || !input.trim()}
              onClick={() => sendMessage()}
              className={`inline-flex h-8 w-8 items-center justify-center rounded-lg transition-colors ${
                input.trim()
                  ? "bg-zinc-900 text-white hover:bg-zinc-800"
                  : "bg-zinc-100 text-zinc-400"
              } disabled:opacity-50`}
              aria-label="发送"
            >
              {sending ? (
                <Loader2 className="h-4 w-4 animate-spin" />
              ) : (
                <ArrowUp className="h-4 w-4" />
              )}
            </button>
          </div>
        </div>
      </div>

      {/* 对标 Claude 截图下方的 Project 附条 */}
      {!compact && (
        <div className="mx-3.5 flex items-center justify-between gap-2 rounded-b-xl border border-t-0 border-zinc-200/80 bg-zinc-50/90 px-3.5 py-2 text-xs text-zinc-600">
          <div className="flex items-center gap-2 min-w-0">
            <FolderOpen className="h-3.5 w-3.5 text-zinc-400 shrink-0" />
            <select
              value={projectId}
              onChange={(e) => setProjectId(e.target.value)}
              className="bg-transparent font-medium text-zinc-700 focus:outline-none cursor-pointer truncate"
            >
              {AGENT_PROJECTS.map((proj) => (
                <option key={proj.id} value={proj.id}>
                  {proj.label}
                </option>
              ))}
            </select>
          </div>
          <Link
            href="/events"
            className="inline-flex items-center gap-1 rounded-md border border-zinc-200 bg-white px-2 py-0.5 text-[11px] font-medium text-zinc-700 hover:border-blue-300 hover:text-blue-700 transition-colors shrink-0"
          >
            <span>核心档案 ({CURATED_EVENT_IDS.length})</span>
            <ArrowRight className="h-3 w-3" />
          </Link>
        </div>
      )}
    </div>
  );

  const isEmpty = messages.length === 0;

  return (
    <div className="flex-1 flex min-h-[calc(100vh-3rem)] md:min-h-screen bg-white relative">
      {/* 左侧主对话画布 */}
      <div className="flex-1 flex flex-col min-w-0">
        {isEmpty ? (
          <div className="flex-1 flex flex-col items-center justify-center px-4 py-12">
            <div className="w-full max-w-[660px] space-y-8">
              <div className="flex items-center justify-center gap-3">
                <BrandLogo size={32} />
                <h1 className="text-2xl sm:text-[28px] font-semibold tracking-tight text-zinc-900">
                  今天想核验哪条情报？
                </h1>
              </div>

              {renderComposerCard(false)}

              {/* 对标 Claude 截图的极简无外框预置工作流列表 */}
              <div className="space-y-1 px-1">
                <div className="px-2 pb-1 text-xs font-medium text-zinc-400">
                  为你推荐
                </div>
                <div className="space-y-0.5">
                  {workflows.map(({ id, label, prompt, Icon, mode: wfMode }) => (
                    <button
                      key={id}
                      type="button"
                      disabled={sending}
                      onClick={() =>
                        sendMessage({
                          text: prompt,
                          workflowId: id,
                          overrideMode:
                            wfMode ??
                            (id === "live_rumor_check" ? "analyze" : "auto"),
                          displayLabel: label,
                        })
                      }
                      className="w-full flex items-center justify-between gap-3 rounded-xl px-3 py-2.5 text-left text-[13px] text-zinc-700 hover:bg-zinc-100/80 hover:text-zinc-950 transition-colors"
                    >
                      <span className="flex items-center gap-3 min-w-0">
                        <Icon className="h-4 w-4 text-zinc-400 shrink-0" />
                        <span className="truncate">{label}</span>
                      </span>
                      <ArrowRight className="h-3.5 w-3.5 text-zinc-300 shrink-0" />
                    </button>
                  ))}
                  {publicDemo && (
                    <>
                      <Link href="/audit#disambiguation" className="flex items-center gap-3 rounded-xl px-3 py-2.5 text-[13px] text-zinc-700 hover:bg-zinc-100/80">
                        <ShieldAlert className="h-4 w-4 shrink-0 text-zinc-400" />
                        <span className="flex-1">处理「云岫」简称歧义</span>
                        <ArrowRight className="h-3.5 w-3.5 shrink-0 text-zinc-300" />
                      </Link>
                      <Link href="/settings" className="flex items-center gap-3 rounded-xl px-3 py-2.5 text-[13px] text-zinc-700 hover:bg-zinc-100/80">
                        <Settings className="h-4 w-4 shrink-0 text-zinc-400" />
                        <span className="flex-1">体验系统设置</span>
                        <ArrowRight className="h-3.5 w-3.5 shrink-0 text-zinc-300" />
                      </Link>
                    </>
                  )}
                </div>
              </div>

              <div className="text-center text-[11px] text-zinc-400">
                {IS_SYNTHETIC_DEMO
                  ? `虚构演示样本 · ${CURATED_EVENT_IDS.length} 个核心档案`
                  : `普通话题直连 DeepSeek · 涉标的与公告自动分步流式核验（精选 ${CURATED_EVENT_IDS.length} 核心档案 / 离线归档 ${ARCHIVE_STATS.rawDocs} 文档）`}
              </div>
            </div>
          </div>
        ) : (
          <>
            {/* 极简顶部上下文栏 */}
            <div className="sticky top-0 z-20 border-b border-zinc-100 bg-white/95 backdrop-blur px-4 sm:px-6 h-12 flex items-center justify-between gap-3">
              <div className="flex items-center gap-2 text-xs text-zinc-600 min-w-0">
                <BrandLogo size={18} className="shrink-0" />
                <span className="font-medium text-zinc-800 truncate">
                  {AGENT_PROJECTS.find((p) => p.id === projectId)?.label ?? "全部核心档案"}
                </span>
              </div>
              <select
                value={projectId}
                onChange={(e) => setProjectId(e.target.value)}
                className="rounded-lg border border-zinc-200 bg-white px-2.5 py-1 text-xs text-zinc-700 focus:outline-none"
              >
                {AGENT_PROJECTS.map((proj) => (
                  <option key={proj.id} value={proj.id}>
                    {proj.label}
                  </option>
                ))}
              </select>
            </div>

            {/* 对标 Claude 的纯白无框自然对话流 */}
            <div className="flex-1 px-4 sm:px-6 py-6">
              <div className="max-w-3xl mx-auto space-y-6">
                {messages.map((m) =>
                  m.role === "user" ? (
                    <div key={m.id} className="flex justify-end">
                      <div className="max-w-[82%] rounded-2xl bg-zinc-100 px-4 py-2.5 text-sm text-zinc-900 leading-relaxed whitespace-pre-wrap">
                        {m.text}
                      </div>
                    </div>
                  ) : (
                    <div key={m.id} className="space-y-3">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex items-center gap-2">
                          <BrandLogo size={16} />
                          <span className="text-xs font-semibold text-zinc-800">
                            {m.route === "chat" ? "DeepSeek 对话" : "EventLedger Agent"}
                          </span>
                          {m.data && (
                            <span className="rounded-md bg-zinc-100 px-1.5 py-0.5 text-[10px] text-zinc-500 tabular-nums">
                              {m.data.model} · {m.data.latency_ms}ms
                            </span>
                          )}
                        </div>
                        {m.data?.degraded && (
                          <span className="inline-flex items-center gap-1 rounded-full bg-amber-50 border border-amber-200 px-2 py-0.5 text-[10px] text-amber-800">
                            <AlertTriangle className="h-3 w-3" />
                            安全规则兜底
                          </span>
                        )}
                      </div>

                      {m.error && (
                        <div className="rounded-xl border border-rose-200 bg-rose-50 px-3.5 py-2.5 text-xs text-rose-800">
                          {m.error}
                        </div>
                      )}

                      {/* 真实思考步骤 + 中间观察进度卡 */}
                      {m.route === "event_agent" &&
                        m.liveSteps &&
                        m.liveSteps.length > 0 && (
                          <div className="rounded-xl border border-zinc-200/80 bg-[#F9F9F8] px-3.5 py-2.5 space-y-2">
                            <div className="flex items-center justify-between text-[11px] text-zinc-400">
                              <span>
                                {m.streaming
                                  ? "思考与检索步骤（实时推进）"
                                  : `已完成 ${m.liveSteps.length} 步核验`}
                              </span>
                              {!m.streaming && (
                                <button
                                  type="button"
                                  onClick={() =>
                                    setCollapsedSteps((prev) => ({
                                      ...prev,
                                      [m.id]: !prev[m.id],
                                    }))
                                  }
                                  className="inline-flex items-center gap-1 rounded-md border border-zinc-200 bg-white px-2 py-0.5 text-[11px] font-medium text-zinc-600 hover:bg-zinc-100"
                                >
                                  <span>{collapsedSteps[m.id] ? "展开步骤" : "收起"}</span>
                                  {collapsedSteps[m.id] ? (
                                    <ChevronDown className="h-3 w-3" />
                                  ) : (
                                    <ChevronUp className="h-3 w-3" />
                                  )}
                                </button>
                              )}
                            </div>

                            {!collapsedSteps[m.id] && (
                              <div className="space-y-2 pt-0.5">
                                {m.liveSteps.map((st) => (
                                  <div key={st.id} className="space-y-0.5">
                                    <div className="flex items-center justify-between gap-2 text-xs">
                                      <div className="flex items-center gap-2 min-w-0">
                                        {st.status === "done" ? (
                                          <CheckCircle2 className="h-3.5 w-3.5 text-zinc-400 shrink-0" />
                                        ) : st.status === "in_progress" ? (
                                          <FourDotSpinner />
                                        ) : (
                                          <span className="inline-block h-3 w-3 rounded-full border border-zinc-300 mx-[1px] shrink-0" />
                                        )}
                                        <span
                                          className={
                                            st.status === "in_progress"
                                              ? "font-medium text-zinc-900"
                                              : st.status === "done"
                                                ? "text-zinc-500"
                                                : "text-zinc-400"
                                          }
                                        >
                                          {st.title}
                                        </span>
                                      </div>
                                      {st.detail && (
                                        <span className="rounded bg-white border border-zinc-200/80 px-1.5 py-0.2 text-[10px] text-zinc-500 shrink-0 tabular-nums">
                                          {st.detail}
                                        </span>
                                      )}
                                    </div>
                                    {st.observation && (
                                      <div className="pl-5 text-[11px] text-zinc-500 leading-relaxed">
                                        {st.observation}
                                      </div>
                                    )}
                                  </div>
                                ))}
                              </div>
                            )}
                          </div>
                        )}

                      {/* 纯白画布上的自然排版回答正文 */}
                      {(m.text || m.streaming) && (
                        <div className="text-[14.5px] leading-7 text-zinc-800 whitespace-pre-wrap">
                          {m.text || (
                            <span className="text-xs text-zinc-400">
                              {m.route === "chat"
                                ? "正在连接 DeepSeek..."
                                : "正在执行核验推理..."}
                            </span>
                          )}
                          {m.streaming && m.text && (
                            <span className="inline-block w-1.5 h-4 ml-0.5 align-middle bg-zinc-900 animate-pulse" />
                          )}
                        </div>
                      )}

                      {m.data && (
                        <>
                          {m.data.key_points.length > 0 && (
                            <ul className="space-y-1.5 rounded-xl border border-zinc-200/80 bg-[#F9F9F8] p-3.5 text-xs text-zinc-700">
                              {m.data.key_points.map((pt, i) => (
                                <li key={i} className="flex items-start gap-2">
                                  <span className="mt-1.5 h-1.5 w-1.5 rounded-full bg-blue-600 shrink-0" />
                                  <span>{pt}</span>
                                </li>
                              ))}
                            </ul>
                          )}

                          {/* 显性化可点击原文引用实体按钮 */}
                          {m.data.span_cards.length > 0 && (
                            <div className="space-y-2 pt-1">
                              <div className="text-[11px] font-medium text-zinc-500">
                                原文证据核验（点击在右侧打开 Span 高亮）
                              </div>
                              <div className="flex flex-wrap gap-2">
                                {m.data.span_cards.map((card) => {
                                  const selected = activeSpan?.claim_id === card.claim_id;
                                  return (
                                    <button
                                      key={card.claim_id}
                                      type="button"
                                      onClick={() => setActiveSpan(card)}
                                      className={`inline-flex items-center gap-2 rounded-lg border px-3 py-1.5 text-left text-xs font-medium transition-colors ${
                                        selected
                                          ? "border-blue-600 bg-blue-600 text-white shadow-xs"
                                          : "border-blue-200 bg-blue-50/90 text-blue-700 hover:bg-blue-100 hover:border-blue-300"
                                      }`}
                                    >
                                      <Eye className="h-3.5 w-3.5 shrink-0" />
                                      <span className={selected ? "text-blue-100" : "text-blue-600"}>
                                        {card.evidence_tier}
                                      </span>
                                      <span className="truncate max-w-[230px]">
                                        {card.label}
                                      </span>
                                      <span className={`text-[11px] shrink-0 ${selected ? "text-white" : "text-blue-600"}`}>
                                        查看原文 →
                                      </span>
                                    </button>
                                  );
                                })}
                              </div>
                            </div>
                          )}

                          {/* 实时研判 / 歧义拦截结构化操作区 */}
                          {m.data.analyze_result && (
                            <div className="space-y-3 border-t border-zinc-100 pt-3">
                              {m.data.analyze_result.ambiguous_mention && (
                                <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-amber-300 bg-amber-50 px-3.5 py-2.5 text-xs text-amber-950">
                                  <div>
                                    <span className="font-semibold">歧义拦截：</span>
                                    「{m.data.analyze_result.ambiguous_mention.raw_mention}」候选主体{" "}
                                    {m.data.analyze_result.ambiguous_mention.candidates.join(" / ")}
                                  </div>
                                  <Link
                                    href="/audit"
                                    className="inline-flex items-center gap-1 rounded-lg border border-amber-300 bg-white px-2.5 py-1 font-medium text-amber-900 hover:bg-amber-100"
                                  >
                                    前往实体消歧 →
                                  </Link>
                                </div>
                              )}

                              {m.data.analyze_result.claims.length > 0 && (
                                <div className="space-y-2">
                                  <div className="text-[11px] font-medium text-zinc-500">
                                    抽取主张明细
                                  </div>
                                  <div className="space-y-1.5">
                                    {m.data.analyze_result.claims.map((c) => (
                                      <div
                                        key={c.claim_id}
                                        className="flex items-center justify-between gap-3 rounded-xl border border-zinc-200 bg-zinc-50/70 px-3 py-2 text-xs"
                                      >
                                        <span className="flex items-center gap-2 min-w-0">
                                          <EvidenceTierBadge tier={c.evidence_tier} compact />
                                          <span className="truncate text-zinc-800">
                                            {c.subject} · {c.quote}
                                          </span>
                                        </span>
                                        <button
                                          type="button"
                                          onClick={() => openClaimSpan(c, m.text.slice(0, 32))}
                                          className="inline-flex items-center gap-1 rounded-lg border border-blue-200 bg-blue-50 px-2.5 py-1 text-[11px] font-medium text-blue-700 hover:bg-blue-100 shrink-0"
                                        >
                                          <Eye className="h-3 w-3" />
                                          <span>查看原文</span>
                                        </button>
                                      </div>
                                    ))}
                                  </div>
                                </div>
                              )}

                              {m.data.analyze_result.candidate_events.length > 0 && (
                                <div className="space-y-2">
                                  <div className="text-[11px] font-medium text-zinc-500">
                                    历史相似事件归并对比
                                  </div>
                                  {m.data.analyze_result.candidate_events.slice(0, 2).map((cand) => (
                                    <div
                                      key={cand.event_id}
                                      className="rounded-xl border border-zinc-200 bg-white p-3.5 space-y-2"
                                    >
                                      <div className="flex flex-wrap items-center justify-between gap-2">
                                        <div className="flex items-center gap-2">
                                          <span
                                            className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-medium ${
                                              cand.same_event
                                                ? "bg-emerald-100 text-emerald-800"
                                                : "bg-zinc-100 text-zinc-600"
                                            }`}
                                          >
                                            <GitMerge className="h-3 w-3" />
                                            {cand.same_event ? "同一事件" : "独立事件"}
                                          </span>
                                          {cand.triggers_version_flip && (
                                            <span className="rounded-full bg-amber-100 px-2 py-0.5 text-[11px] font-medium text-amber-900">
                                              {cand.current_state} → {cand.projected_state}
                                            </span>
                                          )}
                                        </div>

                                        {!m.committedEventId &&
                                          cand.same_event &&
                                          !m.data?.analyze_result?.ambiguous_mention && (
                                            <button
                                              type="button"
                                              disabled={committingMsgId === m.id}
                                              onClick={() => {
                                                const srcTxt =
                                                  m.data?.analyze_result?.claims[0]
                                                    ?.source_text_for_span || m.text;
                                                commitAnalyzeFromChat(
                                                  m.id,
                                                  srcTxt.slice(0, 48),
                                                  srcTxt,
                                                  m.data?.analyze_result?.entity?.thscode,
                                                  cand.event_id
                                                );
                                              }}
                                              className="rounded-lg bg-zinc-900 px-3 py-1.5 text-xs font-medium text-white hover:bg-zinc-800 disabled:opacity-50"
                                            >
                                              {committingMsgId === m.id
                                                ? "写入中..."
                                                : "确认并入时间线"}
                                            </button>
                                          )}
                                      </div>

                                      <Link
                                        href={`/events/${cand.event_id}`}
                                        className="block text-xs font-semibold text-zinc-900 hover:text-blue-600"
                                      >
                                        {cand.title}
                                      </Link>
                                      <p className="text-[11px] text-zinc-600">
                                        {cand.reason}
                                      </p>
                                    </div>
                                  ))}
                                </div>
                              )}

                              {!m.committedEventId &&
                                m.data.analyze_result.claims.length > 0 &&
                                !m.data.analyze_result.ambiguous_mention && (
                                  <div className="flex flex-wrap items-center gap-2 pt-1">
                                    <button
                                      type="button"
                                      disabled={committingMsgId === m.id}
                                      onClick={() => {
                                        const srcTxt =
                                          m.data?.analyze_result?.claims[0]
                                            ?.source_text_for_span || m.text;
                                        commitAnalyzeFromChat(
                                          m.id,
                                          srcTxt.slice(0, 48),
                                          srcTxt,
                                          m.data?.analyze_result?.entity?.thscode,
                                          undefined,
                                          true,
                                          m.data?.analyze_result?.entity?.canonical_name
                                        );
                                      }}
                                      className="inline-flex items-center gap-1.5 rounded-xl bg-blue-600 px-3.5 py-2 text-xs font-medium text-white hover:bg-blue-700 disabled:opacity-50"
                                    >
                                      <PlusCircle className="h-3.5 w-3.5" />
                                      <span>
                                        {committingMsgId === m.id
                                          ? "建档写入中..."
                                          : "作为新事件导入核心档案库"}
                                      </span>
                                    </button>
                                  </div>
                                )}

                              {m.committedEventId && (
                                <div className="flex items-center justify-between gap-2 rounded-xl border border-emerald-300 bg-emerald-50 px-3.5 py-2.5 text-xs text-emerald-900">
                                  <span className="inline-flex items-center gap-1.5 font-medium">
                                    <CheckCircle2 className="h-4 w-4 text-emerald-600" />
                                    已并入事件档案（{m.committedEventId}）
                                  </span>
                                  <Link
                                    href={`/events/${m.committedEventId}`}
                                    className="inline-flex items-center gap-1 rounded-lg bg-emerald-700 px-2.5 py-1 font-medium text-white hover:bg-emerald-800"
                                  >
                                    <span>打开时间线</span>
                                    <ArrowRight className="h-3 w-3" />
                                  </Link>
                                </div>
                              )}
                            </div>
                          )}

                          {/* 实时调用 iFinD MCP + 扶摇行情 API 检索结果区 */}
                          {m.data.kind === "live_search" && (
                            <div className="space-y-3 border-t border-zinc-100 pt-3">
                              {m.data.market_snapshot && (
                                <div className="rounded-xl border border-zinc-200 bg-[#F9F9F8] px-3.5 py-2.5 flex flex-wrap items-center justify-between gap-2 text-xs">
                                  <div className="flex flex-wrap items-center gap-2">
                                    <TrendingUp className="h-4 w-4 text-blue-600 shrink-0" />
                                    {m.data.market_snapshot.status === "ok" ? (
                                      <>
                                        <span className="font-semibold text-zinc-900">
                                          {m.data.market_snapshot.company_name || ""}{" "}
                                          ({m.data.market_snapshot.thscode}) 扶摇日线
                                        </span>
                                        <span className="rounded-md border border-zinc-200 bg-white px-2 py-0.5 tabular-nums text-zinc-800">
                                          最新收盘 {m.data.market_snapshot.latest_close} 元（
                                          {m.data.market_snapshot.latest_date}）
                                        </span>
                                        {m.data.market_snapshot.window_return_pct !== null && (
                                          <span className="rounded-md border border-zinc-200 bg-white px-2 py-0.5 tabular-nums text-zinc-700">
                                            近 {m.data.market_snapshot.bars_count} 日区间{" "}
                                            {m.data.market_snapshot.window_return_pct >= 0
                                              ? "+"
                                              : ""}
                                            {m.data.market_snapshot.window_return_pct}%
                                          </span>
                                        )}
                                      </>
                                    ) : (
                                      <span className="text-zinc-600">
                                        扶摇行情：
                                        {m.data.market_snapshot.error || "暂未获取日线行情"}
                                      </span>
                                    )}
                                  </div>
                                  <span className="text-[11px] text-zinc-400">
                                    {m.data.market_snapshot.disclaimer}
                                  </span>
                                </div>
                              )}

                              {m.data.live_items && m.data.live_items.length > 0 && (
                                <div className="space-y-2">
                                  <div className="text-[11px] font-medium text-zinc-500">
                                    iFinD MCP 实时拉取原文（支持右侧预览 Span 或一键导入档案库）
                                  </div>
                                  <div className="space-y-2">
                                    {m.data.live_items.map((item) => {
                                      const importedId = importedItemMap[item.item_id];
                                      const isBusy = importingItemKey === item.item_id;
                                      return (
                                        <div
                                          key={item.item_id}
                                          className="rounded-xl border border-zinc-200 bg-white p-3 space-y-2"
                                        >
                                          <div className="flex flex-wrap items-center justify-between gap-2">
                                            <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
                                              <EvidenceTierBadge
                                                tier={item.evidence_tier}
                                                compact
                                              />
                                              <span className="rounded bg-zinc-100 px-1.5 py-0.5 text-zinc-700">
                                                {item.publisher}
                                              </span>
                                              <span className="text-zinc-400 tabular-nums">
                                                {item.disclose_time
                                                  ? item.disclose_time.slice(0, 10)
                                                  : "近期"}
                                              </span>
                                              {item.url && (
                                                <a
                                                  href={item.url}
                                                  target="_blank"
                                                  rel="noreferrer"
                                                  className="inline-flex items-center gap-0.5 text-blue-600 hover:underline"
                                                >
                                                  <span>原文链接</span>
                                                  <ExternalLink className="h-2.5 w-2.5" />
                                                </a>
                                              )}
                                            </div>

                                            <div className="flex flex-wrap items-center gap-1.5">
                                              <button
                                                type="button"
                                                onClick={() => openLiveItemSpan(item)}
                                                className="inline-flex items-center gap-1 rounded-lg border border-blue-200 bg-blue-50 px-2.5 py-1 text-[11px] font-medium text-blue-700 hover:bg-blue-100"
                                              >
                                                <Eye className="h-3 w-3" />
                                                <span>查看原文 →</span>
                                              </button>

                                              {importedId ? (
                                                <Link
                                                  href={`/events/${importedId}`}
                                                  className="inline-flex items-center gap-1 rounded-lg border border-emerald-300 bg-emerald-50 px-2.5 py-1 text-[11px] font-medium text-emerald-800 hover:bg-emerald-100"
                                                >
                                                  <CheckCircle2 className="h-3 w-3 text-emerald-600" />
                                                  <span>已入库 · 打开时间线 →</span>
                                                </Link>
                                              ) : (
                                                <button
                                                  type="button"
                                                  disabled={
                                                    isBusy || Boolean(importingItemKey)
                                                  }
                                                  onClick={() =>
                                                    commitLiveItemFromChat(item)
                                                  }
                                                  className="inline-flex items-center gap-1 rounded-lg bg-zinc-900 px-2.5 py-1 text-[11px] font-medium text-white hover:bg-zinc-800 disabled:opacity-50"
                                                >
                                                  <PlusCircle className="h-3 w-3" />
                                                  <span>
                                                    {isBusy
                                                      ? "写入中..."
                                                      : "一键导入档案库"}
                                                  </span>
                                                </button>
                                              )}
                                            </div>
                                          </div>

                                          <div className="text-xs font-semibold text-zinc-900">
                                            {item.title}
                                          </div>
                                          <p className="text-[11px] leading-relaxed text-zinc-600 line-clamp-2">
                                            {item.content_text}
                                          </p>
                                        </div>
                                      );
                                    })}
                                  </div>
                                </div>
                              )}
                            </div>
                          )}

                          {m.data.uncertainties.length > 0 && (
                            <div className="text-[11px] text-amber-800 bg-amber-50/70 rounded-xl px-3.5 py-2 border border-amber-200/70">
                              提示：{m.data.uncertainties.join("；")}
                            </div>
                          )}

                          {m.data.followups.length > 0 && (
                            <div className="flex flex-wrap gap-1.5 pt-1">
                              {m.data.followups.map((fup) => (
                                <button
                                  key={fup}
                                  type="button"
                                  disabled={sending}
                                  onClick={() => sendMessage({ text: fup })}
                                  className="rounded-full border border-zinc-200 bg-white px-3 py-1 text-[11px] text-zinc-600 hover:border-zinc-400 hover:bg-zinc-50 hover:text-zinc-900 transition-colors"
                                >
                                  {fup}
                                </button>
                              ))}
                            </div>
                          )}
                        </>
                      )}
                    </div>
                  )
                )}

                <div ref={scrollEndRef} />
              </div>
            </div>

            <div className="sticky bottom-0 border-t border-zinc-100 bg-white/95 backdrop-blur px-4 sm:px-6 py-3">
              {renderComposerCard(true)}
            </div>
          </>
        )}
      </div>

      {/* 右侧随视口粘滞跟随 Span 原文核验抽屉 */}
      {activeSpan && (
        <aside className="fixed inset-y-0 right-0 z-40 w-full sm:w-[400px] lg:sticky lg:top-0 lg:h-screen lg:w-[400px] border-l border-zinc-200 bg-white flex flex-col shrink-0 shadow-xl lg:shadow-none">
          <div className="flex items-center justify-between border-b border-zinc-100 px-4 py-3">
            <div className="flex items-center gap-2 min-w-0">
              <EvidenceTierBadge tier={activeSpan.evidence_tier} compact />
              <span className="text-xs font-semibold text-zinc-900 truncate">
                证据原文 Span 核验
              </span>
            </div>
            <button
              type="button"
              onClick={() => setActiveSpan(null)}
              className="rounded-lg border border-zinc-200 p-1 text-zinc-500 hover:bg-zinc-100 hover:text-zinc-900"
              aria-label="关闭溯源抽屉"
            >
              <X className="h-4 w-4" />
            </button>
          </div>

          <div ref={drawerScrollRef} className="flex-1 overflow-y-auto p-4 space-y-3">
            <div className="space-y-1.5">
              {activeSpan.event_id && <StateBadge state={activeSpan.state} />}
              <h3 className="text-sm font-semibold text-zinc-900 leading-snug">
                {activeSpan.event_title}
              </h3>
              <p className="text-xs text-zinc-500">
                {activeSpan.doc_title} · {activeSpan.publisher}
              </p>
            </div>

            <SpanViewer
              contentText={activeSpan.content_text}
              title={activeSpan.doc_title}
              spanStart={activeSpan.span_start}
              spanEnd={activeSpan.span_end}
              titleOnly={activeSpan.title_only}
              isExcerpt={activeSpan.is_excerpt}
            />

            {activeSpan.event_id && (
              <Link
                href={`/events/${activeSpan.event_id}`}
                className="inline-flex w-full items-center justify-center gap-1.5 rounded-xl bg-zinc-900 px-3 py-2 text-xs font-medium text-white hover:bg-zinc-800 transition-colors"
              >
                <span>进入完整事件演化时间线</span>
                <ArrowRight className="h-3.5 w-3.5" />
              </Link>
            )}
          </div>
        </aside>
      )}
    </div>
  );
}
