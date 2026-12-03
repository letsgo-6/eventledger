"use client";

import { useState } from "react";
import { Eye, EyeOff, Plug, RotateCcw } from "lucide-react";

const PROVIDERS = [
  { name: "DeepSeek", url: "https://deepseek.example/v1", key: "demo-deepseek-key" },
  { name: "iFinD MCP", url: "https://ifind.example/mcp", key: "demo-ifind-key" },
  { name: "扶摇行情", url: "https://market.example/v1", key: "demo-market-key" },
];

const INPUT = "w-full rounded-lg border border-zinc-300 bg-white px-3 py-2 text-sm focus:border-zinc-600 focus:outline-none";
const BUTTON = "inline-flex items-center gap-1.5 rounded-lg border border-zinc-300 px-3.5 py-2 text-sm text-zinc-700 hover:bg-zinc-100";

export function DemoSettings() {
  const [provider, setProvider] = useState(0);
  const [url, setUrl] = useState(PROVIDERS[0].url);
  const [key, setKey] = useState(PROVIDERS[0].key);
  const [visible, setVisible] = useState(false);
  const [message, setMessage] = useState("");

  function loadExample(index: number) {
    setProvider(index);
    setUrl(PROVIDERS[index].url);
    setKey(PROVIDERS[index].key);
    setVisible(false);
    setMessage("");
  }

  function runSimulation(action: "save" | "test") {
    let host: string;
    try {
      const parsed = new URL(url);
      host = parsed.protocol === "https:" ? parsed.hostname : "";
    } catch {
      host = "";
    }
    if (!host.endsWith(".example") || !key.startsWith("demo-")) {
      setMessage("请使用以 .example 结尾的 HTTPS 示例地址和以 demo- 开头的示例密钥。");
      return;
    }
    if (action === "save") {
      setMessage("模拟保存成功。当前页面已接受示例配置。");
      return;
    }
    setMessage(host === "unavailable.example" ? "模拟连通性测试失败：示例服务不可用。" : "模拟连通性测试通过。");
  }

  return (
    <section className="w-full max-w-2xl space-y-5">
      <div>
        <h1 className="text-xl font-semibold tracking-tight text-zinc-900">系统设置（演示）</h1>
        <p className="mt-2 text-sm text-zinc-600">
          请使用示例地址和密钥。保存与连通性结果均为模拟，刷新页面会恢复默认配置。
        </p>
      </div>
      <form
        className="space-y-4 rounded-xl border border-zinc-200 bg-white p-4 sm:p-5"
        onSubmit={(event) => { event.preventDefault(); runSimulation("save"); }}
        autoComplete="off"
      >
        <label className="block space-y-1.5 text-sm font-medium text-zinc-800">
          <span>服务</span>
          <select className={INPUT} value={provider} onChange={(event) => loadExample(Number(event.target.value))}>
            {PROVIDERS.map(({ name }, index) => <option key={name} value={index}>{name}</option>)}
          </select>
        </label>
        <label className="block space-y-1.5 text-sm font-medium text-zinc-800">
          <span>示例接口地址</span>
          <input className={INPUT} type="url" value={url} maxLength={240}
            onChange={(event) => { setUrl(event.target.value); setMessage(""); }} required />
        </label>
        <div className="space-y-1.5">
          <label htmlFor="demo-settings-key" className="text-sm font-medium text-zinc-800">示例密钥</label>
          <div className="flex gap-2">
            <input id="demo-settings-key" className={INPUT} type={visible ? "text" : "password"}
              autoComplete="new-password" value={key} maxLength={100}
              onChange={(event) => { setKey(event.target.value); setMessage(""); }} required />
            <button type="button" className={BUTTON} aria-label={visible ? "隐藏示例密钥" : "显示示例密钥"}
              onClick={() => setVisible(!visible)}>
              {visible ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
            </button>
          </div>
        </div>
        <div className="flex flex-wrap gap-2">
          <button type="submit" className="rounded-lg bg-zinc-900 px-3.5 py-2 text-sm text-white hover:bg-zinc-700">模拟保存</button>
          <button type="button" className={BUTTON} onClick={() => runSimulation("test")}>
            <Plug className="h-4 w-4" />模拟连通性测试
          </button>
          <button type="button" className={BUTTON} onClick={() => loadExample(provider)}>
            <RotateCcw className="h-4 w-4" />恢复示例
          </button>
        </div>
        <p role="status" className="min-h-5 text-sm text-zinc-700">{message}</p>
      </form>
      <p className="text-sm text-zinc-600">将示例地址改为 <code>https://unavailable.example</code> 可体验连接失败。</p>
    </section>
  );
}
