/** Pastille « à confirmer » : du texte, lisible par un lecteur d'écran, pas seulement une couleur. */
export function PastilleAConfirmer({ champ }: { champ: string }) {
  return (
    <span className="rounded-sm bg-canvas-soft-2 px-1.5 py-0.5 text-caption text-ink">
      <span className="sr-only">{champ} : </span>à confirmer
    </span>
  );
}
