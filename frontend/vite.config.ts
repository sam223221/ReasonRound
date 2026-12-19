import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
export default defineConfig({
  plugins: [react()],
  build: { chunkSizeWarningLimit: 400 },
  server: {
    port: 5173,
    strictPort: true,
    // ws: the live drawing's WebSocket (/api/live) goes through the same proxy.
    proxy: { "/api": { target: process.env.LEAGUE_API || "http://127.0.0.1:8000", ws: true } },
  },
});
