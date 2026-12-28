import path from "node:path";
import { fileURLToPath } from "node:url";

const currentDir = path.dirname(fileURLToPath(import.meta.url));

/** @type {import('next').NextConfig} */
const nextConfig = {
  output: "standalone",
  reactStrictMode: true,
  // 避免上层目录存在其他 lockfile 时 Next.js 推断错 workspace root
  outputFileTracingRoot: currentDir,
};

export default nextConfig;
