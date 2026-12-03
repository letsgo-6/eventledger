import { forwardToPipeline } from "@/lib/pipelineProxy";

export async function POST() {
  return forwardToPipeline(`/v1/notices/read-all`, "POST", {});
}
