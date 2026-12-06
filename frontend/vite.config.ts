import path from "node:path"
import tailwindcss from "@tailwindcss/vite"
import react from "@vitejs/plugin-react"
import { defineConfig } from "vite"

// 构建产物直接落 FastAPI 静态目录（fpk 打包走 git 载荷，产物随仓库提交）
export default defineConfig({
  // 相对 base：同一份产物同时服务端口面（/）与网关面（/app/font-service/）
  base: "./",
  plugins: [react(), tailwindcss()],
  resolve: {
    alias: { "@": path.resolve(import.meta.dirname, "./src") },
  },
  build: {
    outDir: "../src/font_service/web/static",
    emptyOutDir: true,
    rollupOptions: {
      input: {
        main: path.resolve(import.meta.dirname, "index.html"),
        callback: path.resolve(import.meta.dirname, "auth-callback.html"),
      },
    },
  },
  server: {
    proxy: {
      "/api": "http://127.0.0.1:9480",
      "/css": "http://127.0.0.1:9480",
      "/css2": "http://127.0.0.1:9480",
      "/file": "http://127.0.0.1:9480",
      "/healthz": "http://127.0.0.1:9480",
    },
  },
})
