import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

const api = process.env.API_URL ?? "http://localhost:8000";

const proxy = {
  "/api": api,
  "/holds": api,
  "/webhooks": api,
  "/gateway": api,
  "/ws": { target: api, ws: true },
};

export default defineConfig({
  plugins: [react()],
  server: { port: 8080, proxy },
  preview: { port: 8080, proxy },
});
