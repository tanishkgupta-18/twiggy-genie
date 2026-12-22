import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  poweredByHeader: false,
  devIndicators: false,
  agentRules: false,
  experimental: {
    agentUpgrade: false,
    mcpServer: false,
  },
};

export default nextConfig;
