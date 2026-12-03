import { NextRequest, NextResponse } from "next/server";
import { getHealthSummary, warmupCoreReadCache } from "@/lib/queries";

export const dynamic = "force-dynamic";

export async function GET(req: NextRequest) {
  try {
    const waitAllDetails = req.nextUrl.searchParams.get("wait") === "1";
    await warmupCoreReadCache({ waitAllDetails });
    const summary = await getHealthSummary();
    return NextResponse.json({
      ok: true,
      role: "readonly_web",
      warmed: true,
      waitAllDetails,
      ...summary,
    });
  } catch (err) {
    return NextResponse.json(
      {
        code: "NOT_FOUND",
        message: "只读数据库连接失败",
        detail: err instanceof Error ? err.message : String(err),
        degraded: [{ capability: "web_readonly_db", reason: "DB_UNAVAILABLE" }],
        retryable: true,
      },
      { status: 503 }
    );
  }
}
