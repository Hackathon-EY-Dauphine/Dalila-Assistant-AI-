import { resolve } from "node:path";
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import basicSsl from "@vitejs/plugin-basic-ssl";

const apiUrl = process.env.SAWTI_API_URL ?? "http://localhost:8000";

// Le micro n'est permis qu'en HTTPS (ou sur localhost). Pour tester depuis un téléphone
// (https://IP-DU-PC:5173), mettre SAWTI_WEB_HTTPS=1 : certificat de développement auto-signé,
// le navigateur affiche un avertissement à accepter une fois. Démo seulement.
const https = process.env.SAWTI_WEB_HTTPS === "1";

export default defineConfig({
  plugins: [react(), ...(https ? [basicSsl()] : [])],
  // Deux entrées : la démo de l'équipe (/) et l'application des femmes (/appli/).
  build: {
    rollupOptions: {
      input: { demo: resolve(__dirname, "index.html"), appli: resolve(__dirname, "appli/index.html") },
    },
  },
  server: {
    host: true,
    port: 5173,
    proxy: {
      "/api": apiUrl,
      "/health": apiUrl,
      "/ws": { target: apiUrl.replace(/^http/, "ws"), ws: true },
    },
  },
});
