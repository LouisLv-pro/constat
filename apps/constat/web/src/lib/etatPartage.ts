/**
 * Un état tenu hors des composants : il survit à la fermeture de ce qui le montre. À lire avec
 * `useSyncExternalStore`. `changer` reçoit et rend une valeur immuable.
 */
export function creerEtatPartage<T>(depart: T) {
  let valeur = depart;
  const abonnes = new Set<() => void>();
  return {
    lire: () => valeur,
    changer(suivant: (valeur: T) => T) {
      valeur = suivant(valeur);
      for (const prevenir of abonnes) prevenir();
    },
    abonner(prevenir: () => void) {
      abonnes.add(prevenir);
      return () => {
        abonnes.delete(prevenir);
      };
    },
  };
}
