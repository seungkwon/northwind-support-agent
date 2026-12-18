import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  /* config options here */
  // The UI is fully client-driven (live agent stream), so no Cache Components.
  cacheComponents: false,
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
};

export default nextConfig;
