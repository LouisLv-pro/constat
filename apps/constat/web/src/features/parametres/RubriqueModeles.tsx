import { useEffect, useState } from "react";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import {
  definirModeleProjet,
  listerModeles,
  type ListeModeles,
  type ModeleCatalogue,
  type ProjetOuvert,
} from "@/lib/projets";
import { formatPrix } from "@/lib/format";
import { messageErreur } from "@/lib/ui";
import { groupesSelecteur } from "@/features/chat/selecteurModele";
import { defautAChoisir } from "@/features/modeleDefaut/modeleDefaut";
import { Chargement } from "./Chargement";
import { OptionsModeles } from "./OptionsModeles";

interface Props {
  projet: ProjetOuvert | null;
  onChange: () => Promise<void>;
  /** Ouvre une autre rubrique des Paramètres (lien vers Fournisseurs). */
  onOuvrirRubrique?: (id: string) => void;
}

const DEFAUT_HARNAIS = "__defaut_harnais";

const formatNombre = new Intl.NumberFormat("fr-FR");

/** Date `AAAA-MM-JJ` en `JJ/MM/AAAA`, sans décalage de fuseau. */
function formatDateReleve(iso: string): string {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso);
  if (!m) return iso;
  const date = new Date(Date.UTC(Number(m[1]), Number(m[2]) - 1, Number(m[3])));
  return date.toLocaleDateString("fr-FR", {
    day: "2-digit",
    month: "2-digit",
    year: "numeric",
    timeZone: "UTC",
  });
}

function textePrixCatalogue(modele: ModeleCatalogue): string {
  if (!modele.prix) return "prix inconnu";
  const base = `entrée ${formatPrix.format(modele.prix.entree)} $ · sortie ${formatPrix.format(modele.prix.sortie)} $`;
  const cache =
    modele.prix.cache_lu !== undefined
      ? ` · cache lu ${formatPrix.format(modele.prix.cache_lu)} $`
      : "";
  return `${base}${cache} / M tokens`;
}

function libelleBooleen(valeur: boolean | null): string {
  if (valeur === true) return "oui";
  if (valeur === false) return "non";
  return "inconnu";
}

/**
 * Rubrique « Modèles » (specs 33, 34 et 72) : manifeste des modèles avec capacités, modèle par
 * défaut, modèle du projet ouvert et niveau de raisonnement. Le catalogue par fournisseur et les
 * connexions vivent dans les cartes de la rubrique Fournisseurs (spec 72).
 */
export function RubriqueModeles({ projet, onChange, onOuvrirRubrique }: Props) {
  const [catalogue, setCatalogue] = useState<ListeModeles | null>(null);
  const [erreur, setErreur] = useState<string | null>(null);
  const [enregistrement, setEnregistrement] = useState(false);
  const [statut, setStatut] = useState<string | null>(null);
  const [erreurModele, setErreurModele] = useState<string | null>(null);

  useEffect(() => {
    let actif = true;
    listerModeles().then(
      (listeModeles) => {
        if (!actif) return;
        setCatalogue(listeModeles);
      },
      (e: unknown) => {
        if (!actif) return;
        setErreur(messageErreur(e));
      },
    );
    return () => {
      actif = false;
    };
  }, []);

  if (erreur) {
    return (
      <p role="alert" className="text-body-sm text-error-deep">
        {erreur}
      </p>
    );
  }

  if (!catalogue) {
    return <Chargement />;
  }

  const sensible = projet?.sensible ?? false;
  // Spec 73 : modèles actifs des fournisseurs connectés, groupés, comme dans la conversation.
  const groupes = groupesSelecteur(catalogue.modeles, { sensible, recherche: "" });
  const nonPermis = new Set(catalogue.modeles.filter((m) => !m.permis).map((m) => m.id));
  const valeurProjet = projet?.modele || DEFAUT_HARNAIS;
  // Spec 94 : la valeur de repli du code n'est pas nommée comme un choix.
  const aChoisir = defautAChoisir(catalogue);
  const nomDefaut = aChoisir
    ? "à choisir"
    : (catalogue.modeles.find((m) => m.id === catalogue.defaut)?.nom ?? catalogue.defaut);
  const modeleProjetInactif =
    projet?.modele && catalogue.modeles.find((m) => m.id === projet.modele)?.actif === false
      ? projet.modele
      : null;
  // `modeles.json` garde les modèles d'un fournisseur retiré : rien ne les réactive, ils se taisent.
  const listes = catalogue.modeles.filter((m) => m.raison !== "fournisseur retiré");
  const lienFournisseurs = onOuvrirRubrique ? (
    <button
      type="button"
      onClick={() => onOuvrirRubrique("fournisseurs")}
      className="rounded-sm text-link-deep underline underline-offset-2 outline-none focus-visible:ring-3 focus-visible:ring-ring/50"
    >
      Fournisseurs
    </button>
  ) : (
    "Fournisseurs"
  );

  async function changerModeleProjet(valeur: string) {
    if (!projet) return;
    setEnregistrement(true);
    setStatut(null);
    setErreurModele(null);
    try {
      const cible = valeur === DEFAUT_HARNAIS ? "" : valeur;
      await definirModeleProjet(projet.id, cible);
      await onChange();
      setStatut("Enregistré");
    } catch (e) {
      setErreurModele(messageErreur(e));
    } finally {
      setEnregistrement(false);
    }
  }

  return (
    <div className="grid gap-6">
      <section aria-labelledby="section-reglage-modele" className="grid gap-3">
        <h3 id="section-reglage-modele" className="text-body-sm-strong text-ink">
          Modèle actif et réglages
        </h3>
        <dl className="grid gap-2 rounded-md border border-hairline bg-canvas-soft p-3 text-body-sm">
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <dt className="text-mute">Modèle par défaut du harnais</dt>
            <dd className="text-body-sm-strong text-ink">
              {aChoisir ? (
                "À choisir"
              ) : (
                <>
                  {nomDefaut}{" "}
                  <code className="text-caption-mono text-mute">({catalogue.defaut})</code>
                </>
              )}
            </dd>
          </div>
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <dt className="text-mute">Niveau de raisonnement</dt>
            <dd className="text-body-sm-strong text-ink">
              {catalogue.niveau_raisonnement ?? "Défaut du fournisseur"}
            </dd>
          </div>
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <dt className="text-mute">Budget de coût par fil</dt>
            <dd className="text-body-sm-strong text-ink tabular-nums">
              {catalogue.budget_cout_par_fil !== null
                ? `${formatPrix.format(catalogue.budget_cout_par_fil)} $`
                : "Aucun"}
            </dd>
          </div>
        </dl>

        {projet ? (
          <div className="grid gap-1.5 rounded-md border border-hairline p-3">
            <label htmlFor="select-modele-projet" className="text-body-sm-strong text-ink">
              Modèle du projet « {projet.nom} »
            </label>
            <p className="text-caption text-mute">
              Utilisé pour ce projet sauf choix propre à un fil ou à un agent.
              {sensible ? " Projet sensible : seuls les modèles locaux sont proposés." : ""}
            </p>
            <div className="flex flex-wrap items-center gap-2 pt-1">
              <Select
                value={valeurProjet}
                disabled={enregistrement}
                onValueChange={(v) => void changerModeleProjet(v)}
              >
                <SelectTrigger
                  id="select-modele-projet"
                  aria-label={`Modèle du projet ${projet.nom}`}
                  aria-invalid={erreurModele !== null}
                  aria-describedby={erreurModele ? "erreur-modele-projet" : undefined}
                  className="max-w-sm"
                >
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value={DEFAUT_HARNAIS}>Modèle par défaut ({nomDefaut})</SelectItem>
                  <OptionsModeles
                    groupes={groupes}
                    valeur={projet.modele || null}
                    nomValeur={catalogue.modeles.find((m) => m.id === projet.modele)?.nom}
                    nonPermis={nonPermis}
                  />
                </SelectContent>
              </Select>
              <span role="status" aria-live="polite" className="text-caption text-mute">
                {enregistrement ? "Enregistrement…" : (statut ?? "")}
              </span>
            </div>
            {erreurModele ? (
              <p id="erreur-modele-projet" role="alert" className="text-caption text-error-deep">
                {erreurModele}
              </p>
            ) : null}
            {modeleProjetInactif ? (
              <p
                role="alert"
                className="rounded-sm border border-warning bg-warning-soft px-3 py-2 text-caption text-warning-deep"
              >
                Le modèle de ce projet (<code>{modeleProjetInactif}</code>) est inactif : le projet
                reçoit la réponse « modèle indisponible ». Réactive-le dans {lienFournisseurs} ou
                choisis-en un autre.
              </p>
            ) : null}
          </div>
        ) : (
          <p className="text-caption text-mute">
            Ouvre un projet pour lui choisir un modèle dédié.
          </p>
        )}
      </section>

      <p className="text-body-sm text-body">
        Les modèles actifs de chaque fournisseur, ses clés et ses connexions se règlent dans{" "}
        {lienFournisseurs}.
      </p>

      <section aria-labelledby="section-manifeste-modeles" className="grid gap-2">
        <h3 id="section-manifeste-modeles" className="text-body-sm-strong text-ink">
          Manifeste des modèles
        </h3>
        {catalogue.fichier_utilisateur === "illisible" ? (
          <p
            role="alert"
            className="rounded-sm border border-warning bg-warning-soft px-3 py-2 text-body-sm text-warning-deep"
          >
            Le fichier <code>modeles.json</code> de ton dossier de données est illisible : il a été
            ignoré et seul le manifeste livré est affiché.
          </p>
        ) : null}
        <ul className="grid divide-y divide-hairline rounded-md border border-hairline">
          {listes.map((modele) => {
            const sansOutils = modele.capacites.appel_outils === false;
            return (
              <li key={modele.id} className="grid gap-1 px-3 py-2.5">
                <div className="flex flex-wrap items-baseline justify-between gap-2">
                  <div className="flex flex-wrap items-baseline gap-2">
                    <span className="text-body-sm-strong text-ink">{modele.nom}</span>
                    <code className="text-caption-mono text-mute">{modele.id}</code>
                  </div>
                  <div className="flex flex-wrap items-center gap-1.5 text-caption">
                    <span className="rounded-sm bg-canvas-soft-2 px-1.5 py-0.5 text-body">
                      {modele.actif === false ? "inactif" : modele.statut}
                    </span>
                    {modele.locale ? (
                      <span className="rounded-sm bg-link-bg-soft px-1.5 py-0.5 text-link-deep">
                        local
                      </span>
                    ) : null}
                    {sansOutils ? (
                      <span className="rounded-sm bg-error-soft px-1.5 py-0.5 text-error-deep">
                        n'appelle pas d'outils
                      </span>
                    ) : null}
                    {modele.capacites_inconnues ? (
                      <span className="rounded-sm bg-warning-soft px-1.5 py-0.5 text-warning-deep">
                        capacités inconnues
                      </span>
                    ) : null}
                  </div>
                </div>
                <p className="text-caption text-body tabular-nums">
                  Prix : {textePrixCatalogue(modele)} · Cache : {modele.cache}
                  {modele.prix_releve
                    ? ` · prix relevé le ${formatDateReleve(modele.prix_releve)}`
                    : ""}
                </p>
                <p className="text-caption text-mute tabular-nums">
                  Outils : {libelleBooleen(modele.capacites.appel_outils)} · Choix imposé :{" "}
                  {libelleBooleen(modele.capacites.choix_outil)}
                  {modele.capacites.fenetre !== null
                    ? ` · Fenêtre : ${formatNombre.format(modele.capacites.fenetre)}`
                    : ""}
                  {modele.capacites.sortie_max !== null
                    ? ` · Sortie max : ${formatNombre.format(modele.capacites.sortie_max)}`
                    : ""}
                  {modele.capacites.niveaux_raisonnement.length > 0
                    ? ` · Raisonnement : ${modele.capacites.niveaux_raisonnement.join(", ")}`
                    : ""}
                </p>
                {modele.raisonnement.ignore ? (
                  <p className="text-caption text-warning-deep">
                    Niveau de raisonnement « {catalogue.niveau_raisonnement} » ignoré : absent du
                    profil de ce modèle.
                  </p>
                ) : null}
              </li>
            );
          })}
        </ul>
      </section>
    </div>
  );
}
