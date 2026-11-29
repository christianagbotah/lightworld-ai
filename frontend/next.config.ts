import type { NextConfig } from 'next';

const nextConfig: NextConfig = {
  reactStrictMode: true,
  // DIRECTIVE 006 Task 6: standalone output for the production container
  // image (Dockerfile.frontend). Local dev is unaffected.
  output: 'standalone',
};

export default nextConfig;
