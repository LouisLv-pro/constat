import { useEffect, useRef, useState } from "react";
import { LignesCompteRendu } from "@/features/parametres/LignesCompteRendu";
import { lignesCompteRendu } from "@/features/parametres/qualite";
import {
  deposerSurAccueil,
  suiteDeDepotAccueil,
  type SuiteDepot,
} from "@/features/projets/accueil";
import {
  decrireVoileDepot,
  deposerFichiersPartout,
  nomsDepuisTypes,
  type CompteRenduDepotPartout,
  type EtatVoileDepot,
} from "@/lib/depotPartout";
import { dialogueOuvertDansDom } from "@/lib/dialogues";
import type { FicheProjet } from "@/lib/projets";
import { creerCompteurSurvol, peutDeposer } from "./gardeDepot";
import { enregistrerOuvertureDepot } from "./pontDepot";
import { classes, focusRing, messageErreur } from "@/lib/ui";
import { useSortie } from "@/lib/useSortie";

interface Props {
  /** Projet ouvert ; `null` sur l'accueil. */
  projet: string | null;
  /** Un tour est en cours : le dépôt reste permis, la source entre dans la tête au tour suivant. */
  tourEnCours?: boolean;
  /** Accueil : un projet vient d'être créé depuis le fichier lâché (spec 45). */
  onProjetCree: (fiche: FicheProjet, suite: SuiteDepot) => void;
  /** Projet : des fichiers viennent d'être déposés, le projet doit être relu. */
  onDepose: () => void;
  /** Projet : les fichiers lâchés sont joints au message, sans être déposés (spec 91). */
  onJoindre: (fichiers: File[]) => void;
}

function porteDesFichiers(event: DragEvent): boolean {
  return event.dataTransfer?.types.includes("Files") ?? false;
}

/**
 * Spec 49, « Dépôt partout » : un fichier lâché n'importe où dans la fenêtre. Un voile dit ce qui va
 * se passer pendant le survol. Sur l'accueil, le fichier est déposé ; dans un projet, il est joint au
 * message (spec 91). Le sélecteur (palette, état vide) dépose tout de suite, par les mêmes fonctions
 * que les boutons (le serveur fait les contrôles). Les zones de dépôt propres (Sources, accueil, marque) gardent la
 * main : elles arrêtent l'événement (`preventDefault`), cette zone-ci n'y touche pas.
 */
export function DepotFenetre({
  projet,
  tourEnCours = false,
  onProjetCree,
  onDepose,
  onJoindre,
}: Props) {
  const [voile, setVoile] = useState<EtatVoileDepot | null>(null);
  const [comptes, setComptes] = useState<CompteRenduDepotPartout[] | null>(null);
  const [occupe, setOccupe] = useState(false);
  const { rendu, sortie } = useSortie(
    occupe ? ("occupe" as const) : comptes && comptes.length > 0 ? comptes : null,
    150,
  );
  // Vrai dès le lâcher (avant le rendu) : un second lâcher pendant le dépôt ne dépose rien.
  const enCours = useRef(false);
  // Le seul champ fichier de l'interface : boutons et palette l'ouvrent par `ouvrirSelecteurDepot`.
  const champ = useRef<HTMLInputElement>(null);
  // Les gestionnaires, posés une fois, lisent toujours les dernières valeurs.
  const dernier = useRef({ projet, tourEnCours, onProjetCree, onDepose, onJoindre });
  useEffect(() => {
    dernier.current = { projet, tourEnCours, onProjetCree, onDepose, onJoindre };
  });
  const deposerRef = useRef<(fichiers: File[]) => Promise<void>>(() => Promise.resolve());
  useEffect(
    () => enregistrerOuvertureDepot(() => (enCours.current ? undefined : champ.current?.click())),
    [],
  );

  useEffect(() => {
    const survol = creerCompteurSurvol();
    let veille: ReturnType<typeof setTimeout> | undefined;

    async function deposer(fichiers: File[]) {
      if (enCours.current) return;
      const {
        projet: courant,
        tourEnCours: enTour,
        onProjetCree: creer,
        onDepose: relire,
      } = dernier.current;
      enCours.current = true;
      setOccupe(true);
      try {
        if (courant) {
          const resultat = await deposerFichiersPartout(courant, fichiers, {
            tourEnCours: enTour,
          });
          setComptes(resultat.comptes);
          relire();
        } else {
          const { projet: fiche, comptes: rendu } = await deposerSurAccueil(fichiers);
          setComptes(null);
          creer(fiche, suiteDeDepotAccueil(fichiers, rendu));
        }
      } catch (e) {
        setComptes(
          fichiers.map((f) => ({
            fichier: f.name,
            destination: "refuse",
            ajoute: false,
            message: messageErreur(e),
          })),
        );
      } finally {
        enCours.current = false;
        setOccupe(false);
      }
    }
    deposerRef.current = deposer;

    function masquerVoile() {
      clearTimeout(veille);
      survol.reinitialiser();
      setVoile(null);
    }
    function surSurvol(event: DragEvent) {
      if (!porteDesFichiers(event)) return;
      // Une zone de dépôt propre (Sources, accueil, marque) a déjà pris l'événement.
      if (event.defaultPrevented) {
        masquerVoile();
        return;
      }
      event.preventDefault();
      // Pendant un dépôt ou derrière une boîte de dialogue : pas de voile, rien ne sera déposé.
      if (!peutDeposer({ occupe: enCours.current, dialogueOuvert: dialogueOuvertDansDom() })) {
        masquerVoile();
        return;
      }
      const types = [...(event.dataTransfer?.items ?? [])].map((item) => item.type);
      setVoile(
        decrireVoileDepot(nomsDepuisTypes(types), dernier.current.projet ? "projet" : "accueil"),
      );
      // `dragover` se répète tant que le survol dure : sans lui, le voile est resté orphelin
      // (sortie ratée, glisser annulé).
      clearTimeout(veille);
      veille = setTimeout(masquerVoile, 600);
    }
    function surEntree(event: DragEvent) {
      if (porteDesFichiers(event)) survol.entrer();
      surSurvol(event);
    }
    function surSortie(event: DragEvent) {
      if (!porteDesFichiers(event)) return;
      const hors =
        event.relatedTarget === null &&
        (event.clientX <= 0 ||
          event.clientY <= 0 ||
          event.clientX >= window.innerWidth ||
          event.clientY >= window.innerHeight);
      if (survol.sortir(hors)) masquerVoile();
    }
    function surDepot(event: DragEvent) {
      if (!porteDesFichiers(event)) return;
      masquerVoile();
      if (event.defaultPrevented) return;
      // Le fichier est toujours pris : sinon le navigateur l'ouvrirait à la place de l'interface.
      event.preventDefault();
      if (!peutDeposer({ occupe: enCours.current, dialogueOuvert: dialogueOuvertDansDom() })) {
        return;
      }
      const fichiers = [...(event.dataTransfer?.files ?? [])];
      if (fichiers.length === 0) return;
      if (dernier.current.projet) dernier.current.onJoindre(fichiers);
      else void deposer(fichiers);
    }

    window.addEventListener("dragenter", surEntree);
    window.addEventListener("dragover", surSurvol);
    window.addEventListener("dragleave", surSortie);
    window.addEventListener("drop", surDepot);
    window.addEventListener("dragend", masquerVoile);
    return () => {
      clearTimeout(veille);
      window.removeEventListener("dragend", masquerVoile);
      window.removeEventListener("dragenter", surEntree);
      window.removeEventListener("dragover", surSurvol);
      window.removeEventListener("dragleave", surSortie);
      window.removeEventListener("drop", surDepot);
    };
  }, []);

  return (
    <>
      <input
        ref={champ}
        type="file"
        multiple
        hidden
        tabIndex={-1}
        aria-label="Choisir des fichiers à déposer dans le projet"
        onChange={(event) => {
          const fichiers = [...(event.target.files ?? [])];
          event.target.value = "";
          if (fichiers.length > 0) void deposerRef.current(fichiers);
        }}
      />
      {voile ? (
        <div
          aria-hidden
          className="pointer-events-none fixed inset-0 z-50 grid place-items-center bg-canvas/80 p-6"
        >
          <p
            className={classes(
              "rounded-lg border-2 border-dashed bg-canvas px-8 py-6 text-center text-display-sm shadow-level-3",
              voile.accepte ? "border-ink text-ink" : "border-error-deep text-error-deep",
            )}
          >
            {voile.libelle}
          </p>
        </div>
      ) : null}
      {/* Région annoncée, toujours présente : le compte rendu est lu à son arrivée. */}
      <div role="status" className="empty:hidden">
        {/* Spec 67 : « Dépôt en cours » et le compte rendu partagent un conteneur qui monte depuis
            le bas en 400 ms et repart par le même bord ; seul le texte se remplace, en fondu. */}
        {rendu !== null ? (
          <div
            inert={sortie}
            className={classes(
              "fixed right-4 bottom-4 z-40 max-w-sm rounded-md border border-hairline bg-canvas text-body-sm shadow-level-3",
              sortie
                ? "pointer-events-none animate-out duration-150 ease-out fill-mode-forwards fade-out-0 slide-out-to-bottom-full motion-reduce:animate-none"
                : "animate-in duration-400 ease-out fade-in-0 slide-in-from-bottom-full motion-reduce:animate-none",
            )}
          >
            <div
              key={rendu === "occupe" ? "occupe" : "comptes"}
              className="animate-in duration-150 ease-out fade-in-0 motion-reduce:animate-none"
            >
              {rendu === "occupe" ? (
                <p className="px-3 py-2 text-ink">Dépôt en cours…</p>
              ) : (
                <CompteRendu comptes={rendu} onFermer={() => setComptes(null)} />
              )}
            </div>
          </div>
        ) : null}
      </div>
    </>
  );
}

function CompteRendu({
  comptes,
  onFermer,
}: {
  comptes: CompteRenduDepotPartout[];
  onFermer: () => void;
}) {
  return (
    <div className="grid gap-2 p-3">
      <ul aria-label="Compte rendu du dépôt" className="grid gap-1">
        {comptes.map((c, rang) => (
          <li
            key={`${c.fichier}-${rang}`}
            className={classes(
              "break-words",
              c.ajoute || c.feuilles ? "text-body" : "text-error-deep",
            )}
          >
            <span className="font-medium">{c.fichier}</span> : {c.message}
            {c.feuilles ? " (dépose-le dans Sources pour choisir les feuilles)" : null}
            {c.compteRendu && lignesCompteRendu(c.compteRendu, []).length > 0 ? (
              <details className="mt-0.5 text-caption text-mute">
                <summary className={classes("cursor-pointer rounded-sm", focusRing)}>
                  Dérive et tests, détail
                </summary>
                <LignesCompteRendu lignes={lignesCompteRendu(c.compteRendu, [])} />
              </details>
            ) : null}
          </li>
        ))}
      </ul>
      <button
        type="button"
        onClick={onFermer}
        className={classes("justify-self-end rounded-sm px-2 text-body-sm-strong", focusRing)}
      >
        Fermer
      </button>
    </div>
  );
}
