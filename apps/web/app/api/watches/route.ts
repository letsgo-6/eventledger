import { NextRequest } from "next/server";
import { forwardToPipeline } from "@/lib/pipelineProxy";

export async function POST(req: NextRequest) {
  const body = await req.json();
  const targetId = typeof body?.target_id === "string" ? body.target_id : "";
  return forwardToPipeline(`/v1/watches`, "POST", body, {
    invalidatePrefixes: targetId
      ? [`event_detail:${targetId}`, "notices"]
      : ["event_detail:", "notices"],
  });
}

export async function DELETE(req: NextRequest) {
  const body = await req.json();
  const targetId = typeof body?.target_id === "string" ? body.target_id : "";
  return forwardToPipeline(`/v1/watches`, "DELETE", body, {
    invalidatePrefixes: targetId
      ? [`event_detail:${targetId}`, "notices"]
      : ["event_detail:", "notices"],
  });
}
