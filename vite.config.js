import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// The built pages go to ./public, which the Worker serves.
export default defineConfig({ root: "web", plugins: [react()], build: { outDir: "../public", emptyOutDir: true } });
