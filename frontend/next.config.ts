import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // The screenshot harness uses a private per-run cache so a previous
  // NEXT_PUBLIC_API_BASE_URL cannot leak into freshly captured pages.
  distDir: process.env.NEXT_DIST_DIR ?? ".next",
};

export default nextConfig;
