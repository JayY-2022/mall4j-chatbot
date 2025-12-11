import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  server: {
    host: "0.0.0.0", // 允许外部访问（K8s pod 需要）
    port: 5174,
    // 在 K8s 环境中，允许所有 host（通过 nip.io 等动态域名访问）
    // 生产环境建议使用严格的白名单
    strictPort: true, // 强制使用指定端口，如果被占用则报错而不是自动切换
    allowedHosts: [
      "localhost",
      ".localhost",
      ".nip.io", // 允许所有 nip.io 子域名（匹配如 iflhchsgrfck.14.18.243.170.nip.io）
      ".local", // 允许本地开发域名
    ],
    // 或者允许所有 host（开发环境，K8s pod 中更灵活）
    // 注意：生产环境应使用严格的白名单
    hmr: {
      // HMR 在 K8s 中可能需要特殊配置
      clientPort: 5174,
    },
    proxy: {
      "/api": {
        // 从环境变量读取后端地址，默认 localhost:8000
        target: process.env.VITE_BACKEND_URL || "http://localhost:8000",
        changeOrigin: true,
        secure: false, // 如果使用自签名证书
        // K8s 环境中可能需要配置超时
        timeout: 300000, // 5 分钟，支持长时间流式响应
      }
    }
  }
});
