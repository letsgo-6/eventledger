import { forwardToPipeline } from "@/lib/pipelineProxy";

export async function POST(
  _req: Request,
  { params }: { params: Promise<{ id: string }> }
) {
  const { id } = await params;
  return forwardToPipeline(`/v1/notices/${encodeURIComponent(id)}/read`, "POST", {}, {
    invalidatePrefixes: ["notices", "health_summary"],
  });
}
