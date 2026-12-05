import type { NextConfig } from "next";

/**
 * Same-site API proxy. When API_PROXY_TARGET is set (e.g. the Railway backend
 * URL), the browser calls this site's own /api/* and Next forwards it to the
 * backend. Every cookie (session + OAuth state) is then first-party, so
 * browsers that block third-party cookies (Safari, every iOS browser, Brave,
 * private windows) can still sign in. Unset: the client calls
 * NEXT_PUBLIC_API_URL directly, as before (local dev).
 */
const apiProxyTarget = process.env.API_PROXY_TARGET?.replace(/\/$/, "");

const nextConfig: NextConfig = {
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
  // tells the client bundle to use relative /api URLs (see lib/api/client.ts)
  env: { NEXT_PUBLIC_API_PROXY: apiProxyTarget ? "1" : "" },
  async rewrites() {
    if (!apiProxyTarget) return [];
    return [{ source: "/api/:path*", destination: `${apiProxyTarget}/api/:path*` }];
  },
};

export default nextConfig;
