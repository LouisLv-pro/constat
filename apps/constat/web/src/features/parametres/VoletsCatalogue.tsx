import { useId, useState } from "react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { formatPrix, formaterDateHeure } from "@/lib/format";
import {
  definirModelesActifs,
  type CatalogueFournisseur,
  type EntreeCatalogue,
  type ListeModeles,
} from "@/lib/projets";
import { basculerModele, lignesCatalogue } from "./catalogueModeles";

const formatNombre = new Intl.NumberFormat("fr-FR");

function textePrix(entree: EntreeCatalogue): string {
  if (!entree.prix) return "prix inconnu";
  return `${formatPrix.format(entree.prix.entree)} / ${formatPrix.format(entree.prix.sortie)} $ par M tokens`;
}

function texteContexte(contexte: number | null): string | null {
  return contexte === null ? null : `${formatNombre.format(contexte)} tokens`;
}

interface Props {
  fournisseur: string;
  nom: string;
  /** Dernier catalogue lu (gardé par la carte : « Tester » d'un compatible le relit aussi). */
  catalogue: CatalogueFournisseur | null;
  chargement: boolean;
  erreurTransport: string | null;
  defaut: string;
  permisFixes: boolean;
  onActualiser: () => void;
  onListe: (liste: ListeModeles) => void;
}

/**
 * Section « Modèles » d'une carte de fournisseur (spec 60, déplacée par la spec 72) : recherche,
 * « actifs seulement », actifs en tête, « Afficher plus » au-delà de 50, case grisée avec sa
 * raison, « Actualiser » et date de mise à jour.
 */
export function ModelesDuFournisseur({
  fournisseur,
  nom,
  catalogue,
  chargement,
  erreurTransport,
  defaut,
  permisFixes,
  onActualiser,
  onListe,
}: Props) {
  const [actifsLocaux, setActifsLocaux] = useState<{ source: unknown; ids: string[] } | null>(null);
  const [refus, setRefus] = useState<string | null>(null);
  const [occupe, setOccupe] = useState(false);
  const [recherche, setRecherche] = useState("");
  const [actifsSeulement, setActifsSeulement] = useState(false);
  const [toutAfficher, setToutAfficher] = useState(false);
  const idTitre = useId();
  const idRecherche = useId();

  const modeles = catalogue?.modeles ?? [];
  // Les cases suivent le catalogue reçu, puis les bascules faites ici (jusqu'au prochain catalogue).
  const actifs =
    actifsLocaux && actifsLocaux.source === catalogue
      ? actifsLocaux.ids
      : modeles.filter((m) => m.actif).map((m) => m.id);

  async function basculer(id: string, coche: boolean) {
    setOccupe(true);
    setRefus(null);
    const resultat = await basculerModele({ fournisseur, actifs, id, coche }, async (f, liste) => {
      onListe(await definirModelesActifs(f, liste));
    });
    setActifsLocaux({ source: catalogue, ids: resultat.actifs });
    setRefus(resultat.erreur);
    setOccupe(false);
  }

  const { lignes, reste } = lignesCatalogue(modeles, {
    actifs,
    defaut,
    recherche,
    actifsSeulement,
    toutAfficher,
  });
  const parId = new Map(modeles.map((m) => [m.id, m]));
  const erreurCatalogue = catalogue?.erreur ?? null;

  return (
    <section aria-labelledby={idTitre} className="grid gap-2.5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h4 id={idTitre} className="font-mono text-caption-mono text-mute uppercase">
          Modèles
        </h4>
        <div className="flex flex-wrap items-center gap-2.5 text-caption text-mute">
          {catalogue?.mis_a_jour ? (
            <span>mis à jour le {formaterDateHeure(catalogue.mis_a_jour)}</span>
          ) : null}
          <Button
            type="button"
            variant="outline"
            size="sm"
            disabled={chargement}
            aria-label={`Actualiser les modèles de ${nom}`}
            onClick={onActualiser}
          >
            {chargement ? "Chargement…" : "Actualiser"}
          </Button>
        </div>
      </div>

      {erreurTransport ? (
        <p role="alert" className="text-caption text-error-deep">
          {erreurTransport}
        </p>
      ) : null}
      {erreurCatalogue ? (
        <p role="alert" className="text-caption text-error-deep">
          {erreurCatalogue.message}
          {modeles.length > 0 ? " Le dernier catalogue gardé reste affiché." : ""}
        </p>
      ) : null}

      {!catalogue?.mis_a_jour && modeles.length === 0 && !chargement ? (
        <p className="text-body-sm text-mute">
          Catalogue jamais lu : « Actualiser » interroge le fournisseur.
        </p>
      ) : null}

      {modeles.length > 0 ? (
        <div className="grid gap-2">
          {permisFixes ? (
            <p className="rounded-sm bg-canvas-soft px-2 py-1.5 text-caption text-mute">
              Liste fixée par l'environnement (<code>CONSTAT_MODELES_PERMIS</code>) : les cases ne
              se changent pas ici.
            </p>
          ) : null}
          <div className="flex flex-wrap items-center gap-3">
            <Input
              id={idRecherche}
              type="search"
              value={recherche}
              onChange={(e) => {
                setRecherche(e.target.value);
                setToutAfficher(false);
              }}
              placeholder="Chercher par nom ou id"
              aria-label={`Chercher un modèle de ${nom}`}
              className="max-w-xs"
            />
            <label className="flex items-center gap-2 text-caption text-body">
              <input
                type="checkbox"
                checked={actifsSeulement}
                onChange={(e) => {
                  setActifsSeulement(e.target.checked);
                  setToutAfficher(false);
                }}
              />
              Actifs seulement
            </label>
          </div>
          {refus ? (
            <p role="alert" className="text-caption text-error-deep">
              {refus}
            </p>
          ) : null}
          {lignes.length === 0 ? (
            <p className="text-body-sm text-mute">Aucun modèle ne correspond.</p>
          ) : (
            <ul className="grid divide-y divide-hairline rounded-sm border border-hairline">
              {lignes.map((ligne) => {
                const entree = parId.get(ligne.id);
                const idRaison = `${idTitre}-${ligne.id}-raison`;
                const contexte = entree ? texteContexte(entree.contexte) : null;
                return (
                  <li key={ligne.id} className="flex items-start gap-3 px-3 py-2">
                    <input
                      type="checkbox"
                      checked={ligne.coche}
                      disabled={ligne.grisee || permisFixes || occupe}
                      aria-label={`Actif : ${ligne.nom}`}
                      aria-describedby={ligne.raison ? idRaison : undefined}
                      onChange={(e) => void basculer(ligne.id, e.target.checked)}
                      className="mt-1"
                    />
                    <div className="grid min-w-0 flex-1 gap-0.5">
                      <div className="flex flex-wrap items-baseline gap-2">
                        <span className="text-body-sm text-ink">{ligne.nom}</span>
                        <code className="break-all text-caption-mono text-mute">{ligne.id}</code>
                        {entree && entree.niveaux_reflexion.length > 0 ? (
                          <span
                            title={`Niveaux : ${entree.niveaux_reflexion.join(", ")}`}
                            className="rounded-sm bg-link-bg-soft px-1.5 py-0.5 text-caption text-link-deep"
                          >
                            réflexion
                          </span>
                        ) : null}
                      </div>
                      <p className="text-caption text-mute tabular-nums">
                        {entree?.outils === null ? "capacités inconnues · " : ""}
                        {entree ? textePrix(entree) : ""}
                        {contexte ? ` · ${contexte}` : ""}
                      </p>
                      {ligne.raison ? (
                        <p id={idRaison} className="text-caption text-warning-deep">
                          {ligne.raison.charAt(0).toUpperCase() + ligne.raison.slice(1)}
                        </p>
                      ) : null}
                    </div>
                  </li>
                );
              })}
            </ul>
          )}
          {reste > 0 ? (
            <Button
              type="button"
              variant="outline"
              size="sm"
              className="justify-self-start"
              onClick={() => setToutAfficher(true)}
            >
              Afficher plus ({reste})
            </Button>
          ) : null}
        </div>
      ) : null}
    </section>
  );
}
