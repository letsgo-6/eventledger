import { existsSync } from "node:fs";
import { resolve } from "node:path";
import type { NextConfig } from "next";

const hasPrivateFixtures = existsSync(resolve("../../data/curated_events.json"));

const nextConfig: NextConfig = {
  reactStrictMode: true,
  env: {
    NEXT_PUBLIC_EVENTLEDGER_SYNTHETIC_DEMO: String(!hasPrivateFixtures),
  },
};

export default nextConfig;
