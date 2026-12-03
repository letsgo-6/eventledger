import fs from "node:fs";
import path from "node:path";

export type SettingsGroup = "llm" | "datasource" | "infra" | "runtime";
export type FieldInputType = "password" | "url" | "text" | "select" | "toggle";

export interface ManagedFieldMeta {
  key: string;
  group: SettingsGroup;
  label: string;
  description: string;
  isSecret: boolean;
  isDbUrl?: boolean;
  defaultValue: string;
  placeholder: string;
  inputType: FieldInputType;
  options?: Array<{ value: string; label: string }>;
}

export interface ManagedFieldState extends ManagedFieldMeta {
  configured: boolean;
  masked: string;
  value: string; // 对 isSecret 字段永远返回空字符串，绝不泄露明文
}

export const MANAGED_ENV_FIELDS: ManagedFieldMeta[] = [
  // 1. 大模型 API
  {
    key: "LLM_PROVIDER",
    group: "llm",
    label: "模型提供方标识",
    description: "当前兼容 OpenAI 协议的网关标识（默认 deepseek）",
    isSecret: false,
    defaultValue: "deepseek",
    placeholder: "deepseek / openai / qwen",
    inputType: "text",
  },
  {
    key: "LLM_BASE_URL",
    group: "llm",
    label: "LLM 接口 Base URL",
    description: "支持 DeepSeek、OpenAI 或自建 OneAPI / vLLM 兼容网关地址",
    isSecret: false,
    defaultValue: "https://api.deepseek.com",
    placeholder: "https://api.deepseek.com",
    inputType: "url",
  },
  {
    key: "LLM_MODEL",
    group: "llm",
    label: "对话与抽取模型名",
    description: "用于自由对话、事件研判和 Claim 抽取的模型 ID",
    isSecret: false,
    defaultValue: "deepseek-chat",
    placeholder: "deepseek-chat / gpt-4o-mini",
    inputType: "text",
  },
  {
    key: "LLM_API_KEY",
    group: "llm",
    label: "大模型 API Key",
    description: "用于实时调用 DeepSeek 或自定义 OpenAI 兼容接口（严禁明文回显）",
    isSecret: true,
    defaultValue: "",
    placeholder: "输入新的 API Key（留空保持当前配置）",
    inputType: "password",
  },

  // 2. 金融数据源（iFinD MCP & 扶摇）
  {
    key: "IFIND_MCP_URL",
    group: "datasource",
    label: "iFinD MCP 服务地址",
    description: "留空则使用 docs/ifind-mcp-config.json 内默认 Streamable HTTP 地址",
    isSecret: false,
    defaultValue: "https://api-mcp.51ifind.com:8643/ds-mcp-servers/hexin-ifind-ds-mcp",
    placeholder: "https://api-mcp.51ifind.com:8643/ds-mcp-servers/hexin-ifind-ds-mcp",
    inputType: "url",
  },
  {
    key: "IFIND_MCP_KEY",
    group: "datasource",
    label: "iFinD MCP 接入密钥",
    description: "用于 Agent 实时查询全市场最新上市公司公告与新闻资讯",
    isSecret: true,
    defaultValue: "",
    placeholder: "输入新的 IFIND_MCP_KEY（留空保持当前配置）",
    inputType: "password",
  },
  {
    key: "FUYAO_BASE_URL",
    group: "datasource",
    label: "同花顺扶摇 API 地址",
    description: "扶摇日线行情与财务数据接口基础 URL",
    isSecret: false,
    defaultValue: "https://fuyao.aicubes.cn",
    placeholder: "https://fuyao.aicubes.cn",
    inputType: "url",
  },
  {
    key: "HITHINK_FINANCE_API_KEY",
    group: "datasource",
    label: "扶摇金融数据 API Key",
    description: "对应 Header X-api-key，用于实时拉取任意 A 股前复权行情与复盘窗口",
    isSecret: true,
    defaultValue: "",
    placeholder: "输入新的 HITHINK_FINANCE_API_KEY（留空保持当前配置）",
    inputType: "password",
  },

  // 3. 数据库与内部服务 URL
  {
    key: "DATABASE_URL",
    group: "infra",
    label: "主数据库链接 (PostgreSQL)",
    description: "FastAPI 写入侧使用；更换连接串后将热重建服务端连接池",
    isSecret: true,
    isDbUrl: true,
    defaultValue: "",
    placeholder: "postgresql://user:pass@host:5432/postgres",
    inputType: "password",
  },
  {
    key: "DATABASE_URL_READONLY",
    group: "infra",
    label: "只读数据库链接 (可选)",
    description: "Next.js SSR 读取优先使用，留空时回退主数据库链接",
    isSecret: true,
    isDbUrl: true,
    defaultValue: "",
    placeholder: "postgresql://readonly:pass@host:5432/postgres",
    inputType: "password",
  },
  {
    key: "PIPELINE_BASE_URL",
    group: "infra",
    label: "FastAPI Pipeline 服务 URL",
    description: "Next.js 代理转发 AI 与写入请求的后端服务地址",
    isSecret: false,
    defaultValue: "http://127.0.0.1:8000",
    placeholder: "http://127.0.0.1:8000",
    inputType: "url",
  },
  {
    key: "PIPELINE_API_TOKEN",
    group: "infra",
    label: "Pipeline 管理鉴权 Token",
    description: "生产环境建议开启 Bearer Token；本地留空则免鉴权调用",
    isSecret: true,
    defaultValue: "",
    placeholder: "输入管理 Token 或点击右侧清除免鉴权",
    inputType: "password",
  },

  // 4. 运行模式与异常演练
  {
    key: "DEMO_MODE",
    group: "runtime",
    label: "离线演示模式 (DEMO_MODE)",
    description: "开启后允许在未填外部 API Key 时使用本地离线缓存与确定性规则运行",
    isSecret: false,
    defaultValue: "false",
    placeholder: "false",
    inputType: "toggle",
  },
  {
    key: "FAULT_PROFILE",
    group: "runtime",
    label: "全局故障注入演练",
    description: "用于验证上游超时、空返回或 LLM 故障时的显式降级可见性",
    isSecret: false,
    defaultValue: "",
    placeholder: "留空表示正常模式",
    inputType: "select",
    options: [
      { value: "", label: "正常服务（不注入故障）" },
      { value: "SOURCE_TIMEOUT", label: "SOURCE_TIMEOUT（外部数据源超时）" },
      { value: "SOURCE_EMPTY_DEGRADED", label: "SOURCE_EMPTY_DEGRADED（上游空数据降级）" },
      { value: "LLM_TIMEOUT", label: "LLM_TIMEOUT（大模型超时切规则兜底）" },
      { value: "LLM_INVALID_JSON", label: "LLM_INVALID_JSON（大模型非结构化异常）" },
    ],
  },
  {
    key: "APP_TIMEZONE",
    group: "runtime",
    label: "应用展示时区",
    description: "默认采用北京时间 Asia/Shanghai（后端存储统一 UTC）",
    isSecret: false,
    defaultValue: "Asia/Shanghai",
    placeholder: "Asia/Shanghai",
    inputType: "text",
  },
];

const MANAGED_MAP = new Map(MANAGED_ENV_FIELDS.map((f) => [f.key, f]));

export function locateEnvFile(): string {
  const candidates = [
    path.resolve(process.cwd(), ".env"),
    path.resolve(process.cwd(), "../..", ".env"),
  ];
  for (const p of candidates) {
    if (fs.existsSync(p)) return p;
  }
  const dirTwoUp = path.resolve(process.cwd(), "../..");
  if (fs.existsSync(path.join(dirTwoUp, "services", "pipeline"))) {
    return path.join(dirTwoUp, ".env");
  }
  return path.resolve(process.cwd(), ".env");
}

function stripDotenvValue(raw: string): string {
  const trimmed = raw.trim();
  if (!trimmed) return "";
  const q = trimmed[0];
  if (q === '"' || q === "'") {
    const endIdx = trimmed.indexOf(q, 1);
    if (endIdx !== -1) return trimmed.slice(1, endIdx).trim();
    return trimmed.slice(1).trim();
  }
  return trimmed.replace(/\s+#.*$/, "").trim();
}

export function parseDotenvFile(envPath: string): Record<string, string> {
  if (!fs.existsSync(envPath)) return {};
  const text = fs.readFileSync(envPath, "utf-8").replace(/^\uFEFF/, "");
  const out: Record<string, string> = {};
  for (const rawLine of text.split(/\r?\n/)) {
    const line = rawLine.trim();
    if (!line || line.startsWith("#")) continue;
    const clean = line.startsWith("export ") ? line.slice(7).trimStart() : line;
    const eqIdx = clean.indexOf("=");
    if (eqIdx === -1) continue;
    const k = clean.slice(0, eqIdx).trim();
    if (!k) continue;
    out[k] = stripDotenvValue(clean.slice(eqIdx + 1));
  }
  return out;
}

export function getRuntimeEnv(key: string, fallback = ""): string {
  const fromProc = process.env[key];
  if (typeof fromProc === "string" && fromProc.trim() !== "") {
    return fromProc.trim();
  }
  const envMap = parseDotenvFile(locateEnvFile());
  const fromFile = envMap[key];
  if (typeof fromFile === "string" && fromFile.trim() !== "") {
    return fromFile.trim();
  }
  return fallback;
}

export function maskSecretValue(val: string): string {
  const s = val.trim();
  if (!s) return "";
  if (s.length <= 6) return "***";
  if (s.length <= 10) return `${s.slice(0, 2)}***${s.slice(-2)}`;
  return `${s.slice(0, 4)}***${s.slice(-4)} (len=${s.length})`;
}

export function maskDatabaseUrlValue(val: string): string {
  const s = val.trim();
  if (!s) return "";
  try {
    const u = new URL(s);
    if (u.password) u.password = "***";
    return u.toString();
  } catch {
    return maskSecretValue(s);
  }
}

export function readEnvSettings(): {
  envPath: string;
  envExists: boolean;
  fields: ManagedFieldState[];
} {
  const envPath = locateEnvFile();
  const envExists = fs.existsSync(envPath);
  const fileValues = parseDotenvFile(envPath);

  const fields: ManagedFieldState[] = MANAGED_ENV_FIELDS.map((meta) => {
    const rawFile = fileValues[meta.key] ?? "";
    const rawProc = process.env[meta.key] ?? "";
    const effective = (rawFile || rawProc).trim();
    const configured = effective.length > 0;
    const masked = configured
      ? meta.isDbUrl
        ? maskDatabaseUrlValue(effective)
        : meta.isSecret
          ? maskSecretValue(effective)
          : effective
      : "";
    return {
      ...meta,
      configured,
      masked,
      value: meta.isSecret ? "" : effective || meta.defaultValue,
    };
  });

  return { envPath, envExists, fields };
}

function formatDotenvVal(val: string): string {
  if (val === "") return "";
  if (/[\s#'"`]/.test(val)) {
    return `"${val.replace(/\\/g, "\\\\").replace(/"/g, '\\"')}"`;
  }
  return val;
}

export function updateEnvSettings(
  updates: Record<string, string>,
  clearKeys: string[]
): {
  persistedToFile: boolean;
  persistError?: string;
  envPath: string;
  dbChanged: boolean;
  updatedKeys: string[];
  clearedKeys: string[];
} {
  const envPath = locateEnvFile();
  const clearSet = new Set(clearKeys.filter((k) => MANAGED_MAP.has(k)));
  const cleanUpdates: Record<string, string> = {};
  for (const [k, v] of Object.entries(updates)) {
    if (!MANAGED_MAP.has(k) || clearSet.has(k)) continue;
    cleanUpdates[k] = String(v ?? "").trim();
  }

  // 构造最终待更新键值（空串与 clearKeys 统一视为清空）
  const nextValues = new Map<string, string>();
  for (const k of clearSet) {
    nextValues.set(k, "");
  }
  for (const [k, v] of Object.entries(cleanUpdates)) {
    const meta = MANAGED_MAP.get(k)!;
    if (meta.isSecret && v === "") {
      // 密钥类留空表示保持原值不变（除非明确放入 clearKeys）
      continue;
    }
    nextValues.set(k, v);
  }

  let persistedToFile = false;
  let persistError: string | undefined;

  try {
    const existingRaw = fs.existsSync(envPath)
      ? fs.readFileSync(envPath, "utf-8").replace(/^\uFEFF/, "")
      : "";
    const lines = existingRaw ? existingRaw.split(/\r?\n/) : [];
    const seen = new Set<string>();
    const newLines = lines.map((line) => {
      const trimmed = line.trim();
      if (!trimmed || trimmed.startsWith("#")) return line;
      const clean = trimmed.startsWith("export ") ? trimmed.slice(7).trimStart() : trimmed;
      const eqIdx = clean.indexOf("=");
      if (eqIdx === -1) return line;
      const k = clean.slice(0, eqIdx).trim();
      if (!nextValues.has(k)) return line;
      seen.add(k);
      return `${k}=${formatDotenvVal(nextValues.get(k)!)}`;
    });

    for (const [k, v] of nextValues.entries()) {
      if (!seen.has(k)) {
        newLines.push(`${k}=${formatDotenvVal(v)}`);
      }
    }

    const normalizedOut =
      newLines.join("\n").replace(/\n+$/, "") + "\n";
    fs.writeFileSync(envPath, normalizedOut, { encoding: "utf-8" });
    persistedToFile = true;
  } catch (err) {
    persistError = err instanceof Error ? err.message : "写入 .env 文件失败";
  }

  // 同步当前 Next.js 进程内存环境变量
  const updatedKeys: string[] = [];
  const clearedKeys: string[] = [];
  for (const [k, v] of nextValues.entries()) {
    if (v === "") {
      delete process.env[k];
      clearedKeys.push(k);
    } else {
      process.env[k] = v;
      updatedKeys.push(k);
    }
  }

  const dbChanged =
    nextValues.has("DATABASE_URL") || nextValues.has("DATABASE_URL_READONLY");

  return {
    persistedToFile,
    persistError,
    envPath,
    dbChanged,
    updatedKeys,
    clearedKeys,
  };
}
