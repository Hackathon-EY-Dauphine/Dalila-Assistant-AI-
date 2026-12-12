import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

const apiUrl = process.env.SAWTI_API_URL ?? "http://localhost:8000";

export default defineConfig({
  plugins: [react()],
  server: {
    host: true,
    port: 5173,
    proxy: {
      "/api": apiUrl,
      "/health": apiUrl,
      "/ws": { target: apiUrl.replace(/^http/, "ws"), ws: true },
    },
  },
});
