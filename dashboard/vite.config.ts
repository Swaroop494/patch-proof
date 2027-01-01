import { readdirSync, readFileSync } from "node:fs";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";
import { mockApi } from "./mock/plugin.ts";

/** The landing page draws the demo shop from its real files: for each, the mean line length of every five lines. */
function shopFiles() {
  const app = new URL("../shop/app/", import.meta.url);
  return Object.fromEntries(["orders", "catalog", "inventory", "payments", "provider"].map((id) => [id,
    readdirSync(new URL(`${id}/`, app)).filter((f) => f.endsWith(".py")).sort()
      .map((f) => readFileSync(new URL(`${id}/${f}`, app), "utf8").trimEnd().split(/\r?\n/))
      .filter((lines) => lines.length > 3)
      .map((lines) => Array.from({ length: Math.ceil(lines.length / 5) }, (_, i) => {
        const part = lines.slice(i * 5, i * 5 + 5);
        return Math.round(part.reduce((sum, l) => sum + l.length, 0) / part.length);
      }))]));
}

export default defineConfig(({ mode, command }) => ({
  plugins: [react(), command === "serve" && mode === "mock" && mockApi()],
  define: { __SHOP_FILES__: JSON.stringify(shopFiles()) },
  server: { proxy: mode === "mock" ? undefined : { "/api": "http://127.0.0.1:8400" } },
  // three is one lazy chunk of about 900 kB; splitting it further would not load anything sooner
  build: { chunkSizeWarningLimit: 1000 },
}));
