import type { Pastille } from "./fournisseurs";

const CLASSES_PASTILLE: Record<Pastille, string> = {
  success: "bg-success",
  error: "bg-error",
  warning: "bg-warning",
  mute: "border-2 border-hairline-strong",
};

/** Pastille d'état (spec 72), 8 px : pleine pour un état sûr, contour sinon. Jamais seule. */
export function PastilleFournisseur({
  pastille,
  enCours = false,
}: {
  pastille: Pastille;
  enCours?: boolean;
}) {
  return (
    <span
      aria-hidden="true"
      className={`size-2 shrink-0 rounded-full ${CLASSES_PASTILLE[pastille]} ${
        enCours ? "motion-safe:animate-pulse" : ""
      }`}
    />
  );
}
