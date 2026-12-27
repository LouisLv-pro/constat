import { useEffect, useId, useState } from "react";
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
import { Input } from "@/components/ui/input";
import { enregistrerCle, retirerCle } from "@/lib/cles";
import {
  lireReglages,
  listerModeles,
  testerCle,
  type CleHarnais,
  type ReglagesHarnais,
  type StatutCleModele,
} from "@/lib/projets";
import { messageErreur } from "@/lib/ui";
import { Chargement } from "./Chargement";
import { RegionLangsmith, useLangsmith } from "./RegionLangsmith";
import {
  CLE_LANGSMITH,
  clesServices,
  enregistrerSaisie,
  estCleModele,
  ligneCle,
} from "./saisieCle";
import {
  annonceDuTest,
  formaterDateControle,
  LIBELLES_ETAT,
  statutDEchec,
  statutDuResultat,
  type StatutTest,
} from "./testCle";

const SANS_CLE: Record<string, string> = {
  modèle: "L'agent ne peut pas répondre avec ce fournisseur de modèle.",
  "décisions typées": "Les décisions typées (garde de périmètre, polarité) sont sautées.",
  traces: "Aucune trace n'est envoyée à LangSmith.",
};

const TROUSSEAU_INDISPONIBLE =
  "Trousseau du système indisponible sur ce poste : les clés de l'environnement servent.";

/**
 * Rubrique « Services » (specs 13, 33, 59 et 72 : TypeSafe et LangSmith seulement, les clés de
 * modèle vivent dans Fournisseurs) : ajouter, remplacer et retirer une clé. La
 * valeur saisie reste dans l'état local du champ : elle part à la route des clés (jamais par un
 * run), puis le champ est vidé. Elle n'entre ni dans l'état d'interface ni dans un brouillon.
 */
export function RubriqueCles() {
  const [reglages, setReglages] = useState<ReglagesHarnais | null>(null);
  const [statuts, setStatuts] = useState<Record<string, StatutTest>>({});
  const [enTest, setEnTest] = useState<Record<string, boolean>>({});
  const [erreur, setErreur] = useState<string | null>(null);
  const [annonce, setAnnonce] = useState("");
  const [ouverte, setOuverte] = useState<string | null>(null);
  const [valeur, setValeur] = useState("");
  const [enCours, setEnCours] = useState<string | null>(null);
  const [refus, setRefus] = useState<Record<string, string>>({});
  const [avis, setAvis] = useState<Record<string, string>>({});
  const [aRetirer, setARetirer] = useState<CleHarnais | null>(null);
  const idChamp = useId();
  const langsmith = useLangsmith(
    reglages?.langsmith,
    reglages?.cles.some((c) => c.nom === CLE_LANGSMITH && c.presente) ?? false,
  );

  useEffect(() => {
    let actif = true;
    Promise.all([lireReglages(), listerModeles().catch(() => null)]).then(
      ([donnees, catalogue]) => {
        if (!actif) return;
        setReglages(donnees);
        if (catalogue?.cles) {
          setStatuts(catalogue.cles as Record<string, StatutCleModele>);
        }
      },
      (e: unknown) => {
        if (!actif) return;
        setErreur(messageErreur(e));
      },
    );
    return () => {
      actif = false;
    };
  }, []);

  if (erreur) {
    return (
      <p role="alert" className="text-body-sm text-error-deep">
        {erreur}
      </p>
    );
  }

  if (!reglages) {
    return <Chargement />;
  }

  async function relire() {
    try {
      setReglages(await lireReglages());
    } catch {
      // La ligne garde son dernier état connu ; le prochain affichage de la rubrique relit.
    }
  }

  function fermer() {
    setOuverte(null);
    setValeur("");
  }

  function ouvrir(nom: string) {
    setValeur("");
    setRefus((p) => ({ ...p, [nom]: "" }));
    setOuverte(nom);
  }

  async function lancerTest(nom: string) {
    setEnTest((p) => ({ ...p, [nom]: true }));
    setAnnonce(`Test de ${nom} en cours…`);
    let suivant: StatutTest;
    try {
      suivant = statutDuResultat(await testerCle(nom));
    } catch (e) {
      suivant = statutDEchec(e);
    }
    setStatuts((p) => ({ ...p, [nom]: suivant }));
    setAnnonce(annonceDuTest(nom, suivant));
    setEnTest((p) => ({ ...p, [nom]: false }));
  }

  async function enregistrer(cle: CleHarnais) {
    const nom = cle.nom;
    const saisie = valeur;
    setEnCours(nom);
    setRefus((p) => ({ ...p, [nom]: "" }));
    setAvis((p) => ({ ...p, [nom]: "" }));
    setValeur("");
    if (estCleModele(nom)) {
      // Le test part juste après l'écriture : la ligne dit « Test en cours… » dès l'envoi.
      setEnTest((p) => ({ ...p, [nom]: true }));
      setAnnonce(`Test de ${nom} en cours…`);
    }
    const resultat = await enregistrerSaisie(cle, saisie, {
      enregistrer: enregistrerCle,
      tester: testerCle,
    });
    setEnTest((p) => ({ ...p, [nom]: false }));
    setEnCours(null);
    if (resultat.erreur) {
      setRefus((p) => ({ ...p, [nom]: resultat.erreur ?? "" }));
      setAnnonce("");
      return;
    }
    fermer();
    if (resultat.test) {
      const test = resultat.test;
      setStatuts((p) => ({ ...p, [nom]: test }));
      setAnnonce(annonceDuTest(nom, test));
    } else {
      setAnnonce(`${nom} : enregistrée.`);
    }
    // Spec 108 : la clé LangSmith sert tout de suite, et LangSmith dit s'il l'accepte.
    if (nom === CLE_LANGSMITH && reglages?.langsmith) void langsmith.verifier();
    else if (resultat.avis) setAvis((p) => ({ ...p, [nom]: resultat.avis ?? "" }));
    await relire();
  }

  async function retirer(cle: CleHarnais) {
    const nom = cle.nom;
    setARetirer(null);
    setEnCours(nom);
    try {
      await retirerCle(nom);
      setStatuts((p) => {
        const reste = { ...p };
        delete reste[nom];
        return reste;
      });
      setAvis((p) => ({ ...p, [nom]: "" }));
      setRefus((p) => ({ ...p, [nom]: "" }));
      setAnnonce(`${nom} : retirée du trousseau.`);
      await relire();
      if (nom === CLE_LANGSMITH) langsmith.oublier();
    } catch (e) {
      setRefus((p) => ({ ...p, [nom]: messageErreur(e) }));
    } finally {
      setEnCours(null);
    }
  }

  return (
    <div className="grid gap-3">
      <p className="text-body-sm text-mute">
        Les clés des services (décisions typées, traces) sont rangées dans le trousseau du système :
        la clé ne quitte pas ce poste, et l'interface n'en montre que les quatre derniers
        caractères. Une clé du trousseau l'emporte sur celle de l'environnement. Les clés de modèle
        se règlent dans Fournisseurs.
      </p>
      {reglages.trousseau_disponible === false ? (
        <p role="status" className="text-body-sm text-ink">
          {TROUSSEAU_INDISPONIBLE}
        </p>
      ) : null}
      <div role="status" aria-live="polite" className="sr-only">
        {annonce}
      </div>
      <ul className="grid divide-y divide-hairline rounded-md border border-hairline">
        {clesServices(reglages.cles).map((c) => {
          const ligne = ligneCle(c);
          const modele = estCleModele(c.nom);
          const statut = statuts[c.nom];
          const testEnCours = Boolean(enTest[c.nom]);
          const occupee = enCours === c.nom;
          const dateFormatee = formaterDateControle(statut?.teste_le ?? null);
          const message = refus[c.nom];
          return (
            <li key={c.nom} className="grid gap-1.5 px-3 py-2.5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-baseline gap-2">
                  <span className="text-body-sm-strong text-ink">{ligne.fournisseur}</span>
                  <code className="text-caption text-mute">{c.nom}</code>
                  <span className="text-body-sm text-ink">{ligne.etat}</span>
                  {ligne.source ? (
                    <span className="text-caption text-mute">source : {ligne.source}</span>
                  ) : null}
                  {ligne.fin ? <code className="text-caption text-mute">{ligne.fin}</code> : null}
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  {ligne.actions.map((action) => {
                    if (action === "Tester") {
                      return (
                        <Button
                          key={action}
                          type="button"
                          variant="outline"
                          size="sm"
                          disabled={testEnCours || occupee}
                          aria-label={`Tester ${c.nom}`}
                          onClick={() => void lancerTest(c.nom)}
                        >
                          {testEnCours ? "Test en cours…" : "Tester"}
                        </Button>
                      );
                    }
                    if (action === "Retirer") {
                      return (
                        <Button
                          key={action}
                          type="button"
                          variant="outline"
                          size="sm"
                          disabled={occupee}
                          aria-label={`Retirer ${c.nom}`}
                          onClick={() => setARetirer(c)}
                        >
                          Retirer
                        </Button>
                      );
                    }
                    return (
                      <Button
                        key={action}
                        type="button"
                        variant="outline"
                        size="sm"
                        disabled={occupee}
                        aria-label={`${action} ${c.nom}`}
                        onClick={() => ouvrir(c.nom)}
                      >
                        {action}
                      </Button>
                    );
                  })}
                </div>
              </div>
              <p className="text-caption text-mute">
                Rôle : {ligne.role}
                {c.presente ? "" : `. ${SANS_CLE[c.role] ?? ""}`}
              </p>
              {ouverte === c.nom ? (
                <form
                  className="flex flex-wrap items-center gap-2"
                  onSubmit={(event) => {
                    event.preventDefault();
                    void enregistrer(c);
                  }}
                >
                  <label htmlFor={`${idChamp}-${c.nom}`} className="sr-only">
                    Valeur de {c.nom}
                  </label>
                  <Input
                    id={`${idChamp}-${c.nom}`}
                    type="password"
                    autoComplete="new-password"
                    spellCheck={false}
                    autoFocus
                    value={valeur}
                    onChange={(event) => setValeur(event.target.value)}
                    placeholder="Colle la clé ici"
                    className="max-w-md flex-1"
                  />
                  <Button type="submit" size="sm" disabled={occupee || valeur === ""}>
                    Enregistrer
                  </Button>
                  <Button type="button" variant="outline" size="sm" onClick={fermer}>
                    Annuler
                  </Button>
                </form>
              ) : null}
              {message ? (
                <p role="alert" className="text-caption text-error-deep">
                  {message}
                </p>
              ) : null}
              {avis[c.nom] ? <p className="text-caption text-body">{avis[c.nom]}</p> : null}
              {c.nom === CLE_LANGSMITH ? (
                <RegionLangsmith langsmith={langsmith} clePresente={c.presente} />
              ) : null}
              {modele && statut && !testEnCours ? (
                <p className="text-caption text-body">
                  État du contrôle :{" "}
                  <span className="text-body-sm-strong text-ink">{LIBELLES_ETAT[statut.etat]}</span>
                  {dateFormatee ? ` (le ${dateFormatee})` : ""}
                  {statut.message ? ` : ${statut.message}` : ""}
                </p>
              ) : null}
            </li>
          );
        })}
      </ul>
      <AlertDialog open={aRetirer !== null} onOpenChange={(o) => !o && setARetirer(null)}>
        <AlertDialogContent size="sm">
          <AlertDialogHeader>
            <AlertDialogTitle>Retirer {aRetirer?.nom} ?</AlertDialogTitle>
            <AlertDialogDescription>
              La clé est retirée du trousseau du système. Si une clé de même nom existe dans
              l'environnement du serveur, elle redevient la clé en usage.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Annuler</AlertDialogCancel>
            <AlertDialogAction
              variant="destructive"
              onClick={() => aRetirer && void retirer(aRetirer)}
            >
              Retirer
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
}
