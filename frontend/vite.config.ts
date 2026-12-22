import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";
import { fileURLToPath, URL } from "node:url";

// The browser talks only to localhost:5173; /api is passed on to the FastAPI server on port 8000,
// so the sign-in cookie stays on one origin.
export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: { alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) } },
  server: { port: 5173, strictPort: true, proxy: { "/api": { target: "http://127.0.0.1:8000", changeOrigin: false } } },
});
