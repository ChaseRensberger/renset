import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";
import { readFileSync } from "node:fs";
import { createHash } from "node:crypto";
import { packages } from "./src/release.js";

export default defineConfig(({ command }) => ({
  plugins: [react(), tailwindcss()],
  define: {
    "import.meta.env.LOCAL_ARCHIVES":
      command === "serve" && process.env.RENSET_LOCAL_RELEASE === "1"
        ? packages.map(({ file: name }) => {
            const bytes = readFileSync(`public/fonts/${name}`);
            return {
              name,
              size: bytes.length,
              digest: `sha256:${createHash("sha256").update(bytes).digest("hex")}`,
            };
          })
        : null,
  },
  build: { copyPublicDir: false },
}));
