import { resolve } from "node:path"
import tailwindcss from "@tailwindcss/vite"
import react from "@vitejs/plugin-react"
import { defineConfig } from "vite"

const api = process.env.MB_API_URL ?? "http://localhost:8000"

// https://vite.dev/config/
export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: {
    alias: {
      "@": resolve(import.meta.dirname, "./src"),
    },
  },
  server: {
    port: 5173,
    proxy: {
      "/api": { target: api, changeOrigin: false, ws: true },
      "/agent": { target: api },
      "/serving": { target: api },
      "/mlflow": { target: api },
    },
  },
  build: {
    chunkSizeWarningLimit: 900,
    rolldownOptions: {
      onLog(level, log, handler) {
        // react-compiler-runtime ships a "use no memo" directive that bundling drops on purpose
        if (
          log.code === "MODULE_LEVEL_DIRECTIVE" &&
          log.id?.includes("react-compiler-runtime")
        )
          return
        handler(level, log)
      },
    },
  },
})
