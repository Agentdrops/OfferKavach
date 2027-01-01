import type { NextConfig } from "next";
import path from "node:path";

const nextConfig: NextConfig = {
  // The Docker image copies `.next/standalone`, so this must stay.
  output: "standalone",
  // Keep tracing and module resolution inside this folder even though the
  // repository root holds other projects.
  outputFileTracingRoot: path.resolve(process.cwd()),
  turbopack: { root: path.resolve(process.cwd()) },
  poweredByHeader: false,
  reactStrictMode: true,
  async headers() {
    return [
      {
        source: "/:path*",
        headers: [
          { key: "X-Content-Type-Options", value: "nosniff" },
          { key: "X-Frame-Options", value: "DENY" },
          { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
        ],
      },
    ];
  },
};

export default nextConfig;
