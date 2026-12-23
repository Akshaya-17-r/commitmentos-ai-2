import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";
import basicSsl from "@vitejs/plugin-basic-ssl";
import { fileURLToPath, URL } from "node:url";

// The browser talks only to localhost:5173; /api is passed on to the FastAPI server on port 8000,
// so the sign-in cookie stays on one origin.
export default defineConfig({
  // Phone mode only: a certificate made on this computer, because phones install apps only over HTTPS.
  plugins: [react(), tailwindcss(), ...(process.env.COS_PHONE === "1" ? [basicSsl({ name: "commitmentos-local" })] : [])],
  resolve: { alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) } },
  // xfwd passes the caller's address on, so sign-in limits count each phone or laptop separately.
  server: { port: 5173, strictPort: true, proxy: { "/api": { target: "http://127.0.0.1:8000", changeOrigin: false, xfwd: true } } },
  // "npm run phone": the built app over HTTPS on your Wi-Fi, so a phone can open and install it.
  preview: { port: 5174, strictPort: true, proxy: { "/api": { target: "http://127.0.0.1:8000", changeOrigin: false, xfwd: true } } },
});
