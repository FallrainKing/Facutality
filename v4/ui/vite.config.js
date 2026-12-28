import { defineConfig } from "vite";
import vue from "@vitejs/plugin-vue";
import { cpSync } from "node:fs";
export default defineConfig({
  plugins: [
    vue(),
    {
      name: "pdfjs",
      writeBundle() {
        cpSync("../../web/vendor/pdfjs", "dist/pdfjs", { recursive: true });
      },
    },
  ],
});
