import { NextRequest, NextResponse } from "next/server";
import { getRuntimeEnv } from "@/lib/envSettings";
import { isPublicDemo, publicDemoDenied } from "@/lib/publicDemo";

export const dynamic = "force-dynamic";

export async function POST(req: NextRequest) {
  if (isPublicDemo()) return publicDemoDenied();
  const body = await req.json().catch(() => ({ target: "all" }));
  const pipelineBase = getRuntimeEnv("PIPELINE_BASE_URL", "http://127.0.0.1:8000").replace(/\/+$/, "");
  const token = getRuntimeEnv("PIPELINE_API_TOKEN", "");
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  if (token) {
    headers.Authorization = `Bearer ${token}`;
  }

  try {
    const resp = await fetch(`${pipelineBase}/v1/settings/test`, {
      method: "POST",
      headers,
      body: JSON.stringify(body),
      cache: "no-store",
    });
    const data = await resp.json().catch(() => ({}));
    return NextResponse.json(data, { status: resp.status });
  } catch (err) {
    return NextResponse.json(
      {
        ok: false,
        pipeline_reachable: false,
        error: err instanceof Error ? err.message : "Pipeline 服务未连接",
        checks: {},
      },
      { status: 502 }
    );
  }
}
