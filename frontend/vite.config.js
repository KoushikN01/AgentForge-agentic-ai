import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Dev server on 5173 (matches the backend's default CORS allow-list -
// see backend/app/api/app_factory.py).
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: process.env.CODESPACES === "true" ? {
      "/api": { target: "http://127.0.0.1:8000", rewrite: path => path.slice(4) },
    } : undefined,
  },
});
