import { NextRequest } from "next/server";
import { getRuntimeEnv } from "@/lib/envSettings";
import { isPublicDemo } from "@/lib/publicDemo";

export const dynamic = "force-dynamic";

export async function POST(req: NextRequest) {
  const requestBody = await req.json();
  const publicDemo = isPublicDemo();
  const body = publicDemo
    ? {
        message: requestBody?.message,
        project_id: requestBody?.project_id,
        mode: "qa",
        workflow_id: requestBody?.workflow_id === "daily_briefing" ? "daily_briefing" : "rumor_vs_official",
        thscode: requestBody?.thscode,
        use_llm: false,
      }
    : requestBody;
  const pipelineBase = getRuntimeEnv("PIPELINE_BASE_URL", "http://127.0.0.1:8000").replace(/\/+$/, "");
  const token = getRuntimeEnv("PIPELINE_API_TOKEN", "");
  const faultProfile = publicDemo ? null : req.headers.get("x-fault-profile");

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
