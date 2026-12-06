import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
  plugins: [react()],
  // Allow importing the shared ../contracts package.
  server: { fs: { allow: [".."] } },
});
