import { useEffect, useRef, useState } from "react";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import {
  definirSensibilite,
  diagnostiquer,
  listerModeles,
  type Controle,
  type ListeModeles,
  type ProjetOuvert,
} from "@/lib/projets";
import { Switch } from "@/components/ui/switch";
import { messageErreur } from "@/lib/ui";
import { origineModele } from "@/features/chat/selecteurModele";
import { defautAChoisir } from "@/features/modeleDefaut/modeleDefaut";
import {
  creerBasculeSensibilite,
  sortiesDuPoste,
  type AttenteConfirmationSensibilite,
  type BasculeSensibilite,
} from "./confidentialite";
import { ExportProjet } from "./ExportProjet";
import { Chargement } from "./Chargement";

interface Props {
  projet: ProjetOuvert;
  onChange: () => Promise<void>;
}

const CHAMPS_MASQUES_LANGSMITH = ["contenu_b64", "html"];

const NOMS_FOURNISSEURS: Record<string, string> = {
  openrouter: "OpenRouter",
  deepseek: "DeepSeek",
};

function fournisseurDe(idModele: string): string {
  const prefixe = idModele.split(":")[0] ?? "";
  return NOMS_FOURNISSEURS[prefixe] ?? (prefixe || "inconnu");
}

/**
 * Rubrique « Confidentialité » (spec 34) : interrupteur « Projet sensible », liste de ce qui
 * sort du poste pour ce projet, et confirmation avant de désactiver le mode sensible.
 */
export function RubriqueConfidentialite({ projet, onChange }: Props) {
  const [catalogue, setCatalogue] = useState<ListeModeles | null>(null);
  const [controles, setControles] = useState<Controle[] | null>(null);
  const [erreurChargement, setErreurChargement] = useState<string | null>(null);
  const [enregistrement, setEnregistrement] = useState(false);
  const [erreurAction, setErreurAction] = useState<string | null>(null);
  const [statut, setStatut] = useState("");
  const [attente, setAttente] = useState<AttenteConfirmationSensibilite | null>(null);

  const switchRef = useRef<HTMLButtonElement>(null);
  // Une machine par bascule, créée dans le gestionnaire ; elle applique par `appliquerRef`, relu à
  // la confirmation : jamais un projet ou un rappel périmé.
  const [bascule, setBascule] = useState<BasculeSensibilite | null>(null);
  const appliquerRef = useRef<(suivant: boolean) => void>(() => {});

  const sensible = projet.sensible ?? false;

  useEffect(() => {
    let actif = true;
    Promise.all([listerModeles(), diagnostiquer().catch(() => null)]).then(
      ([listeModeles, listeControles]) => {
        if (!actif) return;
        setCatalogue(listeModeles);
        setControles(listeControles);
      },
      (e: unknown) => {
        if (!actif) return;
        setErreurChargement(messageErreur(e));
      },
    );
    return () => {
      actif = false;
    };
  }, []);

  useEffect(() => {
    appliquerRef.current = (suivant: boolean) => {
      setEnregistrement(true);
      setErreurAction(null);
      setStatut("");
      void definirSensibilite(projet.id, suivant)
        .then(async () => {
          await onChange();
          setStatut(suivant ? "Mode projet sensible activé." : "Mode projet sensible désactivé.");
        })
        .catch((e: unknown) => {
          setErreurAction(messageErreur(e));
        })
        .finally(() => {
          setEnregistrement(false);
        });
    };
  }, [projet.id, onChange]);

  const idRetenu = catalogue
    ? origineModele({ projet: projet.modele, defaut: catalogue.defaut }).modele
    : (projet.modele ?? "");
  const entreeModele = catalogue?.modeles.find((m) => m.id === idRetenu);
  const modeleLocale = entreeModele?.locale ?? false;
  // Spec 94 : la valeur de repli du code n'est pas nommée tant que rien n'est choisi.
  const aChoisir = !projet.modele && defautAChoisir(catalogue);
  const fournisseur = aChoisir ? "à choisir" : fournisseurDe(idRetenu);

  // `diagnostiquer` renseigne Jev (clé + CONSTAT_DECISIONS_ACTIVES) et le traçage LangSmith
  // (`tracage_langsmith`, sur le contrôle des traces) ; « inconnu » tant qu'il n'est pas lu.
  const tracageLangsmith = controles?.find(
    (c) => typeof c.tracage_langsmith === "boolean",
  )?.tracage_langsmith;
  const controleJev = controles?.find((c) => c.id === "jev");
  const etatJev: "actif" | "coupe" | "inconnu" = controleJev
    ? controleJev.etat === "ok"
      ? "actif"
      : "coupe"
    : "inconnu";

  const sorties = sortiesDuPoste({
    modele: {
      id: idRetenu,
      nom: aChoisir ? "par défaut" : (entreeModele?.nom ?? idRetenu),
      fournisseur: aChoisir ? "fournisseur à choisir" : fournisseur,
      locale: modeleLocale,
    },
    // Sans état rendu par le serveur, on ne devine pas le traçage : il n'est pas listé.
    langsmith: { actif: tracageLangsmith === true, champsMasques: CHAMPS_MASQUES_LANGSMITH },
    jev: { actif: etatJev === "actif" },
  });

  function basculer() {
    const nouvelle = creerBasculeSensibilite((suivant) => {
      appliquerRef.current(suivant);
    });
    nouvelle.demander(sensible, !sensible, sorties);
    setBascule(nouvelle);
    setAttente(nouvelle.enAttente());
  }

  function confirmerDesactivation() {
    bascule?.confirmer();
    setAttente(null);
  }

  function annulerDesactivation() {
    bascule?.annuler();
    setAttente(null);
  }

  return (
    <div className="grid gap-5">
      <div className="flex items-start justify-between gap-4 rounded-md border border-hairline p-3">
        <div className="grid gap-1">
          <span id="libelle-projet-sensible" className="text-body-sm-strong text-ink">
            Projet sensible
          </span>
          <p id="description-projet-sensible" className="text-caption text-mute">
            Un projet sensible n'envoie rien hors du poste : modèle local seulement, Jev coupé, et
            toute exécution est refusée tant que le traçage LangSmith est actif.
          </p>
        </div>
        <Switch
          ref={switchRef}
          checked={sensible}
          aria-labelledby="libelle-projet-sensible"
          aria-describedby="description-projet-sensible"
          disabled={enregistrement}
          onCheckedChange={basculer}
        />
      </div>

      <div role="status" aria-live="polite" className="text-caption text-mute">
        {enregistrement ? "Enregistrement…" : statut}
      </div>
      {erreurAction ? (
        <p role="alert" className="text-body-sm text-error-deep">
          {erreurAction}
        </p>
      ) : null}

      <ExportProjet projet={projet.id} />

      <section aria-labelledby="titre-sorties-poste" className="grid gap-2">
        <h3 id="titre-sorties-poste" className="text-body-sm-strong text-ink">
          Ce qui sort du poste pour ce projet
        </h3>
        {erreurChargement ? (
          <p role="alert" className="text-body-sm text-error-deep">
            {erreurChargement}
          </p>
        ) : !catalogue ? (
          <Chargement />
        ) : (
          <ul className="grid divide-y divide-hairline rounded-md border border-hairline">
            <li className="grid gap-0.5 px-3 py-2.5">
              <div className="flex flex-wrap items-baseline justify-between gap-2">
                <span className="text-body-sm-strong text-ink">Modèle du projet</span>
                <span className="text-body-sm text-ink">
                  {modeleLocale ? `local (${fournisseur})` : fournisseur}
                </span>
              </div>
              <p className="text-caption text-mute">
                {aChoisir ? (
                  "Aucun modèle par défaut choisi : rien ne sort du poste vers un modèle."
                ) : (
                  <>
                    {entreeModele?.nom ?? idRetenu} (
                    <code className="text-caption-mono">{idRetenu}</code>) :{" "}
                    {modeleLocale
                      ? "connexion locale, reste sur le poste."
                      : "fournisseur distant, les échanges sortent du poste hors mode sensible."}
                  </>
                )}{" "}
                Un agent ou un choix fait dans une conversation peut en changer.
              </p>
            </li>
            <li className="grid gap-0.5 px-3 py-2.5">
              <div className="flex flex-wrap items-baseline justify-between gap-2">
                <span className="text-body-sm-strong text-ink">LangSmith</span>
                <span className="text-body-sm text-ink">
                  {tracageLangsmith === undefined
                    ? "inconnu"
                    : tracageLangsmith
                      ? "actif"
                      : "coupé"}
                </span>
              </div>
              <p className="text-caption text-mute">
                {tracageLangsmith === undefined
                  ? "L'état du traçage (LANGSMITH_TRACING) n'est pas renvoyé par le serveur. "
                  : null}
                Quand il est actif, les champs masqués sont{" "}
                {CHAMPS_MASQUES_LANGSMITH.map((champ, index) => (
                  <span key={champ}>
                    {index > 0 ? ", " : ""}
                    <code>{champ}</code>
                  </span>
                ))}
                .
              </p>
            </li>
            <li className="grid gap-0.5 px-3 py-2.5">
              <div className="flex flex-wrap items-baseline justify-between gap-2">
                <span className="text-body-sm-strong text-ink">Jev</span>
                <span className="text-body-sm text-ink">
                  {etatJev === "actif"
                    ? sensible
                      ? "coupé (projet sensible)"
                      : "actif"
                    : etatJev === "coupe"
                      ? "coupé"
                      : "inconnu"}
                </span>
              </div>
              <p className="text-caption text-mute">
                {controleJev
                  ? controleJev.detail
                  : "L'état de Jev n'a pas pu être lu depuis le diagnostic du serveur."}
              </p>
            </li>
          </ul>
        )}
      </section>

      <AlertDialog
        open={attente !== null}
        onOpenChange={(ouvert) => {
          if (!ouvert) annulerDesactivation();
        }}
      >
        <AlertDialogContent
          onCloseAutoFocus={(event) => {
            event.preventDefault();
            switchRef.current?.focus();
          }}
        >
          <AlertDialogHeader>
            <AlertDialogTitle>{attente?.titre}</AlertDialogTitle>
            <AlertDialogDescription>{attente?.texte}</AlertDialogDescription>
          </AlertDialogHeader>
          <ul className="grid gap-1.5 rounded-md border border-hairline bg-canvas-soft p-3 text-body-sm text-ink">
            {attente?.sorties.map((s) => (
              <li key={s.service}>
                <span className="text-body-sm-strong">{s.service}</span> : {s.detail}
              </li>
            ))}
            {tracageLangsmith === undefined ? (
              <li className="text-caption text-mute">
                LangSmith : état du traçage inconnu côté interface (champs masqués :{" "}
                {CHAMPS_MASQUES_LANGSMITH.join(", ")}).
              </li>
            ) : null}
          </ul>
          <AlertDialogFooter>
            <AlertDialogCancel onClick={annulerDesactivation}>Annuler</AlertDialogCancel>
            <AlertDialogAction onClick={confirmerDesactivation}>
              Désactiver le mode sensible
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
}
