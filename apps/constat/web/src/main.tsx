import { StrictMode, Suspense, lazy } from "react";
import { createRoot } from "react-dom/client";
import { TooltipProvider } from "@/components/ui/tooltip";
import { verifierAdresseDesFlux } from "@/lib/flux";
import { initialiserTheme } from "@/lib/theme";
import App from "./App";
import "./index.css";

// Spec 55 : galerie de la visionneuse, en développement seulement (absente de l'assemblage).
const Galerie = import.meta.env.DEV
  ? lazy(() => import("./features/visionneuse/galerie/Galerie"))
  : null;
// Spec 112 : celle des tableaux de bord, de même.
const GalerieTableaux = import.meta.env.DEV
  ? lazy(() => import("./features/tableaux-de-bord/galerie/GalerieTableaux"))
  : null;

// Spec 48 : pose la classe `dark` avant le premier rendu pour éviter un éclair clair.
initialiserTheme();

const root = document.getElementById("root");
if (!root) throw new Error("élément #root introuvable dans index.html");

// Une conversation s'ouvre dès le premier rendu, et garde l'adresse qu'elle a trouvée.
await verifierAdresseDesFlux();
createRoot(root).render(
  <StrictMode>
    {/* Spec 68 : un seul fournisseur d'infobulles, pour le délai partagé entre voisines. */}
    <TooltipProvider>
      {Galerie && window.location.pathname === "/galerie" ? (
        <Suspense fallback={null}>
          <Galerie />
        </Suspense>
      ) : GalerieTableaux && window.location.pathname === "/galerie-tableaux" ? (
        <Suspense fallback={null}>
          <GalerieTableaux />
        </Suspense>
      ) : (
        <App />
      )}
    </TooltipProvider>
  </StrictMode>,
);
