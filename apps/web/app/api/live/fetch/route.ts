import { NextRequest } from "next/server";
import { forwardToPipeline } from "@/lib/pipelineProxy";

export async function POST(req: NextRequest) {
  const body = await req.json();
  return forwardToPipeline("/v1/live/fetch", "POST", body, {
    invalidateCache: false,
  });
}
