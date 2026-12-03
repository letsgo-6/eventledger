import { NextResponse } from "next/server";
import { invalidateAllReadCache, invalidateCacheByPrefix } from "@/lib/cache";
import { getRuntimeEnv } from "@/lib/envSettings";
import { isPublicDemo, publicDemoDenied } from "@/lib/publicDemo";

export async function forwardToPipeline(
  path: string,
  method: "POST" | "DELETE",
  body?: unknown,
  options: {
    invalidateCache?: boolean;
    invalidatePrefixes?: string[];
    faultProfile?: string | null;
  } = {}
): Promise<NextResponse> {
  const publicDemo = isPublicDemo();
  if (publicDemo && (method !== "POST" || !/^\/v1\/events\/[^/]+\/ask$/.test(path))) {
    return publicDemoDenied();
  }

  const payload =
    publicDemo && typeof body === "object" && body !== null ? { ...body, use_llm: false } : body;
  const pipelineBase = getRuntimeEnv("PIPELINE_BASE_URL", "http://127.0.0.1:8000").replace(/\/+$/, "");
  const token = getRuntimeEnv("PIPELINE_API_TOKEN", "");
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  if (token) {
    headers.Authorization = `Bearer ${token}`;
  }
  if (!publicDemo && options.faultProfile) {
    headers["X-Fault-Profile"] = options.faultProfile;
  }
  const resp = await fetch(`${pipelineBase}${path}`, {
    method,
    headers,
    body: payload !== undefined ? JSON.stringify(payload) : undefined,
    cache: "no-store",
  });
  const data = await resp.json().catch(() => ({ message: "Pipeline 响应非 JSON" }));
  if (resp.ok && options.invalidateCache !== false) {
    if (options.invalidatePrefixes && options.invalidatePrefixes.length > 0) {
      for (const prefix of options.invalidatePrefixes) {
        invalidateCacheByPrefix(prefix);
      }
    } else {
      invalidateAllReadCache();
    }
  }
  return NextResponse.json(data, { status: resp.status });
}
