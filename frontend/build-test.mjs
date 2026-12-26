import { build } from "vite";

process.env.VITE_API_URL = "http://tamam.test/api";
await build({
  envFile: false,
  build: { outDir: "node_modules/.tamam-test", emptyOutDir: true },
  logLevel: "warn",
});
