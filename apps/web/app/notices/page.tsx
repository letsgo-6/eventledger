import { HealthBar } from "@/components/HealthBar";
import { NoticeListClient } from "@/components/NoticeListClient";
import { getHealthSummary, listNotices } from "@/lib/queries";
import { isPublicDemo } from "@/lib/publicDemo";

export const dynamic = "force-dynamic";

export default async function NoticesPage() {
  const publicDemo = isPublicDemo();
  const [health, data] = await Promise.all([
    getHealthSummary(),
    listNotices(false),
  ]);

  const hasSystemFailure =
    health.failedFetchCount > 0 || health.latestRun?.status === "failed";

  return (
    <div className="space-y-5">
      {hasSystemFailure && <HealthBar health={health} />}

      <div>
        <h1 className="text-xl font-semibold text-zinc-900 tracking-tight">
          变更中心与异动追踪
        </h1>
        <p className="mt-0.5 text-xs text-zinc-500">
          {publicDemo ? "查看虚构事件的状态翻转、否认与更正，同一案例保留最新通知。" : "汇总状态翻转、官方否认、更正与开放冲突，24 小时同事件自动合并"}
        </p>
      </div>

      <NoticeListClient
        initialNotices={data.notices}
        initialUnreadCount={data.unreadCount}
        publicDemo={publicDemo}
      />
    </div>
  );
}
