import React from "react";
import { AgentChatWorkspace } from "@/components/AgentChatWorkspace";
import { isPublicDemo } from "@/lib/publicDemo";

export default function HomePage() {
  return <AgentChatWorkspace publicDemo={isPublicDemo()} />;
}
