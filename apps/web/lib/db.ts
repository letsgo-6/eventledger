import { Pool } from "pg";
import { getRuntimeEnv } from "@/lib/envSettings";

/**
 * 只读数据库访问层（Web 不调用 LLM、不写业务表）。
 * 优先读取 DATABASE_URL_READONLY，未设置时回退到 DATABASE_URL。
 */
function resolveDatabaseUrl(): string {
  const ro = getRuntimeEnv("DATABASE_URL_READONLY");
  if (ro) return ro;
  const main = getRuntimeEnv("DATABASE_URL");
  if (main) return main;
  throw new Error("缺少环境变量 DATABASE_URL_READONLY 或 DATABASE_URL");
}

function buildPool(): Pool {
  const connStr = resolveDatabaseUrl();
  const isLocal =
    connStr.includes("localhost") ||
    connStr.includes("127.0.0.1") ||
    connStr.includes("@db:");
  return new Pool({
    connectionString: connStr,
    max: 12,
    idleTimeoutMillis: 60000,
    keepAlive: true,
    ssl: isLocal ? undefined : { rejectUnauthorized: false },
  });
}

const globalForPg = globalThis as unknown as { __eventLedgerPool?: Pool };

export function getReadPool(): Pool {
  if (!globalForPg.__eventLedgerPool) {
    globalForPg.__eventLedgerPool = buildPool();
  }
  return globalForPg.__eventLedgerPool;
}

export async function resetReadPool(): Promise<void> {
  const oldPool = globalForPg.__eventLedgerPool;
  globalForPg.__eventLedgerPool = undefined;
  if (oldPool) {
    await oldPool.end().catch(() => {});
  }
}
