import { NextRequest } from "next/server";
import { forwardToPipeline } from "@/lib/pipelineProxy";

export async function POST(
  req: NextRequest,
  context: { params: Promise<{ id: string }> }
) {
  const { id } = await context.params;
  const body = await req.json();
  const fault = req.headers.get("x-fault-profile");
  return forwardToPipeline(`/v1/events/${encodeURIComponent(id)}/ask`, "POST", body, {
    invalidateCache: false,
    faultProfile: fault,
  });
}
