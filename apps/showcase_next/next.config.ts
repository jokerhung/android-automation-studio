import type { NextConfig } from 'next';
import path from 'node:path';

const nextConfig: NextConfig = {
  output: 'export',
  trailingSlash: true,
  images: { unoptimized: true },
  poweredByHeader: false,
  reactStrictMode: true,
  webpack: config => {
    // Not exported by the package; needed by features/device-live/mse-keyframe-fix.ts.
    config.resolve.alias['hub-client-mse-player'] = path.resolve('node_modules/@expo/hub-client/dist/mse-player.mjs');
    return config;
  },
};

export default nextConfig;
