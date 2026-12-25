import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
  plugins: [react()],
  build: {
    outDir: "../src/theworker_harness/web/static",
    emptyOutDir: true,
    // The content security policy allows no inline script, so no inline preload helper either.
    modulePreload: { polyfill: false },
    assetsInlineLimit: 0,
  },
});
