"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import {
  Bell,
  FileCheck2,
  FlaskConical,
  Layers,
  MessageSquare,
  PanelLeftClose,
  PanelLeftOpen,
  Plus,
  Settings,
  X,
} from "lucide-react";
import { ARCHIVE_STATS, CURATED_EVENT_IDS, IS_SYNTHETIC_DEMO } from "@/lib/curated";
import { BrandLogo } from "./BrandLogo";
import { SettingsModal } from "./SettingsModal";

interface NavItem {
  href: string;
  label: string;
  badge?: string;
  Icon: React.ComponentType<{ className?: string }>;
}

export interface RecentChatSummary {
  id: string;
  title: string;
  updatedAt: number;
}

const STORAGE_KEY = "el_recent_chats_v1";

const NAV_ITEMS: NavItem[] = [
  {
    href: "/events",
    label: "核心档案库",
    badge: String(CURATED_EVENT_IDS.length),
    Icon: Layers,
  },
  { href: "/notices", label: "异动通知", Icon: Bell },
  { href: "/eval", label: "AI 评测", Icon: FlaskConical },
  { href: "/audit", label: "审计与消歧", Icon: FileCheck2 },
];

function readRecentChats(): RecentChatSummary[] {
  if (typeof window === "undefined") return [];
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    return parsed
      .filter((x) => x && typeof x.id === "string" && typeof x.title === "string")
      .map((x) => ({
        id: String(x.id),
        title: String(x.title),
        updatedAt: Number(x.updatedAt || 0),
      }))
      .slice(0, 12);
  } catch {
    return [];
  }
}

export function AppShell({ children, publicDemo }: { children: React.ReactNode; publicDemo: boolean }) {
  const pathname = usePathname();
  const router = useRouter();
  const [collapsed, setCollapsed] = useState(false);
  const [recents, setRecents] = useState<RecentChatSummary[]>([]);
  const [activeChatId, setActiveChatId] = useState<string | null>(null);
  const [settingsOpen, setSettingsOpen] = useState(false);

  useEffect(() => {
    setRecents(readRecentChats());
    const syncChats = (ev?: Event) => {
      setRecents(readRecentChats());
      const custom = ev as CustomEvent<{ activeId?: string | null }> | undefined;
      if (custom?.detail && "activeId" in custom.detail) {
        setActiveChatId(custom.detail.activeId ?? null);
      }
    };
    window.addEventListener("el-chats-updated", syncChats);
    window.addEventListener("storage", syncChats);
    return () => {
      window.removeEventListener("el-chats-updated", syncChats);
      window.removeEventListener("storage", syncChats);
    };
  }, []);

  const handleNewChat = () => {
    setActiveChatId(null);
    if (typeof window !== "undefined") {
      window.dispatchEvent(new CustomEvent("el-new-chat"));
    }
    if (pathname !== "/") {
      router.push("/");
    }
  };

  const handleSelectChat = (chatId: string) => {
    setActiveChatId(chatId);
    if (pathname !== "/") {
      if (typeof window !== "undefined") {
        window.sessionStorage.setItem("el_pending_chat_id", chatId);
      }
      router.push("/");
    } else if (typeof window !== "undefined") {
      window.dispatchEvent(new CustomEvent("el-select-chat", { detail: { id: chatId } }));
    }
  };

  const handleDeleteChat = (e: React.MouseEvent, chatId: string) => {
    e.stopPropagation();
    try {
      const raw = window.localStorage.getItem(STORAGE_KEY);
      if (raw) {
        const list = JSON.parse(raw);
        if (Array.isArray(list)) {
          const next = list.filter((x: { id?: string }) => x?.id !== chatId);
          window.localStorage.setItem(STORAGE_KEY, JSON.stringify(next));
          setRecents(readRecentChats());
          if (activeChatId === chatId) {
            handleNewChat();
          }
        }
      }
    } catch {
      // ignore storage errors
    }
  };

  return (
    <div className="min-h-screen flex bg-white text-zinc-900">
      {/* 对标 Claude 桌面端的极轻浅灰可折叠侧栏 */}
      <aside
        className={`hidden md:flex flex-col justify-between border-r border-zinc-200/80 bg-[#F9F9F8] transition-all duration-150 shrink-0 sticky top-0 h-screen ${
          collapsed ? "w-14" : "w-[244px]"
        }`}
      >
        <div className="flex flex-col min-h-0 flex-1 p-2.5 space-y-2.5">
          {/* 顶部品牌 + 收起 */}
          <div className="flex items-center justify-between gap-2 px-1 py-1">
            <Link href="/" className="flex items-center gap-2 min-w-0">
              <BrandLogo size={22} className="shrink-0" />
              {!collapsed && (
                <span className="font-semibold text-[13px] tracking-tight text-zinc-900 truncate">
                  EventLedger
                </span>
              )}
            </Link>

            <button
              type="button"
              onClick={() => setCollapsed((v) => !v)}
              title={collapsed ? "展开侧边栏" : "收起侧边栏"}
              className="rounded-md p-1 text-zinc-400 hover:bg-zinc-200/70 hover:text-zinc-800 transition-colors"
            >
              {collapsed ? (
                <PanelLeftOpen className="h-4 w-4" />
              ) : (
                <PanelLeftClose className="h-4 w-4" />
              )}
            </button>
          </div>

          {/* 柔和浅灰新建对话按钮 */}
          <button
            type="button"
            onClick={handleNewChat}
            className={`w-full inline-flex items-center gap-2 rounded-lg bg-zinc-200/65 hover:bg-zinc-200 px-2.5 py-2 text-xs font-medium text-zinc-900 transition-colors ${
              collapsed ? "justify-center px-0" : ""
            }`}
          >
            <Plus className="h-4 w-4 text-zinc-700 shrink-0" />
            {!collapsed && <span>新对话</span>}
          </button>

          {/* 极简功能导航 */}
          <nav className="space-y-0.5">
            {NAV_ITEMS.map(({ href, label, badge, Icon }) => {
              const active = pathname === href || pathname.startsWith(`${href}/`);
              return (
                <Link
                  key={href}
                  href={href}
                  prefetch
                  title={label}
                  className={`flex items-center justify-between gap-2 rounded-lg px-2.5 py-1.5 text-xs transition-colors ${
                    active
                      ? "bg-zinc-200/80 font-medium text-zinc-950"
                      : "text-zinc-600 hover:bg-zinc-200/50 hover:text-zinc-900"
                  } ${collapsed ? "justify-center px-0" : ""}`}
                >
                  <span className="flex items-center gap-2.5 min-w-0">
                    <Icon
                      className={`h-3.5 w-3.5 shrink-0 ${
                        active ? "text-zinc-900" : "text-zinc-500"
                      }`}
                    />
                    {!collapsed && <span className="truncate">{label}</span>}
                  </span>
                  {!collapsed && badge && (
                    <span className="text-[11px] text-zinc-400 tabular-nums">
                      {badge}
                    </span>
                  )}
                </Link>
              );
            })}
          </nav>

          {/* 最近对话 Recents */}
          {!collapsed && (
            <div className="flex-1 flex flex-col min-h-0 pt-2 border-t border-zinc-200/70">
              <div className="px-2 pb-1.5 text-[11px] font-medium text-zinc-400">
                最近对话
              </div>
              <div className="flex-1 overflow-y-auto space-y-0.5 pr-0.5">
                {recents.length === 0 ? (
                  <div className="px-2 py-2 text-[11px] text-zinc-400">
                    暂无历史对话
                  </div>
                ) : (
                  recents.map((chat) => {
                    const isCurrent = pathname === "/" && activeChatId === chat.id;
                    return (
                      <div
                        key={chat.id}
                        role="button"
                        tabIndex={0}
                        onClick={() => handleSelectChat(chat.id)}
                        onKeyDown={(e) => {
                          if (e.key === "Enter") handleSelectChat(chat.id);
                        }}
                        className={`group flex items-center justify-between gap-1.5 rounded-lg px-2 py-1.5 text-xs cursor-pointer transition-colors ${
                          isCurrent
                            ? "bg-zinc-200/75 text-zinc-900 font-medium"
                            : "text-zinc-600 hover:bg-zinc-200/45 hover:text-zinc-900"
                        }`}
                      >
                        <span className="flex items-center gap-2 min-w-0">
                          <MessageSquare className="h-3 w-3 text-zinc-400 shrink-0" />
                          <span className="truncate">{chat.title}</span>
                        </span>
                        <span className="flex items-center gap-1 shrink-0">
                          {isCurrent && (
                            <span className="h-1.5 w-1.5 rounded-full bg-blue-600" />
                          )}
                          <button
                            type="button"
                            onClick={(e) => handleDeleteChat(e, chat.id)}
                            title="删除会话"
                            className="opacity-0 group-hover:opacity-100 rounded p-0.5 text-zinc-400 hover:text-zinc-700 transition-opacity"
                          >
                            <X className="h-3 w-3" />
                          </button>
                        </span>
                      </div>
                    );
                  })
                )}
              </div>
            </div>
          )}
        </div>

        {/* 底部系统设置按钮与版本信息 */}
        <div className="border-t border-zinc-200/70">
          {publicDemo ? (
            <div className="px-2.5 pt-2">
              <Link href="/settings" aria-label="系统设置（演示）"
                className="flex items-center gap-2 rounded-lg px-2.5 py-2 text-xs text-zinc-700 hover:bg-zinc-200/75">
                <Settings className="h-3.5 w-3.5 shrink-0 text-zinc-500" />
                {!collapsed && <span className="font-medium">系统设置（演示）</span>}
              </Link>
            </div>
          ) : (
            <div className="px-2.5 pt-2">
              <button
                type="button"
                onClick={() => setSettingsOpen(true)}
                title="系统设置：管理 .env、API 密钥与接口 URL"
                className={`w-full flex items-center justify-between gap-2 rounded-lg px-2.5 py-2 text-xs text-zinc-700 hover:bg-zinc-200/75 hover:text-zinc-950 transition-colors ${
                  collapsed ? "justify-center px-0" : ""
                }`}
              >
                <span className="flex items-center gap-2 min-w-0">
                  <Settings className="h-3.5 w-3.5 text-zinc-500 shrink-0" />
                  {!collapsed && <span className="font-medium truncate">系统设置</span>}
                </span>
                {!collapsed && (
                  <span className="rounded bg-zinc-200/70 px-1.5 py-0.5 text-[10px] text-zinc-600 shrink-0">
                    API / .env
                  </span>
                )}
              </button>
            </div>
          )}

          <div className="px-3 py-2 text-[10px] text-zinc-400 leading-relaxed">
            {!collapsed ? (
              <>
                <div className="flex items-center justify-between text-zinc-500">
                  <span>{publicDemo ? "公开只读演示" : "EventLedger v2.4"}</span>
                  <span className="tabular-nums">{IS_SYNTHETIC_DEMO ? "虚构演示样本" : `${ARCHIVE_STATS.rawDocs} 文档归档`}</span>
                </div>
                <div className="truncate">仅作公开信息溯源 · 不构成任何投资建议</div>
              </>
            ) : (
              <div className="text-center font-mono">EL</div>
            )}
          </div>
        </div>
      </aside>

      {/* 主内容区域 */}
      <div className="flex-1 flex flex-col min-w-0 bg-white">
        <header className="md:hidden sticky top-0 z-30 flex items-center justify-between border-b border-zinc-200 bg-white/95 backdrop-blur px-4 h-12">
          <Link href="/" className="flex items-center gap-2 font-semibold text-sm">
            <BrandLogo size={20} />
            <span>EventLedger</span>
          </Link>
          <nav className="flex items-center gap-3 text-xs text-zinc-600">
            <Link href="/" className="hover:text-zinc-900">
              对话
            </Link>
            <Link href="/events" className="hover:text-zinc-900">
              档案库
            </Link>
            <Link href="/notices" className="hover:text-zinc-900">
              通知
            </Link>
            <Link href="/eval" className="hover:text-zinc-900">
              评测
            </Link>
            {publicDemo ? (
              <Link href="/settings" aria-label="系统设置（演示）" className="rounded-lg p-1 text-zinc-500 hover:bg-zinc-100">
                <Settings className="h-4 w-4" />
              </Link>
            ) : (
              <button
                type="button"
                onClick={() => setSettingsOpen(true)}
                aria-label="系统设置"
                className="rounded-lg p-1 text-zinc-500 hover:bg-zinc-100 hover:text-zinc-900"
              >
                <Settings className="h-4 w-4" />
              </button>
            )}
          </nav>
        </header>

        <main
          className={`flex-1 flex flex-col min-w-0 ${
            pathname === "/"
              ? ""
              : "mx-auto w-full max-w-6xl px-4 sm:px-8 py-6"
          }`}
        >
          {children}
        </main>
      </div>

      {!publicDemo && <SettingsModal open={settingsOpen} onClose={() => setSettingsOpen(false)} />}
    </div>
  );
}
