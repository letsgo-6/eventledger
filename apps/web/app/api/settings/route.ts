import { NextRequest, NextResponse } from "next/server";
import { isPublicDemo, publicDemoDenied } from "@/lib/publicDemo";
import { invalidateAllReadCache } from "@/lib/cache";
import { resetReadPool } from "@/lib/db";
import {
  getRuntimeEnv,
  readEnvSettings,
  updateEnvSettings,
} from "@/lib/envSettings";

export const dynamic = "force-dynamic";

async function notifyPipelineReload(resetDb: boolean, authToken: string): Promise<{
  reloaded: boolean;
  detail?: string;
}> {
  const pipelineBase = getRuntimeEnv("PIPELINE_BASE_URL", "http://127.0.0.1:8000").replace(/\/+$/, "");
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  if (authToken) {
    headers.Authorization = `Bearer ${authToken}`;
  }
  try {
    const resp = await fetch(`${pipelineBase}/v1/settings/reload`, {
      method: "POST",
      headers,
      body: JSON.stringify({ reset_db: resetDb }),
      cache: "no-store",
    });
    if (!resp.ok) {
      return { reloaded: false, detail: `Pipeline 返回 HTTP ${resp.status}` };
    }
    return { reloaded: true };
  } catch (err) {
    return {
      reloaded: false,
      detail: err instanceof Error ? err.message : "Pipeline 服务未连接",
    };
  }
}

export async function GET() {
  if (isPublicDemo()) return publicDemoDenied();
  const data = readEnvSettings();
  return NextResponse.json({
    ok: true,
    ...data,
  });
}

export async function PUT(req: NextRequest) {
  if (isPublicDemo()) return publicDemoDenied();
  const body = (await req.json().catch(() => ({}))) as {
    updates?: Record<string, string>;
    clearKeys?: string[];
  };

  const prevToken = getRuntimeEnv("PIPELINE_API_TOKEN", "");
  const res = updateEnvSettings(body.updates ?? {}, body.clearKeys ?? []);
  if (res.dbChanged) {
    await resetReadPool();
    invalidateAllReadCache();
  }
  const reloadRes = await notifyPipelineReload(res.dbChanged, prevToken);
  const latest = readEnvSettings();

  return NextResponse.json({
    ok: true,
    persistedToFile: res.persistedToFile,
    persistError: res.persistError,
    updatedKeys: res.updatedKeys,
    clearedKeys: res.clearedKeys,
    pipelineReloaded: reloadRes.reloaded,
    pipelineDetail: reloadRes.detail,
    ...latest,
  });
}

export async function DELETE(req: NextRequest) {
  if (isPublicDemo()) return publicDemoDenied();
  const body = (await req.json().catch(() => ({}))) as {
    scope?: "secrets" | "all_optional";
  };
  const scope = body.scope || "secrets";
  const secretKeys = [
    "LLM_API_KEY",
    "IFIND_MCP_KEY",
    "HITHINK_FINANCE_API_KEY",
    "PIPELINE_API_TOKEN",
  ];
  const clearKeys =
    scope === "all_optional"
      ? [
          ...secretKeys,
          "IFIND_MCP_URL",
          "FAULT_PROFILE",
        ]
      : secretKeys;

  const prevToken = getRuntimeEnv("PIPELINE_API_TOKEN", "");
  const res = updateEnvSettings({}, clearKeys);
  const reloadRes = await notifyPipelineReload(false, prevToken);
  const latest = readEnvSettings();

  return NextResponse.json({
    ok: true,
    persistedToFile: res.persistedToFile,
    persistError: res.persistError,
    clearedKeys: res.clearedKeys,
    pipelineReloaded: reloadRes.reloaded,
    pipelineDetail: reloadRes.detail,
    ...latest,
  });
}
