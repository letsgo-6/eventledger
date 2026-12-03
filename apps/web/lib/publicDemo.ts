import { NextResponse } from "next/server";

export function isPublicDemo(): boolean {
  return process.env.EVENTLEDGER_PUBLIC_DEMO?.trim().toLowerCase() === "true";
}

export function publicDemoDenied(): NextResponse {
  return NextResponse.json(
    {
      code: "PUBLIC_DEMO_READ_ONLY",
      message: "公开演示仅支持浏览和离线证据问答。",
      detail: null,
      degraded: [],
      retryable: false,
    },
    { status: 403 },
  );
}
