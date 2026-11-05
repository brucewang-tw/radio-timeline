import type { NextConfig } from "next";

/** 開發與 radio-web 同源代理：瀏覽器只打 /api/*，由 Next rewrite 到 FastAPI。 */
const apiOrigin = process.env.API_ORIGIN ?? "http://127.0.0.1:8000";

const nextConfig: NextConfig = {
  async rewrites() {
    return [
      {
        source: "/api/:path*",
        destination: `${apiOrigin}/api/:path*`,
      },
    ];
  },
};

export default nextConfig;
