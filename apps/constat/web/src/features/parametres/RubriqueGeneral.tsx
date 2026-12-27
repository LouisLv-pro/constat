import { useEffect, useMemo, useState } from "react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import {
  definirReglages,
  lireReglages,
  listerModeles,
  retablirReglage,
  type Reglage,
  type ReglageIgnore,
  type ResultatReglages,
} from "@/lib/projets";
import { messageErreur } from "@/lib/ui";
import { useDeclarerBrouillon } from "./ContexteBrouillons";
import { Chargement } from "./Chargement";
import {
  champReglage,
  enregistrerReglages,
  erreursSaisie,
  peutEnregistrer,
  refusParChamp,
  saisieModifiee,
  sansValeurDeRepli,
  texteValeur,
  valeurAffichee,
  type NomsModeles,
  type Saisie,
} from "./reglagesFormulaire";

// Spec 62 : la rubrique Général est un formulaire. Radix interdit une valeur vide pour un item :
// « Auto » (valeur vide côté agent) passe par ce jeton dans la liste.
const JETON_AUTO = "__auto__";

function sans(objet: Record<string, string>, cle: string): Record<string, string> {
  return Object.fromEntries(Object.entries(objet).filter(([nom]) => nom !== cle));
}

type Charge = { statut: "chargement" } | { statut: "erreur"; message: string } | { statut: "pret" };

function LigneReglage({
  reglage,
  noms,
  saisie,
  refus,
  serveur,
  occupe,
  onSaisie,
  onRetablir,
}: {
  reglage: Reglage;
  noms: NomsModeles;
  saisie: string | undefined;
  refus: string | undefined;
  /** Vrai quand le refus vient du serveur (annoncé en `role="alert"`). */
  serveur: boolean;
  occupe: boolean;
  onSaisie: (brut: string) => void;
  onRetablir: () => void;
}) {
  const champ = champReglage(reglage, noms);
  const identifiant = `reglage-${reglage.nom}`;
  const idErreur = `${identifiant}-erreur`;
  const idAide = `${identifiant}-aide`;
  const idMention = `${identifiant}-mention`;
  const source = reglage.source === "utilisateur" ? "valeur de l'utilisateur" : null;
  const aide = [
    champ.sansDefaut ? null : `Défaut : ${valeurAffichee(reglage, reglage.defaut, noms)}`,
    source,
  ]
    .filter((texte) => texte !== null)
    .join(" · ");
  // Aide, mention de verrou et refus, dans cet ordre, rattachés au champ.
  const decrit =
    [aide ? idAide : null, champ.mention ? idMention : null, refus ? idErreur : null]
      .filter((id) => id !== null)
      .join(" ") || undefined;
  const valeur = saisie ?? texteValeur(reglage.valeur);
  return (
    <li className="grid gap-2 px-3 py-2.5 sm:grid-cols-[minmax(0,1fr)_minmax(0,17rem)] sm:gap-4">
      <div className="grid content-start gap-0.5">
        <label htmlFor={identifiant} className="text-body-sm-strong text-ink">
          {champ.libelle}
        </label>
        {aide ? (
          <p id={idAide} className="text-caption text-mute">
            {aide}
          </p>
        ) : null}
        {champ.mention ? (
          <p id={idMention} className="text-caption text-ink">
            fixé par l'environnement (<code>CONSTAT_{reglage.nom}</code>)
          </p>
        ) : null}
      </div>
      {/* Colonne bornée (`minmax(0,1fr)`) : un libellé long ne doit pas élargir la liste. */}
      <div className="grid min-w-0 grid-cols-[minmax(0,1fr)] content-start gap-1">
        {champ.champ === "liste" ? (
          <Select
            // À choisir : la valeur vide montre le texte d'attente.
            value={valeur === "" && !champ.aChoisir ? JETON_AUTO : valeur}
            onValueChange={(v) => onSaisie(v === JETON_AUTO ? "" : v)}
            disabled={champ.verrouille}
          >
            <SelectTrigger
              id={identifiant}
              size="sm"
              className="w-full min-w-0 *:data-[slot=select-value]:block *:data-[slot=select-value]:min-w-0 *:data-[slot=select-value]:truncate"
              aria-invalid={refus !== undefined}
              aria-describedby={decrit}
            >
              <SelectValue placeholder="À choisir" />
            </SelectTrigger>
            <SelectContent>
              {champ.options.map((option) => (
                <SelectItem
                  key={option.valeur || JETON_AUTO}
                  value={option.valeur === "" ? JETON_AUTO : option.valeur}
                >
                  {option.libelle}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        ) : (
          <Input
            id={identifiant}
            type="text"
            inputMode={
              champ.champ === "texte" ? "text" : reglage.type === "entier" ? "numeric" : "decimal"
            }
            value={valeur}
            disabled={champ.verrouille}
            aria-invalid={refus !== undefined}
            aria-describedby={decrit}
            onChange={(event) => onSaisie(event.target.value)}
          />
        )}
        {refus ? (
          <p
            id={idErreur}
            role={serveur ? "alert" : undefined}
            className="text-caption text-error-deep"
          >
            {refus}
          </p>
        ) : null}
        {champ.retablir ? (
          <div>
            <Button
              type="button"
              variant="outline"
              size="sm"
              disabled={occupe}
              aria-label={`Rétablir le défaut : ${champ.libelle}`}
              onClick={onRetablir}
            >
              Rétablir le défaut
            </Button>
          </div>
        ) : null}
      </div>
    </li>
  );
}

/** Rubrique « Général » : les réglages du harnais, modifiables (spec 62). */
export function General() {
  const [charge, setCharge] = useState<Charge>({ statut: "chargement" });
  const [reglages, setReglages] = useState<Reglage[]>([]);
  const [ignores, setIgnores] = useState<ReglageIgnore[]>([]);
  const [noms, setNoms] = useState<NomsModeles>({});
  const [saisie, setSaisie] = useState<Saisie>({});
  const [refusServeur, setRefusServeur] = useState<Record<string, string>>({});
  const [erreur, setErreur] = useState<string | null>(null);
  const [statut, setStatut] = useState<string | null>(null);
  const [occupe, setOccupe] = useState(false);

  useEffect(() => {
    let actif = true;
    Promise.all([lireReglages(), listerModeles().catch(() => null)]).then(
      ([donnees, catalogue]) => {
        if (!actif) return;
        setReglages(sansValeurDeRepli(donnees.reglages));
        setIgnores(donnees.ignores ?? []);
        setNoms(Object.fromEntries((catalogue?.modeles ?? []).map((m) => [m.id, m.nom])));
        setCharge({ statut: "pret" });
      },
      (e: unknown) => {
        if (actif) setCharge({ statut: "erreur", message: messageErreur(e) });
      },
    );
    return () => {
      actif = false;
    };
  }, []);

  const erreursLocales = useMemo(() => erreursSaisie(reglages, saisie), [reglages, saisie]);
  const modifie = saisieModifiee(reglages, saisie);
  const enregistrable = peutEnregistrer(reglages, saisie) && !occupe;

  function appliquer(resultat: ResultatReglages) {
    setReglages(sansValeurDeRepli(resultat.reglages));
    setIgnores(resultat.ignores ?? []);
  }

  async function enregistrer(): Promise<boolean> {
    setOccupe(true);
    setStatut(null);
    setErreur(null);
    setRefusServeur({});
    try {
      let resultat: ResultatReglages | null = null;
      const bilan = await enregistrerReglages(reglages, saisie, async (valeurs) => {
        resultat = await definirReglages(valeurs);
        return resultat;
      });
      if (bilan.erreur) {
        const refus = refusParChamp(bilan.erreur, reglages);
        setRefusServeur(refus.parChamp);
        setErreur(refus.general);
        return false;
      }
      if (bilan.statut === null) return Object.keys(bilan.erreurs).length === 0;
      if (resultat) appliquer(resultat);
      setSaisie({});
      setStatut(bilan.statut);
      return true;
    } finally {
      setOccupe(false);
    }
  }

  async function retablir(nom: string) {
    setOccupe(true);
    setStatut(null);
    setErreur(null);
    setRefusServeur({});
    try {
      appliquer(await retablirReglage(nom));
      setSaisie((courante) => sans(courante, nom));
    } catch (e) {
      setErreur(messageErreur(e));
    } finally {
      setOccupe(false);
    }
  }

  function saisir(nom: string, brut: string) {
    setSaisie((courante) => ({ ...courante, [nom]: brut }));
    setStatut(null);
    setRefusServeur((courant) => sans(courant, nom));
  }

  useDeclarerBrouillon("general", {
    modifie,
    enregistrer,
    abandonner: () => {
      setSaisie({});
      setErreur(null);
      setRefusServeur({});
    },
  });

  if (charge.statut === "chargement") {
    return <Chargement />;
  }
  if (charge.statut === "erreur") {
    return (
      <p role="alert" className="text-body-sm text-error-deep">
        {charge.message}
      </p>
    );
  }
  // Le réglage des étapes est dans la rubrique Apparence (spec 48), pas ici.
  return (
    <div className="grid gap-3">
      <p className="text-body-sm text-mute">
        Les réglages sont gardés sur ce poste et valent dès le message suivant. Une variable
        d'environnement <code>CONSTAT_&lt;NOM&gt;</code> garde la main : le réglage est alors
        verrouillé.
      </p>
      {ignores.length > 0 ? (
        <section
          aria-labelledby="titre-ignores"
          className="grid gap-1 rounded-md border border-hairline bg-canvas-soft p-3"
        >
          <h3 id="titre-ignores" className="text-body-sm-strong text-ink">
            Ignoré au démarrage
          </h3>
          <ul className="grid gap-0.5 text-caption text-mute">
            {ignores.map((ignore) => (
              <li key={ignore.nom}>
                {/* Le refus d'une valeur nomme déjà son réglage : pas de nom en double. */}
                {ignore.raison.includes(`(${ignore.nom})`) ? (
                  ignore.raison
                ) : (
                  <>
                    <code>{ignore.nom}</code> : {ignore.raison}
                  </>
                )}
              </li>
            ))}
          </ul>
        </section>
      ) : null}
      {erreur ? (
        <p role="alert" className="text-body-sm text-error-deep">
          {erreur}
        </p>
      ) : null}
      <ul className="grid divide-y divide-hairline rounded-md border border-hairline">
        {reglages.map((r) => (
          <LigneReglage
            key={r.nom}
            reglage={r}
            noms={noms}
            saisie={saisie[r.nom]}
            refus={erreursLocales[r.nom] ?? refusServeur[r.nom]}
            serveur={erreursLocales[r.nom] === undefined}
            occupe={occupe}
            onSaisie={(brut) => saisir(r.nom, brut)}
            onRetablir={() => void retablir(r.nom)}
          />
        ))}
      </ul>
      <div className="flex items-center gap-2">
        <Button type="button" disabled={!enregistrable} onClick={() => void enregistrer()}>
          Enregistrer
        </Button>
        {statut ? (
          <span role="status" className="text-caption text-mute">
            {statut}
          </span>
        ) : null}
      </div>
    </div>
  );
}
