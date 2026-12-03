import { NextRequest } from "next/server";
import { forwardToPipeline } from "@/lib/pipelineProxy";

export async function POST(req: NextRequest) {
  const body = await req.json();
  const faultProfile = req.headers.get("x-fault-profile");
  return forwardToPipeline("/v1/agent/chat", "POST", body, {
    invalidateCache: false,
    faultProfile,
  });
}
