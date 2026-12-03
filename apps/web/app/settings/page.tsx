import { notFound } from "next/navigation";
import { DemoSettings } from "@/components/DemoSettings";
import { isPublicDemo } from "@/lib/publicDemo";

export const dynamic = "force-dynamic";

export default function DemoSettingsPage() {
  if (!isPublicDemo()) notFound();
  return <DemoSettings />;
}
