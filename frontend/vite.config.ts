import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Build lands in ../static/dist; app.py serves /assets from there and / from index.html.
export default defineConfig({
  plugins: [react()],
  build: {
    outDir: "../static/dist",
    emptyOutDir: true,
    rollupOptions: {
      output: {
        manualChunks(id) {
          if (id.endsWith("/three/build/three.core.js")) return "three-core";
        },
      },
    },
  },
  server: {
    port: 5173,
    proxy: Object.fromEntries(["/api", "/docs", "/openapi.json"].map((path) => [path, "http://127.0.0.1:8000"])),
  },
});
