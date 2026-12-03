import { NextRequest } from "next/server";
import { forwardToPipeline } from "@/lib/pipelineProxy";

export async function POST(req: NextRequest) {
  const body = await req.json();
  const isCommit = Boolean(body?.commit);
  const prefixes = isCommit
    ? [
        "events:",
        "all_events",
        "health_summary",
        "notices:",
        "watchlist",
        ...(body?.target_event_id ? [`event_detail:${String(body.target_event_id)}`] : []),
      ]
    : undefined;
  return forwardToPipeline(`/v1/ai/analyze`, "POST", body, {
    invalidateCache: isCommit,
    invalidatePrefixes: prefixes,
  });
}
