import { useEffect, useState } from "react";
import { etatLocal, modifierEtatLocal } from "@/lib/etatInterface";
import { lireReglages, type ReglagesHarnais } from "@/lib/projets";
import type { AffichageEtapes } from "@/features/chat/etapes";
import { messageErreur } from "@/lib/ui";
import { CopierDiagnostic } from "@/features/projets/CopierDiagnostic";
import { Chargement as TexteChargement } from "./Chargement";

// Rubriques du groupe « Harnais » en lecture seule (spec 13) ; Général est modifiable depuis la
// spec 62 (`RubriqueGeneral.tsx`). Les valeurs viennent de l'action
// `reglages` du graphe `projet`, qui ne renvoie qu'une liste blanche et jamais une valeur de clé.

type Etat =
  | { statut: "chargement" }
  | { statut: "erreur"; message: string }
  | { statut: "pret"; donnees: ReglagesHarnais };

function useReglages(): Etat {
  const [etat, setEtat] = useState<Etat>({ statut: "chargement" });
  useEffect(() => {
    let actif = true;
    lireReglages().then(
      (donnees) => {
        if (actif) setEtat({ statut: "pret", donnees });
      },
      (e: unknown) => {
        if (actif) setEtat({ statut: "erreur", message: messageErreur(e) });
      },
    );
    return () => {
      actif = false;
    };
  }, []);
  return etat;
}

function Chargement({ etat }: { etat: Exclude<Etat, { statut: "pret" }> }) {
  return etat.statut === "chargement" ? (
    <TexteChargement />
  ) : (
    <p role="alert" className="text-body-sm text-error-deep">
      {etat.message}
    </p>
  );
}

const AFFICHAGES_ETAPES: { valeur: AffichageEtapes; libelle: string; aide: string }[] = [
  { valeur: "resumer", libelle: "Résumer", aide: "Les étapes d'un tour fini se replient." },
  { valeur: "tout", libelle: "Tout montrer", aide: "Chaque étape reste visible." },
];

/** Réglage d'affichage (spec 09), gardé sur le poste dans l'état d'interface. */
export function ReglageEtapes() {
  const [valeur, setValeur] = useState(() => etatLocal().affichageEtapes);
  return (
    <fieldset className="grid gap-1.5">
      <legend className="text-body-sm-strong text-ink">Étapes de l'agent</legend>
      {AFFICHAGES_ETAPES.map((option) => (
        <label key={option.valeur} className="flex items-start gap-2 text-body-sm text-ink">
          <input
            type="radio"
            name="affichage-etapes"
            checked={valeur === option.valeur}
            onChange={() => {
              setValeur(option.valeur);
              modifierEtatLocal((etat) => ({ ...etat, affichageEtapes: option.valeur }));
            }}
            className="mt-0.5 size-4"
          />
          <span>
            {option.libelle}
            <span className="block text-caption text-mute">{option.aide}</span>
          </span>
        </label>
      ))}
    </fieldset>
  );
}

// Ce que perd l'utilisateur sans la clé.
const SANS_CLE: Record<string, string> = {
  modèle: "L'agent ne peut pas répondre avec ce fournisseur de modèle.",
  "décisions typées": "Les décisions typées (garde de périmètre, polarité) sont sautées.",
  traces: "Aucune trace n'est envoyée à LangSmith.",
};

export function Cles() {
  const etat = useReglages();
  if (etat.statut !== "pret") return <Chargement etat={etat} />;
  return (
    <>
      <p className="text-body-sm text-mute">
        Seule la présence est indiquée : la valeur n'est jamais lue par l'interface. Les clés se
        posent dans le fichier <code>.env</code> à la racine du dépôt.
      </p>
      <ul className="grid divide-y divide-hairline rounded-md border border-hairline">
        {etat.donnees.cles.map((c) => (
          <li key={c.nom} className="grid gap-0.5 px-3 py-2">
            <div className="flex items-baseline justify-between gap-4">
              <code className="text-body-sm text-ink">{c.nom}</code>
              <span className="text-body-sm-strong text-ink">
                {c.presente ? "configurée" : "manquante"}
              </span>
            </div>
            <p className="text-caption text-mute">
              Rôle : {c.role}
              {c.presente ? "" : `. ${SANS_CLE[c.role] ?? ""}`}
            </p>
          </li>
        ))}
      </ul>
    </>
  );
}

const NOMS_VERSIONS: Record<string, string> = {
  constat: "constat",
  langgraph: "langgraph",
  duckdb: "duckdb",
};

export function APropos() {
  const etat = useReglages();
  if (etat.statut !== "pret") return <Chargement etat={etat} />;
  return (
    <div className="grid gap-3">
      <ul className="grid divide-y divide-hairline rounded-md border border-hairline">
        {Object.entries(etat.donnees.versions).map(([nom, version]) => (
          <li key={nom} className="flex items-baseline justify-between gap-4 px-3 py-2">
            <span className="text-body-sm text-ink">{NOMS_VERSIONS[nom] ?? nom}</span>
            <span className="text-body-sm-strong text-ink">{version}</span>
          </li>
        ))}
      </ul>
      <CopierDiagnostic />
    </div>
  );
}
