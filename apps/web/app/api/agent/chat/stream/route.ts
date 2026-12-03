import { NextRequest } from "next/server";
import { getRuntimeEnv } from "@/lib/envSettings";

export const dynamic = "force-dynamic";

export async function POST(req: NextRequest) {
  const body = await req.json();
  const pipelineBase = getRuntimeEnv("PIPELINE_BASE_URL", "http://127.0.0.1:8000").replace(/\/+$/, "");
  const token = getRuntimeEnv("PIPELINE_API_TOKEN", "");
  const faultProfile = req.headers.get("x-fault-profile");

  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    Accept: "text/event-stream",
  };
  if (token) {
    headers.Authorization = `Bearer ${token}`;
  }
  if (faultProfile) {
    headers["X-Fault-Profile"] = faultProfile;
  }

  const upstream = await fetch(`${pipelineBase}/v1/agent/chat/stream`, {
    method: "POST",
    headers,
    body: JSON.stringify(body),
    cache: "no-store",
  });

  if (!upstream.ok || !upstream.body) {
    const errPayload = await upstream.text().catch(() => "流式接口响应失败");
    return new Response(errPayload, {
      status: upstream.status || 502,
      headers: { "Content-Type": "application/json; charset=utf-8" },
    });
  }

  return new Response(upstream.body, {
    status: 200,
    headers: {
      "Content-Type": "text/event-stream; charset=utf-8",
      "Cache-Control": "no-cache, no-transform",
      Connection: "keep-alive",
      "X-Accel-Buffering": "no",
    },
  });
}
