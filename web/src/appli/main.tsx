import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import Appli from "./Appli";
import "./appli.css";

createRoot(document.getElementById("racine")!).render(
  <StrictMode>
    <Appli />
  </StrictMode>,
);

// Installation sur l'écran d'accueil (version construite seulement : en développement, un
// cache gênerait les rechargements).
if (import.meta.env.PROD && "serviceWorker" in navigator) {
  void navigator.serviceWorker.register("/appli/sw.js", { scope: "/appli/" });
}
