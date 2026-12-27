// Spec 112 : changer une grille et rétablir une version passent par la file, qu'un tour de l'agent peut
// retenir des minutes. L'attente et le refus sont gardés ici, par projet et tableau : fermer le panneau
// ne les perd pas.

import { useSyncExternalStore } from "react";
import { creerEtatPartage } from "@/lib/etatPartage";
import { messageErreur } from "@/lib/ui";

interface Ecriture {
  /** Ce qui attend la file, à dire ; `null` : rien. */
  attente: string | null;
  /** Le dernier refus, jusqu'à ce qu'on le ferme ou qu'une autre écriture parte. */
  refus: string | null;
  /** Les écritures abouties : une de plus fait relire le tableau. */
  faites: number;
}

const RIEN: Ecriture = { attente: null, refus: null, faites: 0 };
const ecritures = creerEtatPartage<ReadonlyMap<string, Ecriture>>(new Map());

const lire = (cle: string) => ecritures.lire().get(cle) ?? RIEN;
const noter = (cle: string, champs: Partial<Ecriture>) =>
  ecritures.changer((toutes) => new Map(toutes).set(cle, { ...lire(cle), ...champs }));

export function useEcriture(cle: string): Ecriture {
  return useSyncExternalStore(ecritures.abonner, () => lire(cle));
}

export function oublierRefus(cle: string) {
  noter(cle, { refus: null });
}

/** Une seule écriture à la fois par tableau : pendant l'attente, une autre est ignorée. */
export async function ecrireTableau(
  cle: string,
  {
    quoi,
    echec,
    envoyer,
    suite,
  }: {
    quoi: string;
    echec: string;
    envoyer: () => Promise<unknown>;
    /** Après l'écriture, avant la fin de l'attente. */
    suite: () => Promise<void>;
  },
) {
  if (lire(cle).attente !== null) return;
  noter(cle, {
    attente: `${quoi} : en attente. Si l'agent répond, le changement passe après sa réponse.`,
    refus: null,
  });
  try {
    await envoyer();
    await suite();
    noter(cle, { attente: null, faites: lire(cle).faites + 1 });
  } catch (e) {
    noter(cle, { attente: null, refus: `${echec} : ${messageErreur(e)}` });
  }
}
