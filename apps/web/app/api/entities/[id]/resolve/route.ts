import { NextRequest } from "next/server";
import { forwardToPipeline } from "@/lib/pipelineProxy";

export async function POST(
  req: NextRequest,
  context: { params: Promise<{ id: string }> }
) {
  const { id } = await context.params;
  const body = await req.json();
  return forwardToPipeline(`/v1/entities/${encodeURIComponent(id)}/resolve`, "POST", body);
}
