import { useEffect, useRef, useState, type KeyboardEvent } from "react";
import { Check, ChevronDown, Cpu, Settings2 } from "lucide-react";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import {
  Command,
  CommandGroup,
  CommandInput,
  CommandItem,
  CommandList,
} from "@/components/ui/command";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { Infobulle } from "@/components/Infobulle";
import type { CibleParametres } from "@/features/parametres/rubriques";
import type { ListeModeles } from "@/lib/projets";
import { defautAChoisir } from "@/features/modeleDefaut/modeleDefaut";
import { dernierGesteAuClavier } from "@/lib/modalite";
import { classes, declencheurBarre, focusRing, lienRubrique } from "@/lib/ui";
import {
  creerChangementModele,
  type AttenteChangementModele,
  type ChangementModele,
} from "./changementModele";
import { etatAucunModeleLocal } from "./modeleLocal";
import { groupesSelecteur, libelleOrigine, origineModele } from "./selecteurModele";
import { useRenduTenu } from "./useRenduTenu";

interface Props {
  catalogue: ListeModeles | null;
  sensible: boolean;
  modeleAgent: string | null;
  modeleFil: string | null;
  modeleProjet: string | null;
  /** L'état du fil n'est pas lu : son modèle est inconnu, aucun autre n'est annoncé à sa place. */
  filNonLu?: boolean;
  nombreMessages: number;
  /** Nom de l'agent qui fixe le modèle (infobulle du déclencheur verrouillé). */
  nomAgent?: string | null;
  disabled?: boolean;
  /** Spec 61 : fenêtre étroite, l'icône seule (le nom accessible reste complet). */
  compact?: boolean;
  onChoisir: (id: string, ligne: string | null) => void;
  onOuvrirParametres?: (rubrique: string, cible?: CibleParametres) => void;
  onOuvrir?: () => void;
}

/** Projet sensible sans modèle local utilisable : la phrase et le lien vers Fournisseurs. */
export function AvertissementAucunLocal({
  catalogue,
  sensible,
  onOuvrirParametres,
}: Pick<Props, "catalogue" | "sensible" | "onOuvrirParametres">) {
  const aucunLocal = catalogue ? etatAucunModeleLocal(catalogue.modeles, sensible) : null;
  if (!aucunLocal) return null;
  return (
    <div
      role="status"
      className="flex flex-wrap items-center gap-2 rounded-sm border border-warning bg-warning-soft px-3 py-1.5 text-caption text-warning-deep"
    >
      <span>{aucunLocal.phrase}</span>
      {onOuvrirParametres ? (
        <button
          type="button"
          onClick={() => onOuvrirParametres(aucunLocal.rubrique)}
          className={lienRubrique}
        >
          Ouvrir Fournisseurs
        </button>
      ) : null}
    </div>
  );
}

/** Le nom dans le bouton. `null` : fil pas encore lu, le nom précédent reste un instant (spec 106). */
function NomModele({ nom, indisponible }: { nom: string | null; indisponible: boolean }) {
  const tenu = useRenduTenu("modele", nom === null ? null : { nom, grise: false });
  return (
    <span className={classes("truncate", indisponible && "text-warning-deep")}>
      {tenu?.nom ?? "Modèle du fil"}
    </span>
  );
}

const lienPied = classes(
  "inline-flex items-center gap-1.5 rounded-sm text-body-sm text-body underline-offset-4 hover:underline",
  focusRing,
);

/**
 * cmdk choisit la ligne active sur Entrée reçue n'importe où dans `Command` : un bouton du menu
 * garde Entrée et Espace pour lui (Échap remonte, le menu se ferme).
 */
function garderActivation(event: KeyboardEvent<HTMLButtonElement>) {
  if (event.key === "Enter" || event.key === " ") event.stopPropagation();
}

/**
 * Sélecteur de modèle près de la saisie (specs 33, 34 et 73) : menu cherchable, un groupe par
 * fournisseur connecté, modèles actifs seulement ; grise les modèles sans outils, ne garde que les
 * locaux en projet sensible, dit quand le modèle retenu n'est plus disponible et demande
 * confirmation avant de changer de modèle en cours de fil.
 */
export function SelecteurModele({
  catalogue,
  sensible,
  modeleAgent,
  modeleFil,
  modeleProjet,
  filNonLu = false,
  nombreMessages,
  nomAgent = null,
  disabled = false,
  compact = false,
  onChoisir,
  onOuvrirParametres,
  onOuvrir,
}: Props) {
  const [ouvert, setOuvert] = useState(false);
  // DESIGN.md (Motion) : ouvert ou fermé au clavier, le menu ne s'anime pas.
  const [anime, setAnime] = useState(true);
  const [recherche, setRecherche] = useState("");
  const [actif, setActif] = useState("");
  const [attente, setAttente] = useState<AttenteChangementModele | null>(null);
  const [annonce, setAnnonce] = useState("");
  const triggerRef = useRef<HTMLButtonElement>(null);
  const listeRef = useRef<HTMLDivElement>(null);
  // Une confirmation s'ouvre à la fermeture du menu : le focus reste à la boîte de dialogue.
  const confirmationDemandee = useRef(false);
  // Une machine par choix, créée dans le gestionnaire d'événement ; elle lit rappel et catalogue
  // par `dernier` à l'application (après la confirmation), donc jamais des valeurs périmées.
  const [machine, setMachine] = useState<ChangementModele | null>(null);
  const dernier = useRef({ onChoisir, catalogue });
  useEffect(() => {
    dernier.current = { onChoisir, catalogue };
  }, [onChoisir, catalogue]);

  if (!catalogue) return null;

  // Spec 61 : le message « aucun modèle local » sort de la barre (`AvertissementAucunLocal`).
  if (etatAucunModeleLocal(catalogue.modeles, sensible)) return null;

  const { modele, origine } = origineModele({
    agent: modeleAgent,
    fil: modeleFil,
    projet: modeleProjet,
    defaut: catalogue.defaut,
  });
  const nonLu = filNonLu && origine !== "agent";
  // Spec 94 : rien n'est choisi, la valeur de repli n'est ni nommée, ni cochée, ni « l'actuel » d'un
  // changement (la choisir pour ce fil doit compter).
  const aChoisir = !nonLu && origine === "defaut" && defautAChoisir(catalogue);
  const sansNom = nonLu || aChoisir;
  const idRetenu = sansNom ? "" : modele;
  const entreeRetenue = catalogue.modeles.find((m) => m.id === idRetenu);
  const nomRetenu = nonLu
    ? "celui du fil"
    : aChoisir
      ? "à choisir"
      : (entreeRetenue?.nom ?? idRetenu);
  const tous = groupesSelecteur(catalogue.modeles, { sensible, recherche: "", retenu: idRetenu });
  const groupes = recherche.trim()
    ? groupesSelecteur(catalogue.modeles, { sensible, recherche, retenu: idRetenu })
    : tous;
  const choisissables = tous.flatMap((g) => g.modeles).filter((o) => !o.grise);
  // Spec 73 : aucun modèle disponible l'emporte sur « <nom> indisponible ».
  const aucunModele = tous.length === 0;
  // Un modèle retenu sans entrée a été retiré du catalogue.
  const indisponible = !aucunModele && !sansNom && entreeRetenue?.disponible !== true;
  const verrouilleParAgent = origine === "agent";
  const verrou = disabled || verrouilleParAgent;
  const libelle = nonLu ? "Pas encore lu" : libelleOrigine(origine);
  const nomAccessible = aucunModele
    ? "Modèle : aucun modèle disponible"
    : aChoisir
      ? "Modèle : à choisir"
      : `Modèle : ${nomRetenu}${indisponible ? " (indisponible)" : ""}, ${libelle.toLowerCase()}`;
  const infobulle = verrouilleParAgent
    ? `Choisi par l'agent${nomAgent ? ` ${nomAgent}` : ""}`
    : aucunModele
      ? "Aucun modèle"
      : aChoisir
        ? "Modèle par défaut à choisir"
        : nonLu
          ? "Modèle du fil, pas encore lu"
          : `${nomRetenu} · ${libelle}`;

  function ouvrirMenu(o: boolean) {
    if (o && verrou) return;
    setOuvert(o);
    setAnime(!dernierGesteAuClavier());
    if (!o) return;
    onOuvrir?.();
    setRecherche("");
    // Le menu s'ouvre sur le modèle retenu, sinon sur le premier choisissable.
    const surRetenu = choisissables.some((c) => c.id === idRetenu);
    setActif(surRetenu ? idRetenu : (choisissables[0]?.id ?? ""));
  }

  function ouvrirFournisseurs(cible?: CibleParametres) {
    ouvrirMenu(false);
    onOuvrirParametres?.("fournisseurs", cible);
  }

  function changerDefaut() {
    ouvrirMenu(false);
    onOuvrirParametres?.("general");
  }

  function surChoix(idCible: string) {
    const cible = tous.flatMap((g) => g.modeles).find((o) => o.id === idCible);
    if (!cible || cible.grise) return;
    const nouvelle = creerChangementModele((id, ligne) => {
      const { onChoisir: choisir, catalogue: courant } = dernier.current;
      choisir(id, ligne);
      const nomCible = courant?.modeles.find((m) => m.id === id)?.nom ?? id;
      setAnnonce(ligne ?? `Modèle sélectionné : ${nomCible}.`);
    });
    nouvelle.demander(
      {
        id: idRetenu,
        nom: nonLu ? "modèle du fil" : aChoisir ? "modèle par défaut" : nomRetenu,
      },
      { id: cible.id, nom: cible.nom },
      nombreMessages,
    );
    const enAttente = nouvelle.enAttente();
    confirmationDemandee.current = enAttente !== null;
    setMachine(nouvelle);
    setAttente(enAttente);
    ouvrirMenu(false);
  }

  function confirmer() {
    machine?.confirmer();
    setAttente(null);
  }

  function annuler() {
    machine?.annuler();
    setAttente(null);
  }

  return (
    <div className="flex min-w-0 items-center">
      <Popover open={ouvert} onOpenChange={ouvrirMenu}>
        {/* L'origine du choix (agent, fil, projet, défaut) passe en infobulle : la barre reste
            sobre. Le nom accessible la contient déjà : l'infobulle ne s'annonce pas en plus. */}
        <Infobulle libelle={infobulle} annoncee={false}>
          <PopoverTrigger asChild>
            <Button
              ref={triggerRef}
              type="button"
              variant="ghost"
              aria-label={nomAccessible}
              aria-disabled={verrou || undefined}
              className={classes(
                declencheurBarre,
                "h-7 w-auto max-w-56 font-normal",
                verrou && "cursor-not-allowed opacity-60 hover:bg-transparent",
              )}
            >
              <Cpu aria-hidden className="size-4 shrink-0" />
              {compact ? null : aucunModele ? (
                <span className="truncate text-warning-deep">Aucun modèle</span>
              ) : (
                <>
                  <NomModele
                    nom={nonLu ? null : aChoisir ? "Modèle à choisir" : nomRetenu}
                    indisponible={indisponible}
                  />
                  {indisponible ? <span className="text-caption">indisponible</span> : null}
                  <ChevronDown aria-hidden className="size-3.5 shrink-0" />
                </>
              )}
            </Button>
          </PopoverTrigger>
        </Infobulle>
        <PopoverContent
          side="top"
          align="start"
          collisionPadding={8}
          className={classes(
            "max-h-100 w-80 max-w-(--radix-popover-content-available-width) gap-0 overflow-hidden p-0",
            !anime && "data-open:animate-none data-closed:animate-none",
          )}
          onOpenAutoFocus={() => {
            const ligne = listeRef.current?.querySelector(`[data-value="${CSS.escape(actif)}"]`);
            ligne?.scrollIntoView({ block: "nearest" });
          }}
          onCloseAutoFocus={(event) => {
            if (confirmationDemandee.current) event.preventDefault();
          }}
        >
          {aucunModele && catalogue.defaut_etat?.etat === "aucun_modele" ? (
            <div className="grid justify-items-start gap-3 p-4">
              <p className="text-body-sm text-ink">Aucun modèle actif.</p>
              <Button type="button" size="sm" onClick={() => ouvrirFournisseurs()}>
                Activer un modèle
              </Button>
            </div>
          ) : aucunModele ? (
            <div className="grid justify-items-start gap-3 p-4">
              <p className="text-body-sm text-ink">Aucun fournisseur connecté.</p>
              <Button type="button" size="sm" onClick={() => ouvrirFournisseurs({ ajout: true })}>
                Ajouter un fournisseur
              </Button>
            </div>
          ) : (
            <Command
              // cmdk nomme le champ par ce libellé (`aria-labelledby`), pas par son `aria-label`.
              label="Chercher un modèle"
              shouldFilter={false}
              value={actif}
              onValueChange={setActif}
              className="min-h-0 flex-1"
            >
              <CommandInput
                aria-label="Chercher un modèle"
                placeholder="Chercher un modèle"
                value={recherche}
                onValueChange={setRecherche}
              />
              {/* Spec 33 : l'origine du choix reste lisible, dans le menu et dans le nom accessible. */}
              <p className="px-3 pt-2 text-caption text-mute">
                Modèle retenu : {nomRetenu} ({libelle.toLowerCase()})
              </p>
              {indisponible ? (
                <div className="mx-2 mt-2 grid justify-items-start gap-1 rounded-sm bg-warning-soft px-2 py-1.5 text-caption text-warning-deep">
                  <span>
                    {nomRetenu} n'est plus disponible :{" "}
                    {entreeRetenue
                      ? (entreeRetenue.raison ?? "fournisseur retiré")
                      : "modèle retiré"}
                    . Choisis un autre modèle.
                  </span>
                  <button
                    type="button"
                    onKeyDown={garderActivation}
                    onClick={() =>
                      ouvrirFournisseurs(
                        entreeRetenue ? { fournisseur: entreeRetenue.fournisseur.id } : undefined,
                      )
                    }
                    className={classes(lienRubrique, "text-warning-deep underline")}
                  >
                    Ouvrir Fournisseurs
                  </button>
                </div>
              ) : null}
              <CommandList ref={listeRef} className="min-h-0 flex-1 px-1 pb-1">
                {groupes.length === 0 ? (
                  <p className="py-6 text-center text-body-sm text-mute">
                    Aucun modèle ne correspond.
                  </p>
                ) : null}
                {groupes.map((groupe) => (
                  <CommandGroup
                    key={groupe.fournisseur.id}
                    heading={
                      <span className="flex items-center gap-1.5 px-2 pt-3 pb-1 font-mono text-caption-mono text-mute">
                        {groupe.fournisseur.nom}
                        {groupe.locale ? (
                          <span className="rounded-full bg-canvas-soft px-1 font-sans text-caption text-body">
                            local
                          </span>
                        ) : null}
                      </span>
                    }
                  >
                    {groupe.modeles.map((option) => (
                      <CommandItem
                        key={option.id}
                        value={option.id}
                        disabled={option.grise}
                        onSelect={surChoix}
                      >
                        <span className="grid min-w-0 flex-1">
                          <span className="truncate text-body-sm text-ink">{option.nom}</span>
                          {option.mention ? (
                            <span className="text-caption text-mute">{option.mention}</span>
                          ) : null}
                        </span>
                        {option.prix ? (
                          <span className="shrink-0 font-mono text-code text-mute tabular-nums">
                            {option.prix}
                          </span>
                        ) : null}
                        {option.retenu ? (
                          <Check aria-label="Modèle retenu" className="size-4 text-ink" />
                        ) : null}
                      </CommandItem>
                    ))}
                  </CommandGroup>
                ))}
              </CommandList>
              <div className="grid justify-items-start gap-1.5 border-t border-hairline px-3 py-2">
                <button
                  type="button"
                  onKeyDown={garderActivation}
                  onClick={changerDefaut}
                  className={lienPied}
                >
                  <Cpu aria-hidden className="size-4" />
                  Changer le modèle par défaut
                </button>
                <button
                  type="button"
                  onKeyDown={garderActivation}
                  onClick={() => ouvrirFournisseurs()}
                  className={lienPied}
                >
                  <Settings2 aria-hidden className="size-4" />
                  Gérer les fournisseurs
                </button>
              </div>
            </Command>
          )}
        </PopoverContent>
      </Popover>
      <span role="status" aria-live="polite" className="sr-only">
        {annonce}
      </span>

      <AlertDialog
        open={attente !== null}
        onOpenChange={(o) => {
          if (!o) annuler();
        }}
      >
        <AlertDialogContent
          onCloseAutoFocus={(event) => {
            event.preventDefault();
            confirmationDemandee.current = false;
            triggerRef.current?.focus();
          }}
        >
          <AlertDialogHeader>
            <AlertDialogTitle>{attente?.titre}</AlertDialogTitle>
            <AlertDialogDescription>{attente?.texte}</AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel onClick={annuler}>Annuler</AlertDialogCancel>
            <AlertDialogAction onClick={confirmer}>Changer de modèle</AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
}
