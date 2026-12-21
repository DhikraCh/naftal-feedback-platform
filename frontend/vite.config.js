import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// The browser calls /api/... on the Vite server, which forwards it to FastAPI (no CORS trouble in dev).
export default defineConfig({
  plugins: [react()],
  server: { port: 5173, proxy: { "/api": "http://127.0.0.1:8000" } },
});