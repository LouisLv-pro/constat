import { useId, useState } from "react";
import { Button } from "@/components/ui/button";
import { groupesSelecteur } from "@/features/chat/selecteurModele";
import type { CibleParametres } from "@/features/parametres/rubriques";
import { definirReglages, type ListeModeles } from "@/lib/projets";
import { classes, lienRubrique, messageErreur } from "@/lib/ui";
import { defautARegler } from "./modeleDefaut";
import { signalerModeleChange } from "./useRaisonAssistant";

interface Props {
  catalogue: ListeModeles | null;
  sensible?: boolean;
  /** Le choix est enregistré : relire le catalogue, l'état `pret` retire la carte. */
  onChoisi: () => void;
  onOuvrirParametres?: (rubrique: string, cible?: CibleParametres) => void;
}

/**
 * Carte « Modèle par défaut » (spec 94), partagée par l'accueil et la conversation : demande le
 * modèle, ou dit quoi faire quand il manque une clé. Rien n'est enregistré sans clic.
 */
export function ChoixModeleDefaut({
  catalogue,
  sensible = false,
  onChoisi,
  onOuvrirParametres,
}: Props) {
  const id = useId();
  const [choisi, setChoisi] = useState<string | null>(null);
  const [occupe, setOccupe] = useState(false);
  const [erreur, setErreur] = useState<string | null>(null);

  const etat = defautARegler(catalogue, sensible);
  if (!catalogue || !etat) return null;

  const entree = catalogue.modeles.find((m) => m.id === catalogue.defaut);
  const perdu = etat.fixe || etat.etat === "indisponible";
  const raison = etat.raison ?? entree?.raison;
  const aLister = !etat.fixe && (etat.etat === "a_choisir" || etat.etat === "indisponible");
  const groupes = aLister
    ? groupesSelecteur(catalogue.modeles, { sensible, recherche: "" })
        .map((g) => ({ ...g, modeles: g.modeles.filter((m) => !m.grise) }))
        .filter((g) => g.modeles.length > 0)
    : [];
  const proposes = groupes.flatMap((g) => g.modeles);
  // Un seul modèle utilisable est présélectionné ; un choix qui n'est plus proposé ne compte pas.
  const retenu =
    proposes.find((m) => m.id === choisi)?.id ??
    (proposes.length === 1 ? proposes[0]?.id : undefined);

  async function enregistrer() {
    if (!retenu) return;
    setOccupe(true);
    setErreur(null);
    try {
      await definirReglages({ MODEL: retenu });
      signalerModeleChange();
      onChoisi();
    } catch (e) {
      setErreur(messageErreur(e));
    } finally {
      setOccupe(false);
    }
  }

  return (
    <section
      aria-labelledby={`${id}-titre`}
      className="grid grid-cols-1 gap-2 rounded-md border border-hairline bg-canvas p-3"
    >
      <h2 id={`${id}-titre`} className="text-body-sm-strong text-ink">
        Modèle par défaut
      </h2>
      {perdu ? (
        <div className="grid justify-items-start gap-1 text-body-sm text-body">
          <p className="wrap-anywhere">
            {entree?.nom ?? catalogue.defaut} n'est plus disponible{raison ? ` : ${raison}` : ""}.
          </p>
          {etat.fixe ? (
            <p>
              Il est fixé par la variable d'environnement <code>CONSTAT_MODEL</code> et ne se change
              pas ici.
            </p>
          ) : null}
          {onOuvrirParametres ? (
            <button
              type="button"
              onClick={() =>
                onOuvrirParametres(
                  "fournisseurs",
                  entree ? { fournisseur: entree.fournisseur.id } : undefined,
                )
              }
              className={lienRubrique}
            >
              Ouvrir Fournisseurs
            </button>
          ) : null}
        </div>
      ) : (
        <p className="text-body-sm text-body">
          {etat.etat === "aucun_fournisseur"
            ? "Aucune clé de modèle. Ajoute un fournisseur pour poser des questions. Tu peux déjà déposer et documenter tes données."
            : etat.etat === "aucun_modele"
              ? "Aucun modèle actif."
              : "Choisis le modèle que constat utilisera par défaut."}
        </p>
      )}
      {!perdu && !aLister && onOuvrirParametres ? (
        <div>
          {etat.etat === "aucun_fournisseur" ? (
            <Button
              type="button"
              size="sm"
              onClick={() => onOuvrirParametres("fournisseurs", { ajout: true })}
            >
              Ajouter un fournisseur
            </Button>
          ) : (
            <Button type="button" size="sm" onClick={() => onOuvrirParametres("fournisseurs")}>
              Activer un modèle
            </Button>
          )}
        </div>
      ) : null}
      {aLister ? (
        <>
          {/* `data-defilable` : la molette y fait défiler la liste, pas la conversation. */}
          <div
            role="radiogroup"
            aria-labelledby={`${id}-titre`}
            data-defilable=""
            className="max-h-60 overflow-y-auto overscroll-contain rounded-sm border border-hairline p-1"
          >
            {groupes.map((groupe) => (
              <div key={groupe.fournisseur.id}>
                <p className="px-2 pt-2 pb-1 font-mono text-caption-mono text-mute">
                  {groupe.fournisseur.nom}
                  {groupe.locale ? " · local" : ""}
                </p>
                {groupe.modeles.map((modele) => {
                  const idNom = `${id}-nom-${modele.id}`;
                  const idDetail = `${id}-detail-${modele.id}`;
                  return (
                    <label
                      key={modele.id}
                      className={classes(
                        "flex cursor-pointer items-center gap-2 rounded-sm px-2 py-1.5 hover:bg-canvas-soft-2",
                        modele.id === retenu && "bg-canvas-soft-2",
                      )}
                    >
                      <input
                        type="radio"
                        name={`${id}-modele`}
                        checked={modele.id === retenu}
                        disabled={occupe}
                        onChange={() => setChoisi(modele.id)}
                        // Le nom seul nomme le radio ; prix et mention le décrivent.
                        aria-labelledby={idNom}
                        aria-describedby={modele.prix || modele.mention ? idDetail : undefined}
                        className="size-4 shrink-0 accent-primary"
                      />
                      <span
                        id={idNom}
                        className="min-w-0 flex-1 text-body-sm wrap-anywhere text-ink"
                      >
                        {modele.nom}
                      </span>
                      <span
                        id={idDetail}
                        className="flex shrink-0 flex-wrap items-baseline justify-end gap-x-2 text-caption text-mute"
                      >
                        {modele.mention ? <span>{modele.mention}</span> : null}
                        {modele.prix ? (
                          <span className="font-mono text-code tabular-nums">{modele.prix}</span>
                        ) : null}
                      </span>
                    </label>
                  );
                })}
              </div>
            ))}
          </div>
          <div>
            <Button
              type="button"
              size="sm"
              disabled={!retenu || occupe}
              onClick={() => void enregistrer()}
            >
              Utiliser ce modèle
            </Button>
          </div>
        </>
      ) : null}
      {erreur ? (
        <p role="alert" className="text-body-sm text-error-deep">
          {erreur}
        </p>
      ) : null}
    </section>
  );
}
