import { useEffect, useId, useRef, useState } from "react";
import { ChevronRight, Plus } from "lucide-react";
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
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import { Input } from "@/components/ui/input";
import { enregistrerCle, retirerCle } from "@/lib/cles";
import { essayerFournisseur } from "@/lib/fournisseurs";
import {
  catalogueFournisseur,
  listerFournisseurs,
  listerModeles,
  modifierAdresse,
  retirerFournisseur,
  testerCle,
  type CatalogueFournisseur,
  type CarteFournisseur,
  type ListeFournisseurs,
  type ListeModeles,
  type TestFournisseur,
} from "@/lib/projets";
import { messageErreur } from "@/lib/ui";
import { AjoutFournisseur } from "./AjoutFournisseur";
import { useDeclarerBrouillon } from "./ContexteBrouillons";
import {
  BOUTON_AJOUT,
  carteAffichee,
  essayerAdresse,
  estRetirable,
  rangerCartes,
  rubriqueFournisseurs,
  texteModelesActifs,
  type Pastille,
  type ResultatAjout,
} from "./fournisseurs";
import { Chargement } from "./Chargement";
import { PastilleFournisseur } from "./PastilleFournisseur";
import { formaterDateControle } from "./testCle";
import { ModelesDuFournisseur } from "./VoletsCatalogue";

const PHRASE =
  "Branche un fournisseur pour parler à ses modèles. Les clés restent dans le trousseau du système et ne quittent pas ce poste.";

const CLASSES_ETAT: Record<Pastille, string> = {
  success: "text-ink",
  error: "text-error-deep",
  warning: "text-warning-deep",
  mute: "text-mute",
};

interface CarteProps {
  carte: CarteFournisseur;
  ouverte: boolean;
  /** Section à montrer à l'ouverture (après un ajout : « Modèles »). */
  section: "modeles" | "connexion" | null;
  /**
   * Erreur venue d'ailleurs, montrée dans Connexion : clé refusée à l'ajout, adresse refusée quand
   * la garde des brouillons l'enregistre.
   */
  erreurAjout: string | null;
  /** Adresse affichée, enregistrée ou non : un brouillon que la rubrique garde. */
  adresse: string;
  defaut: string;
  permisFixes: boolean;
  onBasculer: (ouverte: boolean) => void;
  onAdresse: (adresse: string) => void;
  onEnregistrerAdresse: () => Promise<void>;
  onListe: (liste: ListeFournisseurs) => void;
  onRelire: () => Promise<void>;
  onModeles: (liste: ListeModeles) => void;
  onAnnonce: (texte: string) => void;
}

/**
 * Une carte (spec 72) : ligne repliée (état, fin et source de la clé, modèles actifs), puis
 * Connexion, Modèles et, pour un personnalisé ou un préréglage local, le retrait. La valeur d'une
 * clé ne vit que dans le champ, le temps de l'envoyer à la route des clés.
 */
function CarteFournisseurUI({
  carte,
  ouverte,
  section,
  erreurAjout,
  adresse,
  defaut,
  permisFixes,
  onBasculer,
  onAdresse,
  onEnregistrerAdresse,
  onListe,
  onRelire,
  onModeles,
  onAnnonce,
}: CarteProps) {
  const [catalogue, setCatalogue] = useState<CatalogueFournisseur | null>(null);
  const [chargement, setChargement] = useState(false);
  const [erreurCatalogue, setErreurCatalogue] = useState<string | null>(null);
  const [enTest, setEnTest] = useState(false);
  const [champOuvert, setChampOuvert] = useState(false);
  const [valeur, setValeur] = useState("");
  const [occupee, setOccupee] = useState(false);
  const [refus, setRefus] = useState<string | null>(null);
  const [essai, setEssai] = useState<{ adresse: string; test: TestFournisseur } | null>(null);
  const [aRetirerCle, setARetirerCle] = useState(false);
  const [aRetirer, setARetirer] = useState(false);
  const idChamp = useId();
  const idAdresse = useId();
  const refModeles = useRef<HTMLDivElement>(null);

  const saisie = adresse.trim();
  const adresseModifiee = carte.sorte === "personnalise" && saisie !== carte.adresse;
  // Un essai ne vaut que pour l'adresse essayée : il part dès qu'elle change.
  const essaiAffiche = adresseModifiee && essai?.adresse === saisie ? essai.test : null;
  const test = essaiAffiche ?? carte.test;
  const affichee = carteAffichee({ ...carte, test }, enTest);
  const variable = carte.variable_cle ?? null;
  // Une connexion de `connexions.json` se règle dans le fichier : ni clé ni retrait ici.
  const cleModifiable = carte.sorte !== "fichier" && variable !== null;
  const retirable = estRetirable(carte);
  const erreurConnexion = refus ?? erreurAjout;

  // Le dernier catalogue gardé, lu sans réseau à l'ouverture de la carte.
  useEffect(() => {
    if (!ouverte) return;
    let courant = true;
    catalogueFournisseur(carte.id, false).then(
      (resultat) => {
        if (courant) setCatalogue(resultat);
      },
      (e: unknown) => {
        if (courant) setErreurCatalogue(messageErreur(e));
      },
    );
    return () => {
      courant = false;
    };
  }, [ouverte, carte.id]);

  useEffect(() => {
    if (ouverte && section === "modeles") {
      refModeles.current?.scrollIntoView({ block: "nearest" });
    }
  }, [ouverte, section]);

  async function actualiser() {
    setChargement(true);
    setErreurCatalogue(null);
    try {
      setCatalogue(await catalogueFournisseur(carte.id, true));
    } catch (e) {
      setErreurCatalogue(messageErreur(e));
    } finally {
      setChargement(false);
    }
    // Pour un compatible, la liste des modèles est aussi son test : l'état de la carte change.
    await onRelire();
  }

  /**
   * Natif : un appel d'un token (`tester_cle`) ; compatible : la liste de ses modèles. Une adresse
   * modifiée s'essaie telle qu'affichée, sans l'enregistrer.
   */
  async function tester() {
    setEnTest(true);
    setRefus(null);
    onAnnonce(`Test de ${carte.nom} en cours…`);
    try {
      if (adresseModifiee) {
        setEssai({ adresse: saisie, test: await essayerAdresse(saisie, essayerFournisseur) });
      } else if (carte.sorte === "natif" && variable) {
        await testerCle(variable);
      } else {
        setCatalogue(await catalogueFournisseur(carte.id, true));
      }
    } catch (e) {
      setRefus(messageErreur(e));
    }
    await onRelire();
    setEnTest(false);
    onAnnonce(`Test de ${carte.nom} terminé.`);
  }

  function fermerChamp() {
    setChampOuvert(false);
    setValeur("");
  }

  async function enregistrer() {
    if (!variable) return;
    const saisie = valeur;
    setValeur("");
    setOccupee(true);
    setRefus(null);
    try {
      await enregistrerCle(variable, saisie);
    } catch (e) {
      setRefus(messageErreur(e));
      setOccupee(false);
      return;
    }
    setOccupee(false);
    fermerChamp();
    onAnnonce(`${carte.nom} : clé enregistrée.`);
    // Comme à la spec 59 : la clé enregistrée est testée aussitôt.
    await tester();
  }

  async function retirerLaCle() {
    if (!variable) return;
    setARetirerCle(false);
    setOccupee(true);
    try {
      await retirerCle(variable);
      onAnnonce(`${carte.nom} : clé retirée du trousseau.`);
      await onRelire();
    } catch (e) {
      setRefus(messageErreur(e));
    } finally {
      setOccupee(false);
    }
  }

  async function enregistrerAdresse() {
    setOccupee(true);
    setRefus(null);
    try {
      await onEnregistrerAdresse();
      setCatalogue(null);
      onAnnonce(`${carte.nom} : adresse enregistrée.`);
    } catch (e) {
      setRefus(messageErreur(e));
    } finally {
      setOccupee(false);
    }
  }

  async function retirer() {
    setARetirer(false);
    setOccupee(true);
    setRefus(null);
    try {
      // La clé d'abord, par la route : le graphe ne voit jamais de clé.
      if (variable && carte.cle.source === "trousseau") await retirerCle(variable);
      onListe(await retirerFournisseur(carte.id));
      onAnnonce(`${carte.nom} retiré.`);
    } catch (e) {
      setRefus(messageErreur(e));
      setOccupee(false);
    }
  }

  const dateTest = formaterDateControle(test?.teste_le ?? null);

  return (
    <Collapsible
      open={ouverte}
      onOpenChange={onBasculer}
      className={`rounded-md bg-canvas ${ouverte ? "shadow-level-2" : "shadow-level-1"}`}
    >
      <CollapsibleTrigger asChild>
        <button
          type="button"
          className="group flex w-full items-center gap-3 rounded-md px-4 py-3 text-left outline-none focus-visible:ring-3 focus-visible:ring-ring/50"
        >
          <span className="flex min-w-0 flex-1 flex-wrap items-center gap-x-3 gap-y-1">
            <span className="flex min-w-0 flex-wrap items-center gap-x-3 gap-y-1">
              <PastilleFournisseur pastille={affichee.etat.pastille} enCours={enTest} />
              <span className="text-body-sm-strong text-ink">{affichee.nom}</span>
              {affichee.mention ? (
                <span className="rounded-full bg-canvas-soft px-2 text-caption text-body">
                  {affichee.mention}
                </span>
              ) : null}
              <span className={`text-body-sm ${CLASSES_ETAT[affichee.etat.pastille]}`}>
                {affichee.etat.texte}
              </span>
            </span>
            {/* Sans `min-w-0` ni base nulle : trop long, ce groupe passe à la ligne sans déborder. */}
            <span className="flex w-full items-center gap-3 sm:w-auto sm:flex-1 sm:basis-auto">
              {affichee.fin ? (
                <span className="font-mono text-code whitespace-nowrap text-mute">
                  {affichee.fin} · {affichee.source}
                </span>
              ) : null}
              <span className="ml-auto text-caption whitespace-nowrap text-body">
                {carte.sorte === "fichier" && carte.modeles_actifs === 0
                  ? "déclaré dans connexions.json"
                  : affichee.modelesActifs}
              </span>
            </span>
          </span>
          <ChevronRight
            aria-hidden="true"
            className="size-4 shrink-0 text-mute transition-transform duration-200 ease-out group-data-[state=open]:rotate-90 motion-reduce:transition-none"
          />
        </button>
      </CollapsibleTrigger>
      <CollapsibleContent anime>
        <section
          aria-label={`Connexion de ${carte.nom}`}
          className="grid gap-2.5 border-t border-hairline px-4 py-3.5"
        >
          <h4 className="font-mono text-caption-mono text-mute uppercase">Connexion</h4>
          <dl className="grid gap-x-4 gap-y-1.5 text-body-sm sm:grid-cols-4">
            {carte.sorte === "personnalise" ? null : carte.adresse ? (
              <>
                <dt className="text-mute">Adresse</dt>
                <dd className="font-mono text-code break-all text-body sm:col-span-3">
                  {carte.adresse}
                </dd>
              </>
            ) : null}
            {variable ? (
              <>
                <dt className="text-mute">Clé</dt>
                <dd className="sm:col-span-3">
                  <span className="font-mono text-code text-ink">{variable}</span>
                  <span className="text-mute">
                    {carte.cle.presente
                      ? ` · …${carte.cle.fin ?? ""} · ${carte.cle.source ?? ""}`
                      : " · absente"}
                  </span>
                </dd>
              </>
            ) : null}
            <dt className="text-mute">Dernier test</dt>
            <dd className="sm:col-span-3">
              <span className={CLASSES_ETAT[affichee.etat.pastille]}>{affichee.etat.texte}</span>
              {dateTest ? <span className="text-mute"> (le {dateTest})</span> : null}
            </dd>
            {carte.sorte === "fichier" ? (
              <>
                <dt className="text-mute">Origine</dt>
                <dd className="text-mute sm:col-span-3">déclaré dans connexions.json</dd>
              </>
            ) : null}
          </dl>

          {carte.sorte === "personnalise" ? (
            <form
              className="flex flex-wrap items-end gap-2"
              onSubmit={(event) => {
                event.preventDefault();
                void enregistrerAdresse();
              }}
            >
              <div className="grid min-w-0 flex-1 gap-1.5">
                <label htmlFor={idAdresse} className="text-body-sm text-mute">
                  Adresse
                </label>
                <Input
                  id={idAdresse}
                  value={adresse}
                  spellCheck={false}
                  onChange={(e) => {
                    setRefus(null);
                    onAdresse(e.target.value);
                  }}
                  className="font-mono"
                />
              </div>
              <Button
                type="submit"
                variant="outline"
                size="sm"
                disabled={occupee || saisie === "" || !adresseModifiee}
              >
                Enregistrer l'adresse
              </Button>
            </form>
          ) : null}

          {champOuvert && variable ? (
            <form
              className="flex flex-wrap items-center gap-2"
              onSubmit={(event) => {
                event.preventDefault();
                void enregistrer();
              }}
            >
              <label htmlFor={idChamp} className="sr-only">
                Valeur de {variable}
              </label>
              <Input
                id={idChamp}
                type="password"
                autoComplete="new-password"
                spellCheck={false}
                autoFocus
                value={valeur}
                onChange={(event) => setValeur(event.target.value)}
                placeholder="Colle la clé ici"
                className="max-w-md min-w-0 flex-1"
              />
              <Button type="submit" size="sm" disabled={occupee || valeur === ""}>
                Enregistrer
              </Button>
              <Button type="button" variant="outline" size="sm" onClick={fermerChamp}>
                Annuler
              </Button>
            </form>
          ) : null}

          <div className="flex flex-wrap gap-2">
            {cleModifiable && !champOuvert ? (
              <Button
                type="button"
                variant="outline"
                size="sm"
                disabled={occupee}
                onClick={() => {
                  setValeur("");
                  setRefus(null);
                  setChampOuvert(true);
                }}
              >
                {carte.cle.presente ? "Remplacer la clé" : "Ajouter une clé"}
              </Button>
            ) : null}
            <Button
              type="button"
              variant="outline"
              size="sm"
              disabled={enTest || occupee || (adresseModifiee && saisie === "")}
              onClick={() => void tester()}
            >
              {enTest ? "Test en cours…" : "Tester"}
            </Button>
            {cleModifiable && carte.cle.source === "trousseau" ? (
              <Button
                type="button"
                variant="outline"
                size="sm"
                disabled={occupee}
                onClick={() => setARetirerCle(true)}
              >
                Retirer la clé
              </Button>
            ) : null}
          </div>
          {test?.message &&
          !enTest &&
          test.etat !== "prete" &&
          test.message !== affichee.etat.texte ? (
            <p className="text-caption text-body">{test.message}</p>
          ) : null}
          {essaiAffiche?.etat === "prete" ? (
            <p role="status" className="text-caption text-body">
              Cette adresse répond : enregistre-la pour t'en servir.
            </p>
          ) : null}
          {erreurConnexion ? (
            <p role="alert" className="text-caption text-error-deep">
              {erreurConnexion}
            </p>
          ) : null}
        </section>

        <div ref={refModeles} className="border-t border-hairline px-4 py-3.5">
          <ModelesDuFournisseur
            fournisseur={carte.id}
            nom={carte.nom}
            catalogue={catalogue}
            chargement={chargement}
            erreurTransport={erreurCatalogue}
            defaut={defaut}
            permisFixes={permisFixes}
            onActualiser={() => void actualiser()}
            onListe={(liste) => {
              onModeles(liste);
              void onRelire();
            }}
          />
        </div>

        {retirable ? (
          <div className="border-t border-hairline px-4 py-3">
            <button
              type="button"
              disabled={occupee}
              onClick={() => setARetirer(true)}
              className="rounded-sm text-body-sm text-error-deep underline-offset-2 outline-none hover:underline focus-visible:ring-3 focus-visible:ring-ring/50"
            >
              Retirer le fournisseur
            </button>
          </div>
        ) : null}
      </CollapsibleContent>

      <AlertDialog open={aRetirerCle} onOpenChange={setARetirerCle}>
        <AlertDialogContent size="sm">
          <AlertDialogHeader>
            <AlertDialogTitle>Retirer {variable} ?</AlertDialogTitle>
            <AlertDialogDescription>
              La clé est retirée du trousseau du système. Si une clé de même nom existe dans
              l'environnement du serveur, elle redevient la clé en usage.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Annuler</AlertDialogCancel>
            <AlertDialogAction variant="destructive" onClick={() => void retirerLaCle()}>
              Retirer
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>

      <AlertDialog open={aRetirer} onOpenChange={setARetirer}>
        <AlertDialogContent size="sm">
          <AlertDialogHeader>
            <AlertDialogTitle>Retirer {carte.nom} ?</AlertDialogTitle>
            <AlertDialogDescription>
              {carte.modeles_actifs > 0
                ? `Ses modèles actifs (${texteModelesActifs(carte.modeles_actifs)}) seront désactivés`
                : "Ses modèles seront désactivés"}
              {carte.cle.source === "trousseau" ? " et sa clé retirée du trousseau." : "."} Un fil
              qui l'employait devra changer de modèle.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Annuler</AlertDialogCancel>
            <AlertDialogAction variant="destructive" onClick={() => void retirer()}>
              Retirer
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </Collapsible>
  );
}

interface Props {
  /** Carte à ouvrir dépliée (lien d'ailleurs : sélecteur, erreur de clé). */
  carte?: string | null;
  /** Spec 73 : ouvrir la boîte d'ajout (« Ajouter un fournisseur » du sélecteur). */
  ajout?: boolean;
}

/**
 * Rubrique « Fournisseurs » (spec 72) : une carte par fournisseur configuré, une seule dépliée à
 * la fois, et la boîte d'ajout.
 */
export function RubriqueFournisseurs({
  carte: carteDemandee = null,
  ajout: ajoutDemande = false,
}: Props) {
  const [liste, setListe] = useState<ListeFournisseurs | null>(null);
  const [modeles, setModeles] = useState<ListeModeles | null>(null);
  const [erreur, setErreur] = useState<string | null>(null);
  const [ouverte, setOuverte] = useState<string | null>(carteDemandee);
  const [section, setSection] = useState<"modeles" | "connexion" | null>(null);
  const [erreurAjout, setErreurAjout] = useState<{ carte: string; texte: string } | null>(null);
  const [ajout, setAjout] = useState(ajoutDemande);
  const [annonce, setAnnonce] = useState("");
  // Adresses saisies par carte : elles tiennent quand la carte se replie, et la garde les défend.
  const [adresses, setAdresses] = useState<Partial<Record<string, string>>>({});
  const boutonAjout = useRef<HTMLButtonElement>(null);

  const modifiees = (liste?.fournisseurs ?? []).filter((c) => {
    const saisie = adresses[c.id];
    return c.sorte === "personnalise" && saisie !== undefined && saisie.trim() !== c.adresse;
  });

  async function enregistrerAdresse(id: string) {
    setListe(await modifierAdresse(id, adresses[id]?.trim() ?? ""));
  }

  useDeclarerBrouillon("fournisseurs", {
    modifie: modifiees.length > 0,
    enregistrer: async () => {
      for (const { id } of modifiees) {
        try {
          await enregistrerAdresse(id);
        } catch (e) {
          setOuverte(id);
          setErreurAjout({ carte: id, texte: messageErreur(e) });
          return false;
        }
      }
      return true;
    },
    abandonner: () => setAdresses({}),
  });

  useEffect(() => {
    let actif = true;
    Promise.all([listerFournisseurs(), listerModeles().catch(() => null)]).then(
      ([lue, manifeste]) => {
        if (!actif) return;
        setListe(lue);
        setModeles(manifeste);
      },
      (e: unknown) => {
        if (actif) setErreur(messageErreur(e));
      },
    );
    return () => {
      actif = false;
    };
  }, []);

  async function relire() {
    try {
      setListe(await listerFournisseurs());
    } catch {
      // Les cartes gardent leur dernier état connu ; la prochaine ouverture relit.
    }
  }

  async function apresAjout(resultat: ResultatAjout) {
    await relire();
    if (resultat.carte) {
      setOuverte(resultat.carte);
      setSection(resultat.section);
      setErreurAjout(resultat.erreur ? { carte: resultat.carte, texte: resultat.erreur } : null);
    }
    setAnnonce("Fournisseur enregistré.");
  }

  if (erreur) {
    return (
      <p role="alert" className="text-body-sm text-error-deep">
        {erreur}
      </p>
    );
  }
  if (!liste) {
    return <Chargement />;
  }

  const cartes = rangerCartes(liste.fournisseurs);
  const vue = rubriqueFournisseurs(cartes);
  const configures = cartes.map((c) => c.id);
  const dejaBranches = cartes
    .filter((c) => c.sorte === "natif" || c.sorte === "prereglage")
    .map((c) => c.nom);

  return (
    <div className="grid gap-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <p className="max-w-xl text-body-sm text-body">{PHRASE}</p>
        <Button ref={boutonAjout} type="button" size="sm" onClick={() => setAjout(true)}>
          <Plus aria-hidden="true" />
          {BOUTON_AJOUT}
        </Button>
      </div>
      <div role="status" aria-live="polite" className="sr-only">
        {annonce}
      </div>
      {liste.fichier === "illisible" ? (
        <p
          role="alert"
          className="rounded-sm border border-warning bg-warning-soft px-3 py-2 text-body-sm text-warning-deep"
        >
          Le fichier <code>fournisseurs.json</code> est illisible : corrige-le ou retire-le.
        </p>
      ) : null}
      {liste.ignores.map((i) => (
        <p key={i.id} role="status" className="text-caption text-warning-deep">
          {i.id} : {i.raison}
        </p>
      ))}
      {vue.encadre ? (
        <p className="rounded-md border border-hairline bg-canvas-soft p-4 text-body-sm text-body">
          {vue.encadre}
        </p>
      ) : (
        <div className="grid gap-2">
          {cartes.map((c) => (
            <CarteFournisseurUI
              key={c.id}
              carte={c}
              ouverte={ouverte === c.id}
              section={ouverte === c.id ? section : null}
              erreurAjout={erreurAjout?.carte === c.id ? erreurAjout.texte : null}
              adresse={adresses[c.id] ?? c.adresse ?? ""}
              defaut={modeles?.defaut ?? ""}
              permisFixes={modeles?.permis_fixes === true}
              onBasculer={(o) => {
                setOuverte(o ? c.id : null);
                setSection(null);
                setErreurAjout(null);
              }}
              onAdresse={(adresse) => {
                setErreurAjout(null);
                setAdresses((a) => ({ ...a, [c.id]: adresse }));
              }}
              onEnregistrerAdresse={() => enregistrerAdresse(c.id)}
              onListe={(suivante) => {
                // Retiré : ajouté de nouveau sous ce nom, il ne reprend pas l'ancienne saisie.
                setAdresses((a) => ({ ...a, [c.id]: undefined }));
                setListe(suivante);
              }}
              onRelire={relire}
              onModeles={setModeles}
              onAnnonce={setAnnonce}
            />
          ))}
        </div>
      )}
      <AjoutFournisseur
        open={ajout}
        onOpenChange={setAjout}
        tuiles={liste.tuiles}
        configures={configures}
        dejaBranches={dejaBranches}
        onEnregistre={(resultat) => void apresAjout(resultat)}
        retourFocus={boutonAjout}
      />
    </div>
  );
}
