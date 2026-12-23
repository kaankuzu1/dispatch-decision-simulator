import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

export default defineConfig({
  plugins: [react()],
  server: { port: 5173, proxy: { "/api": "http://127.0.0.1:8470" } },
  build: { chunkSizeWarningLimit: 2000 },
  test: { environment: "node" },
});
