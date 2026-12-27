import { useRef, useState } from "react";
import { Globe, Sparkles, Upload } from "lucide-react";
import { Infobulle } from "@/components/Infobulle";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";
import {
  composerMarque,
  definirLogoDepuisAdresse,
  extraireMarque,
  lancerAssistant,
  type PropositionMarque,
  type ResultatExtraction,
  type ResultatMarque,
  type RolesMarque,
} from "@/lib/projets";
import { useRaisonAssistant } from "@/features/modeleDefaut/useRaisonAssistant";
import { classes, focusRing, messageErreur } from "@/lib/ui";
import {
  MAX_ADRESSES,
  ROLES_COULEUR,
  ROLES_POLICE,
  adressesDepuisTexte,
  ajouterAdresse,
  avertissementContraste,
  contraste,
  couleurSure,
  fusionnerRoles,
  peutLireAussi,
  policeSure,
  problemeRoles,
  rolesAComposer,
  rolesInitiaux,
  type RoleMarque,
} from "./marqueLiens";

interface Props {
  projet: string;
  /** Une marque est déjà enregistrée : un logo candidat peut lui être ajouté. */
  aMarque: boolean;
  onChange: () => Promise<void>;
  /** Résultat d'un enregistrement : ses avertissements s'affichent comme ceux de la spec 03. */
  onResultat: (resultat: ResultatMarque) => void;
}

const LIBELLES: Record<RoleMarque, string> = {
  primaire: "Primaire",
  fond: "Fond",
  texte: "Texte",
  accent: "Accent",
  titres: "Titres",
  corps: "Corps",
};

const AUCUN = "__aucun";

/** Sélecteur d'un rôle : valeur d'un candidat, ou rien. */
function SelecteurRole({
  role,
  valeur,
  options,
  onChoix,
}: {
  role: RoleMarque;
  valeur: string | null;
  options: string[];
  onChoix: (valeur: string | null) => void;
}) {
  // La valeur courante reste choisissable même si elle ne figure pas parmi les candidats
  // (le fond blanc par défaut de la proposition, par exemple).
  const toutes = valeur && !options.includes(valeur) ? [valeur, ...options] : options;
  const estCouleurRole = (ROLES_COULEUR as readonly string[]).includes(role);
  return (
    <div className="flex items-center gap-2">
      {estCouleurRole ? (
        <span
          aria-hidden
          className="size-5 shrink-0 rounded-sm border border-hairline-strong"
          style={{ backgroundColor: couleurSure(valeur) }}
        />
      ) : null}
      <Select value={valeur ?? AUCUN} onValueChange={(v) => onChoix(v === AUCUN ? null : v)}>
        <SelectTrigger size="sm" aria-label={`Rôle ${LIBELLES[role]}`} className="min-w-0 flex-1">
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          <SelectItem value={AUCUN}>À choisir</SelectItem>
          {toutes.map((o) => (
            <SelectItem key={o} value={o}>
              {o}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
    </div>
  );
}

/** « À partir d'un site » (spec 19), avec « Proposer les rôles » de l'assistant (spec 20). */
export function MarqueDepuisSite({ projet, aMarque, onChange, onResultat }: Props) {
  const entreeFichiers = useRef<HTMLInputElement>(null);
  const [texte, setTexte] = useState("");
  const [fichiers, setFichiers] = useState<File[]>([]);
  const [extraction, setExtraction] = useState<ResultatExtraction | null>(null);
  const [lues, setLues] = useState<string[]>([]);
  const [roles, setRoles] = useState<RolesMarque | null>(null);
  const [nom, setNom] = useState("");
  const [occupe, setOccupe] = useState(false);
  const [erreur, setErreur] = useState<string | null>(null);
  const [rejets, setRejets] = useState<string[]>([]);
  const [info, setInfo] = useState<string | null>(null);
  const raisonAssistant = useRaisonAssistant("marque", projet);

  async function agir<T>(action: () => Promise<T>): Promise<T | undefined> {
    setOccupe(true);
    setErreur(null);
    setInfo(null);
    try {
      return await action();
    } catch (e) {
      setErreur(messageErreur(e));
      return undefined;
    } finally {
      setOccupe(false);
    }
  }

  async function lire(adresses: string[]) {
    if (adresses.length > MAX_ADRESSES) {
      setErreur(`${MAX_ADRESSES} adresses au plus par lecture.`);
      return;
    }
    if (adresses.length === 0 && fichiers.length === 0) {
      setErreur("Donne une adresse ou dépose un fichier .css ou .html.");
      return;
    }
    const resultat = await agir(() => extraireMarque(projet, adresses, fichiers));
    if (!resultat) return;
    setExtraction(resultat);
    setLues(adresses);
    setTexte(adresses.join("\n"));
    setRoles(rolesInitiaux(resultat.proposition));
    setNom((actuel) => actuel || resultat.candidats.nom || "");
    setRejets([]);
  }

  async function proposerRoles() {
    if (!extraction) return;
    const sortie = await agir(() =>
      lancerAssistant<PropositionMarque>("marque", projet, extraction.candidats),
    );
    if (!sortie) return;
    setRejets(sortie.rejets);
    if (sortie.etat === "propose" && sortie.proposition) {
      const proposition = sortie.proposition;
      setRoles((actuels) =>
        actuels ? fusionnerRoles(actuels, proposition) : rolesInitiaux(proposition),
      );
    } else if (sortie.etat === "refuse") {
      setErreur(sortie.rejets[0] ?? "L'assistant a refusé la demande.");
    } else {
      setErreur(
        "L'assistant n'a pas rendu de proposition lisible. Les rôles restent ceux des règles.",
      );
    }
  }

  async function enregistrer() {
    if (!roles) return;
    const probleme = problemeRoles(roles);
    if (probleme) {
      setErreur(probleme);
      return;
    }
    const resultat = await agir(() =>
      composerMarque(projet, rolesAComposer(roles) as RolesMarque, nom.trim() || "Marque", lues),
    );
    if (!resultat) return;
    onResultat(resultat);
    setInfo("Marque enregistrée.");
    await onChange();
  }

  async function utiliserLogo(adresse: string) {
    const resultat = await agir(() => definirLogoDepuisAdresse(projet, adresse));
    if (!resultat) return;
    onResultat(resultat);
    setInfo("Logo enregistré.");
    await onChange();
  }

  const candidats = extraction?.candidats;
  const couleurs = candidats?.couleurs.map((c) => c.valeur) ?? [];
  const polices = candidats?.polices.map((p) => p.nom) ?? [];
  const ratio = roles ? contraste(roles.texte, roles.fond) : null;
  const avertissement = avertissementContraste(ratio);
  const nonLus = extraction?.liens_non_lus ?? [];

  return (
    <section
      aria-label="À partir d'un site"
      className="grid gap-3 rounded-md border border-hairline p-3"
    >
      <h3 className="text-body-sm-strong text-ink">À partir d'un site</h3>
      <p className="text-caption text-mute">
        Donne l'adresse du site (une par ligne, {MAX_ADRESSES} au plus) ou dépose des fichiers .css
        ou .html. Seules ces adresses sont lues : les feuilles de style liées te sont proposées.
      </p>
      <label className="grid gap-1 text-caption text-mute">
        Adresses
        <Textarea
          value={texte}
          onChange={(event) => setTexte(event.target.value)}
          placeholder="https://exemple.fr"
          rows={2}
          className="text-body-sm"
        />
      </label>
      <input
        ref={entreeFichiers}
        type="file"
        multiple
        accept=".css,.html,.htm"
        hidden
        aria-label="Choisir des fichiers .css ou .html"
        onChange={(event) => {
          setFichiers([...(event.target.files ?? [])]);
          event.target.value = "";
        }}
      />
      <div className="flex flex-wrap items-center gap-2">
        <Button
          type="button"
          variant="outline"
          size="sm"
          disabled={occupe}
          onClick={() => entreeFichiers.current?.click()}
        >
          <Upload aria-hidden />
          Déposer des fichiers
        </Button>
        {fichiers.length > 0 ? (
          <span className="text-caption text-mute">{fichiers.map((f) => f.name).join(", ")}</span>
        ) : null}
        <Button
          type="button"
          size="sm"
          disabled={occupe}
          onClick={() => void lire(adressesDepuisTexte(texte))}
        >
          <Globe aria-hidden />
          {occupe && !extraction ? "Lecture en cours" : "Extraire"}
        </Button>
      </div>

      {extraction && roles && candidats ? (
        <div className="grid gap-3">
          {extraction.erreurs.length > 0 ? (
            <ul aria-label="Adresses en échec" className="grid gap-1">
              {extraction.erreurs.map((e, i) => (
                // Plusieurs fichiers invalides peuvent porter la même adresse : l'indice départage.
                <li key={`${i}-${e.adresse}`} className="text-caption text-warning-deep">
                  {e.adresse} : {e.raison}
                </li>
              ))}
            </ul>
          ) : null}

          <label className="grid gap-1 text-caption text-mute">
            Nom de la marque
            <Input value={nom} maxLength={60} onChange={(event) => setNom(event.target.value)} />
          </label>

          <div className="flex flex-wrap items-center gap-2">
            <Button
              type="button"
              variant="outline"
              size="sm"
              disabled={occupe || raisonAssistant !== null}
              aria-describedby={raisonAssistant ? "raison-marque" : undefined}
              onClick={() => void proposerRoles()}
            >
              <Sparkles aria-hidden />
              Proposer les rôles
            </Button>
            <span className="text-caption text-mute">
              Un assistant choisit parmi les candidats ; rien n'est enregistré avant ton accord.
            </span>
          </div>
          {raisonAssistant ? (
            <p id="raison-marque" className="text-caption text-mute">
              {raisonAssistant}
            </p>
          ) : null}
          {rejets.length > 0 ? (
            <ul aria-label="Valeurs écartées par le code" className="grid gap-1">
              {rejets.map((r) => (
                <li key={r} className="text-caption text-mute">
                  {r}
                </li>
              ))}
            </ul>
          ) : null}

          <div className="grid gap-2 sm:grid-cols-2">
            {[...ROLES_COULEUR, ...ROLES_POLICE].map((role) => (
              <div key={role} className="grid gap-1">
                <span className="text-caption text-mute">{LIBELLES[role]}</span>
                <SelecteurRole
                  role={role}
                  valeur={roles[role]}
                  options={(ROLES_COULEUR as readonly string[]).includes(role) ? couleurs : polices}
                  onChoix={(valeur) => setRoles({ ...roles, [role]: valeur })}
                />
              </div>
            ))}
          </div>

          <p className="text-body-sm text-ink" role="status">
            Contraste texte sur fond :{" "}
            {ratio === null ? "non calculable" : String(ratio).replace(".", ",")}
          </p>
          {avertissement ? <p className="text-caption text-warning-deep">{avertissement}</p> : null}

          <div
            aria-label="Aperçu de la couverture"
            className="grid gap-2 rounded-md border border-hairline p-4"
            style={{ backgroundColor: couleurSure(roles.fond) }}
          >
            <p
              className="text-display-md"
              style={{ color: couleurSure(roles.primaire), fontFamily: policeSure(roles.titres) }}
            >
              {nom || "Titre du support"}
            </p>
            <p
              className="text-body-md"
              style={{ color: couleurSure(roles.texte), fontFamily: policeSure(roles.corps) }}
            >
              Un texte courant, aux couleurs choisies.
            </p>
            <span
              aria-hidden
              className="h-1 w-16 rounded-sm"
              style={{ backgroundColor: couleurSure(roles.accent) ?? couleurSure(roles.primaire) }}
            />
          </div>

          {nonLus.length > 0 ? (
            <div className="grid gap-1">
              <p className="text-caption text-mute">Liens cités par la page, non lus</p>
              <ul aria-label="Liens non lus" className="grid gap-1">
                {nonLus.map((lien) => (
                  <li key={lien} className="flex items-center gap-2">
                    <span className="min-w-0 flex-1 truncate text-caption text-ink">{lien}</span>
                    {peutLireAussi(lien) ? (
                      <Button
                        type="button"
                        variant="outline"
                        size="sm"
                        disabled={occupe || lues.length >= MAX_ADRESSES}
                        onClick={() => void lire(ajouterAdresse(lues, lien))}
                      >
                        Lire aussi
                      </Button>
                    ) : null}
                  </li>
                ))}
              </ul>
            </div>
          ) : null}

          {candidats.logos.length > 0 ? (
            <div className="grid gap-1">
              <p className="text-caption text-mute">
                Logos candidats (adresses seulement, rien n'est téléchargé avant ton choix)
              </p>
              <ul aria-label="Logos candidats" className="grid gap-1">
                {candidats.logos.map((adresse) => (
                  <li key={adresse} className="flex items-center gap-2">
                    <span className="min-w-0 flex-1 truncate text-caption text-ink">{adresse}</span>
                    {aMarque ? (
                      <Button
                        type="button"
                        variant="outline"
                        size="sm"
                        disabled={occupe}
                        onClick={() => void utiliserLogo(adresse)}
                      >
                        Utiliser ce logo
                      </Button>
                    ) : (
                      // Bouton inactif : la raison passe par une infobulle sur son enveloppe, qui
                      // reste focalisable (un bouton `disabled` ne reçoit ni survol ni focus).
                      <Infobulle libelle="Enregistre d'abord la marque">
                        <span tabIndex={0} className={classes("inline-flex rounded-sm", focusRing)}>
                          <Button type="button" variant="outline" size="sm" disabled>
                            Utiliser ce logo
                          </Button>
                        </span>
                      </Infobulle>
                    )}
                  </li>
                ))}
              </ul>
              {aMarque ? null : (
                <p className="text-caption text-mute">
                  Enregistre d'abord la marque pour lui ajouter un logo.
                </p>
              )}
            </div>
          ) : null}

          <div>
            <Button type="button" disabled={occupe} onClick={() => void enregistrer()}>
              Enregistrer la marque
            </Button>
          </div>
        </div>
      ) : null}

      {info ? (
        <p role="status" className="text-caption text-mute">
          {info}
        </p>
      ) : null}
      {erreur ? (
        <p role="alert" className="whitespace-pre-line break-words text-body-sm text-error-deep">
          {erreur}
        </p>
      ) : null}
    </section>
  );
}
