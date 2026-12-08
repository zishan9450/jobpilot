import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  reactStrictMode: true,
  poweredByHeader: false,
  // The dev-tools badge sits on top of page content at narrow widths.
  devIndicators: false,
};

export default nextConfig;
