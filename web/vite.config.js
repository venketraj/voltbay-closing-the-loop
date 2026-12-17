import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
// During development, API calls go to the Python server on port 8080.
export default defineConfig({ plugins: [react()], server: { proxy: { "/api": "http://localhost:8080" } } });
