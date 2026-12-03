import type { Metadata } from "next";
import "./globals.css";
import { AppShell } from "@/components/AppShell";
import { isPublicDemo } from "@/lib/publicDemo";

export const metadata: Metadata = {
  title: "EventLedger | 投研事件情报 Agent 工作台",
  description:
    "基于跨信源证据分级、实时语义抽取与原文 Span 溯源的投资事件对话工作台（仅作公开情报整理与溯源，不构成任何投资建议）",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="zh-CN">
      <body className="min-h-screen bg-white text-zinc-900 antialiased">
        <AppShell publicDemo={isPublicDemo()}>{children}</AppShell>
      </body>
    </html>
  );
}
