// Spec 94 : ce que l'interface tire de l'état du modèle par défaut. L'état vient de l'agent
// (`defaut_etat` de `lister_modeles`) : aucune règle de disponibilité n'est recalculée ici.
import { etatAucunModeleLocal } from "@/features/chat/modeleLocal";
import { origineModele, type OrigineModele } from "@/features/chat/selecteurModele";
import type { EtatDefaut, FicheProjet, ListeModeles, NomAssistant } from "@/lib/projets";

/** L'état à régler, ou `null` : prêt, catalogue pas encore lu, ou ancien serveur. */
export function etatDefaut(catalogue: ListeModeles | null): EtatDefaut | null {
  const etat = catalogue?.defaut_etat;
  return etat && etat.etat !== "pret" ? etat : null;
}

/**
 * L'état que montre la carte. Projet sensible sans modèle local : `null`, le message de la spec 34
 * reste seul affiché.
 */
export function defautARegler(
  catalogue: ListeModeles | null,
  sensible: boolean,
): EtatDefaut | null {
  if (!catalogue || etatAucunModeleLocal(catalogue.modeles, sensible)) return null;
  return etatDefaut(catalogue);
}

/**
 * Vrai quand `catalogue.defaut` ne doit pas être nommé : c'est la valeur de repli du code, pas un
 * choix. Sans fournisseur ni modèle actif, l'agent ne dit pas si un choix existe : on ne nomme pas.
 */
export function defautAChoisir(catalogue: ListeModeles | null): boolean {
  const etat = etatDefaut(catalogue);
  return etat !== null && etat.etat !== "indisponible" && !etat.fixe;
}

function texteRaison(etat: EtatDefaut): string {
  if (etat.fixe || etat.etat === "indisponible") {
    return `Le modèle par défaut n'est plus disponible${etat.raison ? ` : ${etat.raison}` : ""}.`;
  }
  if (etat.etat === "aucun_modele") return "Aucun modèle actif.";
  if (etat.etat === "aucun_fournisseur") return "Aucune clé de modèle.";
  return "Choisis d'abord un modèle par défaut.";
}

/** Pourquoi rien ne peut partir au modèle retenu, ou `null`. Seul le modèle par défaut bloque. */
export function raisonEnvoiBloque(
  catalogue: ListeModeles | null,
  origine: OrigineModele,
  sensible: boolean,
): string | null {
  if (origine !== "defaut") return null;
  const etat = defautARegler(catalogue, sensible);
  return etat ? texteRaison(etat) : null;
}

/**
 * Pourquoi un assistant ne peut pas partir, ou `null`. `relire` emploie le modèle du projet s'il en
 * a un, et tout assistant fait de même dans un projet sensible (`assistant.py`) ; sinon, c'est le
 * modèle par défaut.
 */
export function raisonAssistant(
  assistant: NomAssistant,
  catalogue: ListeModeles | null,
  projet: Pick<FicheProjet, "modele" | "sensible">,
): string | null {
  if (!catalogue) return null;
  const sensible = projet.sensible ?? false;
  const duProjet = sensible || assistant === "relire" ? projet.modele : null;
  const { origine } = origineModele({ projet: duProjet, defaut: catalogue.defaut });
  return raisonEnvoiBloque(catalogue, origine, sensible);
}
