import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// The backend (FastAPI) runs on port 8000; the frontend calls it directly
// (CORS is enabled on the API), so no proxy config is needed.
export default defineConfig({
  plugins: [react()],
  server: { port: 5173 },
});
