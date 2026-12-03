import { notFound } from "next/navigation";
import { EventDetailWorkspace } from "@/components/EventDetailWorkspace";
import { isPublicDemo } from "@/lib/publicDemo";
import { HealthBar } from "@/components/HealthBar";
import { getEventDetail, getHealthSummary } from "@/lib/queries";

export const dynamic = "force-dynamic";

export default async function EventDetailPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = await params;
  const eventId = decodeURIComponent(id);
  const [health, detail] = await Promise.all([
    getHealthSummary(),
    getEventDetail(eventId),
  ]);

  if (!detail) {
    notFound();
  }

  return (
    <div className="space-y-5">
      <HealthBar health={health} />
      <EventDetailWorkspace detail={detail} publicDemo={isPublicDemo()} />
    </div>
  );
}
