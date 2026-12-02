import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

export default defineConfig({
  plugins: [react()],
  // In `npm run dev`, API calls go to the running compose stack.
  server: { proxy: { "/api": "http://localhost:8080" } },
  test: { environment: "jsdom" },
});
