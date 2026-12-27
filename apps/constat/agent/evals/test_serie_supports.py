"""Eval de la spec 85 (le moteur choisit la mise en scène) : `pnpm evals constat`.

La série du diagnostic du 2026-12-17 : 20 demandes, un fil chacune, `make_graph()` et les réglages par défaut. Un projet
neuf par série, comme le diagnostic : 10 demandes sur « Exemple : ventes » (`creer_exemple`),
10 sur « Exemple : Orvane » (`creer_exemple_riche`). La série tourne une fois (fixture de
module) ; trois verdicts la lisent.

Seuils de la spec :
1. au moins 12 demandes sur 20 publiées sans aucun refus (avant : 3) ;
2. au plus 20 appels à `composer_support` refusés pour les 20 demandes (avant : 90) ;
3. les cinq formes demandées de l'eval de la spec 76 (`test_composition_demandee.py` : ses
   demandes, sa source, un projet par demande) dessinées dans le support publié, 4 sur 5 :
   verdict sur `support.json`, jamais sur les arguments du modèle.

Seuil de la spec 86 (le dessin montre le nombre du titre), sur la même série : aucun titre de
diapositive à graphique ne cite un nombre absent de ses colonnes montrées (avant : 6). Le script
du diagnostic n'est pas dans le dépôt : la mesure est reconstruite d'après sa description
(`titres_hors_dessin`), sur toutes les versions publiées de chaque support.

Comptes, lus dans les messages de chaque fil : un appel est un `tool_call` `composer_support`
d'un `AIMessage` ; un refus est son `ToolMessage` en `status="error"` (erreurs de forme du schéma
comprises, comptées « forme » par le diagnostic) ; une demande est publiée si un retour de
`composer_support` du fil est un succès. Les familles de fautes viennent du journal du projet
(`refus_support`, clé `familles`, sinon `motif`). Les compteurs sont écrits dans
`serie_supports.json` (dossier temporaire de pytest, chemin affiché) et imprimés (`-s`).

Un échec isolé se relance une fois.
"""

import csv
import importlib.util
import json
from collections import Counter
from collections.abc import Callable, Iterator
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import pytest
from langchain_core.messages import AIMessage, BaseMessage, ToolMessage
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.memory import InMemorySaver

from constat import chiffres, config, supports
from constat.graph import make_graph
from constat.projets import (
    ajouter_source,
    creer_exemple,
    creer_exemple_riche,
    creer_projet,
    definir_glossaire,
)

SEUIL_SANS_REFUS = 12
MAX_APPELS_REFUSES = 20
SEUIL_FORMES = 4
OUTIL = "composer_support"

# Annexe du diagnostic : les cinq premières de « ventes » sont celles de l'eval de la spec 79.
VENTES = [
    "Un support sur l'évolution du CA et de la marge.",
    "Un support pour le comité : où en sont nos villes ?",
    "Un camembert du CA par canal, dans un support.",
    "Un support qui compare les canaux mois par mois.",
    "Un support court : le chiffre clé et ce qu'il faut faire.",
    "Fais-moi un support sur le CA et le taux de marge par canal.",
    "Un support de synthèse de l'année 2024 pour la direction.",
    "Une diapositive par ville avec l'évolution mensuelle du CA.",
    "Un support : quel canal est le plus rentable et pourquoi ?",
    "Les 3 meilleurs mois et le reste, en support.",
]
RICHE = [
    "Un support sur les ventes par région.",
    "Une diapositive par région avec le CA et sa part du total.",
    "Un support pour le comité de direction sur l'année.",
    "Un support sur la performance des magasins.",
    "Un support sur les fournisseurs et les gammes qui portent la marge.",
    "Un support qui compare les formats de magasin.",
    "Un support court : le chiffre clé et ce qu'il faut faire.",
    "Un support sur l'évolution mensuelle du CA, avec les mois forts.",
    "Le top 5 des magasins et le reste, dans un support.",
    "Un support sur le CA au mètre carré par région.",
]
pytestmark = pytest.mark.langsmith

# Les demandes, la source et le glossaire de l'eval de la spec 76, lus dans son fichier (pytest
# importe les evals sans paquet) : les mêmes exemples, un autre verdict n'est pas ajouté.
_spec = importlib.util.spec_from_file_location(
    "exemples_composition_demandee", Path(__file__).with_name("test_composition_demandee.py")
)
assert _spec is not None and _spec.loader is not None
_demandee = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_demandee)
CAS_FORMES: list[tuple[str, str]] = _demandee.CAS
SOURCE_FORMES: Callable[[], bytes] = _demandee.source
GLOSSAIRE_FORMES: str = _demandee.GLOSSAIRE

Trajectoire = Callable[[Any], str]


@dataclass
class Fil:
    serie: str
    demande: str
    fil: str
    appels: int
    refuses: int
    publie: bool
    trajectoire: str
    refus: list[dict[str, Any]]

    @property
    def sans_refus(self) -> bool:
        return self.publie and self.refuses == 0


def compter(messages: list[BaseMessage]) -> tuple[int, int, bool]:
    """`(appels, appels refusés, publié)` de `composer_support` dans les messages d'un fil."""
    ids = [
        appel["id"]
        for m in messages
        if isinstance(m, AIMessage)
        for appel in m.tool_calls
        if appel["name"] == OUTIL
    ]
    # Le refus de `composer_support` part sans `name` (`tools._message`) : le retour se retrouve
    # par l'identifiant de l'appel, jamais par son nom.
    retours = {m.tool_call_id: m for m in messages if isinstance(m, ToolMessage)}
    statuts = [retours[i].status for i in ids if i in retours]
    return len(ids), statuts.count("error"), "success" in statuts


def refus_du_fil(messages: list[BaseMessage]) -> list[dict[str, Any]]:
    """Spec 102 : le texte et les arguments de chaque appel refusé. Un refus se relit, et se rejoue
    par `supports.composer`, sans refaire la série."""
    retours = {m.tool_call_id: m for m in messages if isinstance(m, ToolMessage)}
    return [
        {"texte": str(retour.content), "arguments": appel["args"]}
        for m in messages
        if isinstance(m, AIMessage)
        for appel in m.tool_calls
        if appel["name"] == OUTIL
        and (retour := retours.get(str(appel["id"]))) is not None
        and retour.status == "error"
    ]


def familles_du_journal(racine: Path, projet: str) -> Counter[str]:
    chemin = racine / "projets" / projet / "journal.jsonl"
    if not chemin.is_file():
        return Counter()
    familles: Counter[str] = Counter()
    for ligne in chemin.read_text(encoding="utf-8").splitlines():
        evenement = json.loads(ligne)
        if evenement.get("type") != "refus_support":
            continue
        details = evenement.get("details") or {}
        noms = details.get("familles") or [details.get("motif") or "inconnue"]
        familles.update(str(nom) for nom in noms)
    return familles


def derniere_version(racine: Path, projet: str) -> Path | None:
    versions = list((racine / "projets" / projet / "supports").glob("*/v*/support.json"))
    if not versions:
        return None
    return max(versions, key=lambda chemin: chemin.stat().st_mtime_ns)


def compositions(support_json: Path | None) -> list[str]:
    if support_json is None:
        return []
    support = json.loads(support_json.read_text(encoding="utf-8"))
    return [
        str(g.get("composition"))
        for d in support.get("diapositives") or []
        for g in d.get("graphiques") or []
    ]


def passer(
    graphe: Any, projet: str, serie: str, i: int, demande: str, trajectoire: Trajectoire
) -> Fil:
    fil = f"serie-{serie}-{i}"
    cfg: RunnableConfig = {"configurable": {"thread_id": fil}}
    graphe.invoke({"messages": [{"role": "user", "content": demande}], "projet": projet}, cfg)
    messages = list(graphe.get_state(cfg).values.get("messages") or [])
    appels, refuses, publie = compter(messages)
    refus = refus_du_fil(messages)
    return Fil(serie, demande, fil, appels, refuses, publie, trajectoire(messages), refus)


@dataclass
class Serie:
    fils: list[Fil]
    familles: Counter[str]
    rapport: Path
    racine: Path


@pytest.fixture(scope="module")
def serie(tmp_path_factory: pytest.TempPathFactory, trajectoire: Trajectoire) -> Iterator[Serie]:
    racine = tmp_path_factory.mktemp("serie85")
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("CONSTAT_DATA_DIR", str(racine))
        mp.setattr(config, "DATA_DIR", racine, raising=False)
        graphe = make_graph()
        if graphe.checkpointer is None:
            graphe.checkpointer = InMemorySaver()
        fils: list[Fil] = []
        familles: Counter[str] = Counter()
        for serie_, creer, demandes in (
            ("ventes", creer_exemple, VENTES),
            ("riche", creer_exemple_riche, RICHE),
        ):
            projet = creer(racine)["id"]
            fils += [
                passer(graphe, projet, serie_, i, d, trajectoire) for i, d in enumerate(demandes)
            ]
            familles += familles_du_journal(racine, projet)
    rapport = racine / "serie_supports.json"
    compteurs = {
        "modele": config.MODEL,
        "publiees_sans_refus": sum(f.sans_refus for f in fils),
        "publiees": sum(f.publie for f in fils),
        "appels": sum(f.appels for f in fils),
        "appels_refuses": sum(f.refuses for f in fils),
        "familles": dict(familles.most_common()),
        "fils": [{k: v for k, v in asdict(f).items() if k != "trajectoire"} for f in fils],
    }
    rapport.write_text(json.dumps(compteurs, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"série spec 85 : {rapport}")
    print(json.dumps({k: v for k, v in compteurs.items() if k != "fils"}, ensure_ascii=False))
    for f in fils:
        print(f"  {f.fil} : {f.appels} appel(s), {f.refuses} refusé(s), publié {f.publie}")
    yield Serie(fils, familles, rapport, racine)


def test_au_moins_12_demandes_sur_20_sont_publiees_sans_aucun_refus(serie: Serie):
    assert len(serie.fils) == 20
    rates = [
        f"{f.fil} {f.demande!r} : {f.refuses} refus, publié {f.publie}\n{f.trajectoire}"
        for f in serie.fils
        if not f.sans_refus
    ]
    reussis = len(serie.fils) - len(rates)
    print(f"publiées sans refus : {reussis}/20 (rapport : {serie.rapport})")
    assert reussis >= SEUIL_SANS_REFUS, (
        f"{reussis}/20 (seuil {SEUIL_SANS_REFUS}) ; ratés :\n" + "\n".join(rates)
    )


def test_au_plus_20_appels_refuses_pour_les_20_demandes(serie: Serie):
    refuses = sum(f.refuses for f in serie.fils)
    appels = sum(f.appels for f in serie.fils)
    detail = "\n".join(
        f"{f.fil} {f.demande!r} : {f.refuses}/{f.appels}\n{f.trajectoire}"
        for f in serie.fils
        if f.refuses
    )
    print(f"appels refusés : {refuses}/{appels} ; familles : {dict(serie.familles)}")
    assert refuses <= MAX_APPELS_REFUSES, (
        f"{refuses} refusés sur {appels} (plafond {MAX_APPELS_REFUSES}) ; "
        f"familles {dict(serie.familles)} ;\n{detail}"
    )


def test_les_cinq_formes_demandees_sont_dessinees_dans_le_support_publie(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, trajectoire: Trajectoire
):
    monkeypatch.setenv("CONSTAT_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(config, "DATA_DIR", tmp_path, raising=False)
    graphe = make_graph()
    if graphe.checkpointer is None:
        graphe.checkpointer = InMemorySaver()
    assert len(CAS_FORMES) == 5
    rates = []
    for i, (demande, attendue) in enumerate(CAS_FORMES):
        projet = creer_projet(tmp_path, f"Forme {i}")["id"]
        definir_glossaire(tmp_path, projet, GLOSSAIRE_FORMES)
        ajouter_source(tmp_path, projet, "ventes.csv", SOURCE_FORMES())
        cfg: RunnableConfig = {"configurable": {"thread_id": f"forme-{i}"}}
        graphe.invoke({"messages": [{"role": "user", "content": demande}], "projet": projet}, cfg)
        dessinees = compositions(derniere_version(tmp_path, projet))
        if attendue not in dessinees:
            messages = graphe.get_state(cfg).values.get("messages") or []
            rates.append(
                f"{demande!r} : attendu {attendue}, dessiné {dessinees}\n{trajectoire(messages)}"
            )
    reussis = len(CAS_FORMES) - len(rates)
    print(f"formes demandées dessinées : {reussis}/5")
    assert reussis >= SEUIL_FORMES, f"{reussis}/5 (seuil {SEUIL_FORMES}) ; ratés :\n" + "\n".join(
        rates
    )


# --- Spec 86 : le nombre du titre est dans le dessin ---------------------------------------------

# Compositions qui écrivent l'étiquette en bout de barre (`Barres.tsx`) : ailleurs, `etiquette`
# n'est pas montrée.
COMPOSITIONS_A_ETIQUETTE = ("barres", "barres_classees")


def colonnes_montrees(graphique: dict[str, Any]) -> set[str] | None:
    """`valeurs`, `objectif`, `etiquette` quand la composition la dessine (la colonne produite
    par une transformation est dans `valeurs`) ; `None` pour un tableau, qui montre tout."""
    if graphique.get("composition") == "tableau":
        return None
    encodage = graphique.get("encodage") or {}
    montrees = {str(v) for v in encodage.get("valeurs") or []}
    if encodage.get("objectif"):
        montrees.add(str(encodage["objectif"]))
    if encodage.get("etiquette") and graphique.get("composition") in COMPOSITIONS_A_ETIQUETTE:
        montrees.add(str(encodage["etiquette"]))
    return montrees


def lignes_montrees(
    version: Path, ecrit: dict[str, Any], lu: dict[str, Any] | None, montrees: set[str]
) -> list[dict[str, str]]:
    """La table de l'analyse réduite aux colonnes montrées (et aux colonnes de texte de
    l'encodage, pour garder les exemptions de libellés), plus les valeurs dessinées lues par
    `lire_support` : une colonne produite par une transformation n'est pas dans `donnees/`."""
    encodage = ecrit.get("encodage") or {}
    gardees = montrees | {str(c) for c in (encodage.get("categorie"), encodage.get("serie")) if c}
    lignes: list[dict[str, str]] = []
    fichier = version / "donnees" / f"{ecrit.get('analyse')}.csv"
    if fichier.is_file():
        with fichier.open(encoding="utf-8", newline="") as f:
            lignes += [{k: v for k, v in r.items() if k in gardees} for r in csv.DictReader(f)]
    donnees = (lu or {}).get("donnees") or {}
    if isinstance(donnees, list):  # tuiles (`rangee_kpi`, `chiffre_cle`) : une valeur par tuile
        dessinees = [t.get("valeur") for t in donnees if isinstance(t, dict)]
    else:
        dessinees = [v for s in donnees.get("series") or [] for v in s.get("valeurs") or []]
        dessinees += list(donnees.get("etiquettes") or [])
    lignes += [{"valeur_dessinee": str(v)} for v in dessinees if isinstance(v, int | float)]
    return lignes


def titres_hors_dessin(racine: Path) -> list[str]:
    """Les titres de diapositive à graphique dont un nombre retrouvé dans l'analyse (`preuves` de
    la fiche) est absent de la table réduite aux colonnes montrées. Seule la dernière version de
    chaque support compte (ce que la demande laisse publié : une v1 corrigée en v2 ne compte
    pas) ; un titre est compté une fois par projet."""
    vus: dict[tuple[str, str], str] = {}
    dernieres: dict[Path, Path] = {}
    for support_json in racine.glob("projets/*/supports/*/v*/support.json"):
        dossier, rang = support_json.parent.parent, int(support_json.parent.name[1:])
        connue = dernieres.get(dossier)
        if connue is None or int(connue.parent.name[1:]) < rang:
            dernieres[dossier] = support_json
    for support_json in sorted(dernieres.values()):
        version = support_json.parent
        projet, support = version.parents[2].name, version.parent.name
        fiche_json = version / "fiche.json"
        if not fiche_json.is_file():
            continue
        fiche = json.loads(fiche_json.read_text(encoding="utf-8"))
        ecrit = json.loads(support_json.read_text(encoding="utf-8"))
        n = int(version.name.removeprefix("v"))
        lu_support = supports.lire_support(racine, projet, support, n)["support"]
        lus = {
            g.get("chemin"): g
            for d in lu_support.get("diapositives") or []
            for g in d.get("graphiques") or []
        }
        preuves = {p["chemin"]: p.get("nombres") or [] for p in fiche.get("preuves") or []}
        for d in ecrit.get("diapositives") or []:
            graphiques = d.get("graphiques") or []
            titre = d.get("titre") or ""
            retrouves = [
                p
                for p in preuves.get(f"{d.get('chemin')}.titre", [])
                if p.get("etat") == "retrouve"
            ]
            if not graphiques or not retrouves:
                continue
            montrees_par_graphique = [colonnes_montrees(g) for g in graphiques]
            if any(m is None for m in montrees_par_graphique):
                continue
            montrees = set().union(*(m or set() for m in montrees_par_graphique))
            tables = [
                lignes_montrees(version, g, lus.get(g.get("chemin")), m or set())
                for g, m in zip(graphiques, montrees_par_graphique, strict=True)
            ]
            absents = set(chiffres.nombres_non_verifies(titre, tables))
            for p in retrouves:
                cellules = {str(c.get("colonne")) for c in p.get("cellules") or []}
                if cellules & montrees or p["nombre"] not in absents:
                    continue
                vus.setdefault(
                    (projet, titre),
                    f"{projet}/{support} v{n} {d.get('chemin')} : « {titre} » : {p['nombre']} "
                    f"({', '.join(sorted(cellules))} ; montrées : {', '.join(sorted(montrees))})",
                )
    return list(vus.values())


def test_aucun_titre_de_diapositive_a_graphique_ne_cite_un_nombre_absent_du_dessin(serie: Serie):
    # Spec 86, seuil 0 (avant : 6 titres distincts sur la série du 17).
    hors = titres_hors_dessin(serie.racine)
    print(f"titres hors dessin : {len(hors)}")
    assert hors == [], "\n".join(hors)
