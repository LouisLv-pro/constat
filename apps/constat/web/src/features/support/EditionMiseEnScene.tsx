// Spec 89 : panneau de l'édition en cours, à côté du diaporama. La liste lisible des changements,
// les contrôles de la diapositive affichée et de ses graphiques, puis Retour arrière, Annuler et
// Publier. Tous les choix viennent de `possibles` (Python) : le web n'en décide aucun.

import { useId } from "react";
import {
  ArrowLeft,
  ArrowRight,
  ChartBar,
  ChevronDown,
  Highlighter,
  Plus,
  Sigma,
  Trash2,
  Undo2,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Switch } from "@/components/ui/switch";
import type { Diapositive } from "@/features/visionneuse/types";
import type { ApercuEdition, Changement, PossiblesEdition } from "@/lib/projets";
import { classes, inactif } from "@/lib/ui";
import { libelleComposition } from "./compositions";
import { libelleChamp } from "./edition";
import { libelleChangement, versPourDeplacer } from "./editionEnCours";
import { MenuGabarit, MenuPossibles, useOuverture } from "./MenuGabarit";

/** Compositions à catégories dont une barre ou une part se met en avant (spec 89). */
const AVEC_MISE_EN_AVANT = new Set(["barres", "barres_classees", "anneau"]);
/** Valeur du choix « Aucune » du menu de mise en avant. */
const AUCUNE = "";
/** L'aspect d'un `Switch` désactivé, en `aria-disabled`. */
const SWITCH_INACTIF = "aria-disabled:cursor-not-allowed aria-disabled:opacity-50";

interface Props {
  changements: readonly Changement[];
  /** Aperçu de l'édition en cours ; `null` pendant la lecture du premier. */
  apercu: ApercuEdition | null;
  /** Diapositive affichée dans le diaporama (aperçu). */
  diapositive: Diapositive | null;
  occupe: boolean;
  /** « Publier » a été cliqué : la publication attend son aperçu, ou court. */
  aPublier: boolean;
  erreur: string | null;
  onChangement: (changement: Changement) => void;
  onAjouter: (analyse: string) => void;
  onRetourArriere: () => void;
  onAnnuler: () => void;
  onPublier: () => void;
}

/**
 * Menus de composition des graphiques de la diapositive affichée, posés dans les contrôles du
 * diaporama (spec 55, étendus par la spec 89) : toutes les compositions reçues, les impossibles
 * grisées avec leur raison ; un choix ajoute un changement à l'édition en cours.
 */
export function MenusComposition({
  diapositive,
  possibles,
  occupe,
  onChangement,
}: {
  diapositive: Diapositive | null;
  possibles: PossiblesEdition;
  occupe: boolean;
  onChangement: (changement: Changement) => void;
}) {
  const graphiques = diapositive && "graphiques" in diapositive ? diapositive.graphiques : [];
  return graphiques.map((graphique, i) => {
    const options = possibles.graphiques[graphique.chemin];
    if (!options) return null;
    const numero = graphiques.length > 1 ? ` ${i + 1}` : "";
    return (
      <MenuPossibles
        key={graphique.chemin}
        nom={`Composition du graphique${numero}`}
        icone={<ChartBar aria-hidden />}
        options={options.compositions.map((o) => ({
          valeur: o.composition,
          libelle: libelleComposition(o.composition),
          possible: o.possible,
          raison: o.raison,
        }))}
        actuel={graphique.composition}
        occupe={occupe}
        onChoisir={(composition) =>
          onChangement({ type: "composition", chemin: graphique.chemin, composition })
        }
      />
    );
  });
}

export function EditionMiseEnScene({
  changements,
  apercu,
  diapositive,
  occupe,
  aPublier,
  erreur,
  onChangement,
  onAjouter,
  onRetourArriere,
  onAnnuler,
  onPublier,
}: Props) {
  const idTitre = useId();
  const possibles = apercu?.possibles ?? null;
  const chemin = diapositive?.chemin ?? null;
  const possiblesDiapo = chemin !== null ? possibles?.diapositives[chemin] : undefined;
  const contenu = diapositive && "graphiques" in diapositive && possiblesDiapo ? diapositive : null;
  const chemins = Object.keys(possibles?.diapositives ?? {});
  const versAvant = contenu ? versPourDeplacer(chemins, contenu.chemin, -1) : null;
  const versApres = contenu ? versPourDeplacer(chemins, contenu.chemin, 1) : null;
  const nonVerifies = apercu?.textes_non_verifies ?? [];
  // Une commande inactive garde le focus (`aria-disabled`, spec 94) : son geste est ignoré ici.
  const changer = (changement: Changement) => {
    if (!occupe) onChangement(changement);
  };
  const menuAjout = useOuverture(occupe);
  const retourInactif = occupe || changements.length === 0;
  // « Publier » reste actif pendant un aperçu : le clic attend qu'il soit accepté.
  const publierInactif = aPublier || apercu === null || (changements.length === 0 && !occupe);

  return (
    <section
      aria-labelledby={idTitre}
      className="grid min-h-0 grid-rows-[1fr_auto] border-t border-hairline @[42rem]:border-t-0 @[42rem]:border-l"
    >
      <div className="grid content-start gap-4 overflow-y-auto overscroll-contain p-3">
        <div className="grid gap-2">
          <h3
            id={idTitre}
            className="flex items-baseline justify-between gap-2 text-body-sm-strong text-ink"
          >
            Édition en cours
            <span className="text-caption text-mute tabular-nums">
              {changements.length === 0
                ? "aucun changement"
                : `${changements.length} changement${changements.length > 1 ? "s" : ""}`}
            </span>
          </h3>
          {changements.length === 0 ? (
            <p className="text-caption text-mute">
              Clique un texte de la diapositive pour le modifier, une barre ou une part pour la
              mettre en avant, ou glisse une vignette pour réordonner.
            </p>
          ) : (
            <ol className="grid gap-1 text-body-sm text-body">
              {changements.map((changement, i) => (
                <li key={i} className="flex gap-2">
                  <span className="w-4 shrink-0 text-right text-caption text-mute tabular-nums">
                    {i + 1}
                  </span>
                  <span className="min-w-0 break-words">{libelleChangement(changement)}</span>
                </li>
              ))}
            </ol>
          )}
          {nonVerifies.length > 0 ? (
            <div className="grid gap-1 rounded-md bg-canvas-soft p-2 text-caption text-body">
              <p className="text-ink">Nombres saisis absents des données (publiés, signalés) :</p>
              <ul className="grid gap-0.5">
                {nonVerifies.map((t) => (
                  <li key={t.chemin}>
                    {libelleChamp(t.chemin)} : {t.nombres.join(", ")}
                  </li>
                ))}
              </ul>
            </div>
          ) : null}
        </div>

        {apercu === null ? (
          <p role="status" className="text-body-sm text-mute">
            Préparation de l'édition
          </p>
        ) : (
          <div className="grid gap-3 border-t border-hairline pt-3">
            <h3 className="text-caption text-mute">Diapositive affichée</h3>
            {contenu && possiblesDiapo ? (
              <>
                <MenuGabarit
                  options={possiblesDiapo.gabarits}
                  actuel={contenu.gabarit}
                  occupe={occupe}
                  onChoisir={(gabarit) =>
                    onChangement({ type: "gabarit", chemin: contenu.chemin, gabarit })
                  }
                />
                {contenu.graphiques.map((graphique, i) => {
                  const options = possibles?.graphiques[graphique.chemin];
                  if (!options || options.mesures.length < 2) return null;
                  const numero = contenu.graphiques.length > 1 ? ` ${i + 1}` : "";
                  const dessinees = graphique.encodage.valeurs;
                  return (
                    <MenuPossibles
                      key={graphique.chemin}
                      nom={`Mesure du graphique${numero}`}
                      icone={<Sigma aria-hidden />}
                      options={options.mesures.map((mesure) => ({
                        valeur: mesure,
                        libelle: mesure,
                        possible: true,
                      }))}
                      actuel={dessinees.length === 1 ? (dessinees[0] ?? "") : ""}
                      libelleAutre="Plusieurs mesures"
                      occupe={occupe}
                      onChoisir={(mesure) =>
                        onChangement({ type: "mesure", chemin: graphique.chemin, mesure })
                      }
                    />
                  );
                })}
                {contenu.graphiques.map((graphique, i) => {
                  // Le clic sur une barre ou une part, au clavier : les catégories reçues.
                  if (!AVEC_MISE_EN_AVANT.has(graphique.composition)) return null;
                  if (!("categories" in graphique.donnees)) return null;
                  const numero = contenu.graphiques.length > 1 ? ` ${i + 1}` : "";
                  return (
                    <MenuPossibles
                      key={graphique.chemin}
                      nom={`Mise en avant du graphique${numero}`}
                      icone={<Highlighter aria-hidden />}
                      options={[
                        { valeur: AUCUNE, libelle: "Aucune", possible: true },
                        ...graphique.donnees.categories.map((categorie) => ({
                          valeur: categorie,
                          libelle: categorie,
                          possible: true,
                        })),
                      ]}
                      actuel={graphique.mise_en_avant ?? AUCUNE}
                      occupe={occupe}
                      onChoisir={(valeur) =>
                        onChangement({
                          type: "mise_en_avant",
                          chemin: graphique.chemin,
                          modalite: valeur === AUCUNE ? null : valeur,
                        })
                      }
                    />
                  );
                })}
                <label className="flex items-center justify-between gap-3 text-body-sm text-ink">
                  En annexe
                  <Switch
                    checked={contenu.annexe}
                    aria-disabled={occupe || undefined}
                    className={SWITCH_INACTIF}
                    onCheckedChange={(valeur) =>
                      changer({ type: "annexe", chemin: contenu.chemin, valeur })
                    }
                  />
                </label>
                <label className="flex items-center justify-between gap-3 text-body-sm text-ink">
                  Diapositive clé
                  <Switch
                    checked={contenu.cle}
                    aria-disabled={occupe || undefined}
                    className={SWITCH_INACTIF}
                    onCheckedChange={(valeur) =>
                      changer({ type: "cle", chemin: contenu.chemin, valeur })
                    }
                  />
                </label>
                <div className="flex flex-wrap gap-2">
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    aria-disabled={occupe || versAvant === null || undefined}
                    className={inactif}
                    onClick={() => {
                      if (versAvant !== null)
                        changer({ type: "ordre", chemin: contenu.chemin, vers: versAvant });
                    }}
                  >
                    <ArrowLeft aria-hidden />
                    Avancer
                  </Button>
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    aria-disabled={occupe || versApres === null || undefined}
                    className={inactif}
                    onClick={() => {
                      if (versApres !== null)
                        changer({ type: "ordre", chemin: contenu.chemin, vers: versApres });
                    }}
                  >
                    <ArrowRight aria-hidden />
                    Reculer
                  </Button>
                  <Button
                    type="button"
                    variant="destructive"
                    size="sm"
                    aria-disabled={occupe || undefined}
                    className={inactif}
                    onClick={() => changer({ type: "supprimer", chemin: contenu.chemin })}
                  >
                    <Trash2 aria-hidden />
                    Supprimer
                  </Button>
                </div>
              </>
            ) : (
              <p className="text-caption text-mute">
                Cette diapositive ne change que par ses textes : clique-les pour les modifier.
              </p>
            )}
            {possibles && possibles.analyses.length > 0 ? (
              <DropdownMenu {...menuAjout}>
                <DropdownMenuTrigger asChild>
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    aria-disabled={occupe || undefined}
                    className={inactif}
                  >
                    <Plus aria-hidden />
                    Ajouter une diapositive
                    <ChevronDown aria-hidden className="ml-auto" />
                  </Button>
                </DropdownMenuTrigger>
                <DropdownMenuContent align="start" className="w-72">
                  {possibles.analyses.map((analyse) => (
                    <DropdownMenuItem key={analyse.id} onSelect={() => onAjouter(analyse.id)}>
                      <span className="min-w-0 break-words">
                        {analyse.description || analyse.id}
                      </span>
                    </DropdownMenuItem>
                  ))}
                </DropdownMenuContent>
              </DropdownMenu>
            ) : null}
          </div>
        )}
      </div>

      <div className="grid gap-2 border-t border-hairline p-3">
        {erreur ? (
          <p role="alert" className="text-body-sm text-error-deep">
            {erreur}
          </p>
        ) : null}
        <div className="flex flex-wrap gap-2">
          <Button
            type="button"
            variant="outline"
            size="sm"
            aria-disabled={retourInactif || undefined}
            className={inactif}
            onClick={retourInactif ? undefined : onRetourArriere}
          >
            <Undo2 aria-hidden />
            Retour arrière
          </Button>
          <Button type="button" variant="ghost" size="sm" onClick={onAnnuler}>
            Annuler
          </Button>
          <Button
            type="button"
            size="sm"
            // Le clic qui quitte un texte ouvert vaut aussi : le bouton reçoit la souris même inactif.
            className={classes(
              "ml-auto",
              publierInactif &&
                "opacity-50 hover:bg-primary motion-safe:active:not-aria-[haspopup]:scale-100",
            )}
            aria-disabled={publierInactif || undefined}
            onClick={publierInactif ? undefined : onPublier}
          >
            Publier
          </Button>
        </div>
      </div>
    </section>
  );
}
