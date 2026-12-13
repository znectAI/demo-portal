/// <reference types="vitest/config" />
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      "/ui/api": process.env.VITE_BFF_ORIGIN ?? "http://localhost:8000",
    },
  },
  test: {
    environment: "jsdom",
    setupFiles: ["src/test/setup.ts"],
    // Process CSS in tests so `import css from "./booking.css?raw"` (styles/booking.test.ts)
    // returns the file's text instead of Vitest's default empty CSS stub.
    css: true,
  },
});
