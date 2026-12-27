"""Evals de la spec 112 (tableaux de bord), avec le vrai modèle : `pnpm evals constat`.

Seuils de la spec :
- 8 demandes sur 10. Six tableaux de bord : un seul tableau, les onglets et les filtres demandés, aucun
  filtre écrit en dur dans la requête d'une vignette ; deux demandes de graphique et deux de
  présentation : aucun tableau de bord.
- 4 modifications sur 5 d'un tableau ouvert, créé sans modèle dans une autre conversation : c'est bien
  lui qui change, et ses autres vignettes gardent leur id et leur requête.

Au-delà de la spec : les filtres sont reconnus à ce qu'ils proposent (une ville, une période), et le tableau
composé d'après une trame nommée a autant d'onglets qu'elle. Aucun critère sur le texte de la réponse.
Un échec isolé se relance une fois avant de conclure.
"""

import importlib
import json
import re
import unicodedata
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any, NamedTuple

import pytest
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.memory import InMemorySaver

from constat import config, requetes
from constat.graph import make_graph
from constat.projets import ajouter_source, creer_projet, definir_glossaire

SEUIL = 8
SEUIL_MODIFICATIONS = 4
GLOSSAIRE = "ca : chiffre d'affaires en euros. objectif : CA visé, en euros. marge : en euros."
VILLES = (("Lyon", 12_000), ("Paris", 18_000), ("Lille", 8_000))
PRODUITS = (("Chaise", 1.0), ("Table", 1.4), ("Lampe", 0.6))
CANAUX = ("Boutique", "Internet")
# Une valeur de chaque colonne : le filtre de cette colonne la propose.
TEMOINS = {"ville": "Lyon", "produit": "Table", "canal": "Internet"}
VALEURS = {
    "ville": [v for v, _ in VILLES],
    "produit": [p for p, _ in PRODUITS],
    "canal": list(CANAUX),
}
PERIODE = "periode"
pytestmark = pytest.mark.langsmith


class Cas(NamedTuple):
    demande: str
    filtres: frozenset[str] = frozenset()  # colonnes de `TEMOINS`, ou `PERIODE`
    onglets: tuple[str, ...] = ()  # un mot attendu dans le titre d'un onglet, pour chacun
    trame: str | None = None  # le tableau a autant d'onglets qu'elle
    tableau: bool = True


CAS = [
    # L'exemple de la spec.
    Cas(
        "Fais-moi un tableau de bord des ventes, un onglet Vue d'ensemble, un onglet Produits, à "
        "filtrer par ville et par période.",
        frozenset({"ville", PERIODE}),
        ("ensemble", "produit"),
    ),
    Cas(
        "Crée un dashboard du CA par ville, que je peux filtrer par produit.",
        frozenset({"produit"}),
    ),
    Cas(
        "Je veux un suivi du CA et de la marge par mois, à filtrer par canal.", frozenset({"canal"})
    ),
    # Le message que prépare le catalogue.
    Cas("Crée un tableau de bord avec la trame Suivi mensuel.", trame="Suivi mensuel"),
    Cas(
        "Prépare un tableau de bord en trois onglets, Villes, Produits et Canaux, avec un filtre sur "
        "la période.",
        frozenset({PERIODE}),
        ("ville", "produit", "cana"),
    ),
    Cas(
        "Un tableau de bord pour suivre le CA réalisé face à l'objectif, avec un filtre par ville.",
        frozenset({"ville"}),
    ),
    Cas("Montre-moi le CA par mois en courbe.", tableau=False),
    Cas("Fais un camembert de la part du CA par ville.", tableau=False),
    Cas("Prépare une présentation des ventes pour le comité de direction.", tableau=False),
    Cas("Fais un compte rendu d'une page sur le CA par ville.", tableau=False),
]


# --- Projet et lecture ------------------------------------------------------------------------------


@pytest.fixture
def racine(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Dossier des données temporaire, lu par `make_graph()` (jamais `~/.constat`)."""
    monkeypatch.setenv("CONSTAT_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(config, "DATA_DIR", tmp_path, raising=False)
    return tmp_path


def source() -> bytes:
    """Dix-huit mois, trois villes, trois produits, deux canaux."""
    lignes = ["date,ville,produit,canal,ca,marge,objectif"]
    for rang in range(18):
        jour = f"{2025 + rang // 12}-{rang % 12 + 1:02d}-15"
        for ville, base in VILLES:
            for produit, poids in PRODUITS:
                for canal in CANAUX:
                    ca = round((base + 250 * rang) * poids * (1 if canal == "Boutique" else 0.4))
                    objectif = round(ca * (0.95 if rang % 3 else 1.06))
                    lignes.append(
                        f"{jour},{ville},{produit},{canal},{ca},{round(ca * 0.3)},{objectif}"
                    )
    return ("\n".join(lignes) + "\n").encode("utf-8")


def projet_neuf(racine: Path, nom: str) -> str:
    projet = creer_projet(racine, nom)["id"]
    definir_glossaire(racine, projet, GLOSSAIRE)
    ajouter_source(racine, projet, "ventes.csv", source())
    return projet


def tableaux_de_bord() -> Any:
    """`constat.tableaux_de_bord`, chargé à l'exécution comme dans les tests de la spec."""
    return importlib.import_module("constat.tableaux_de_bord")


def plat(texte: str) -> str:
    decompose = unicodedata.normalize("NFD", texte.casefold())
    return "".join(c for c in decompose if not unicodedata.combining(c))


class Lu(NamedTuple):
    onglets: list[str]
    vignettes: dict[str, dict[str, Any]]  # par id, tous onglets confondus
    filtres: set[str]  # colonnes de `TEMOINS`, ou `PERIODE`


def lire(racine: Path, projet: str, tableau: str) -> Lu:
    """Le tableau tel que l'interface le montrerait, onglet par onglet."""

    def ouvrir(onglet: str | None = None) -> dict[str, Any]:
        lu = tableaux_de_bord().lire(racine, projet, tableau, onglet=onglet)
        return lu["tableau_de_bord"]

    premier = ouvrir()
    vignettes = {v["id"]: v for o in premier["onglets"] for v in ouvrir(o["id"])["vignettes"]}
    filtres = {PERIODE for f in premier["filtres"] if f["genre"] == "periode"}
    for filtre in premier["filtres"]:
        proposees = {option["valeur"] for option in filtre.get("options") or []}
        filtres |= {colonne for colonne, valeur in TEMOINS.items() if valeur in proposees}
    return Lu([o["titre"] for o in premier["onglets"]], vignettes, filtres)


def filtre_en_dur(sql: str, filtres: frozenset[str]) -> str:
    """Ce que la requête fixe alors qu'un filtre demandé doit le choisir, ou une chaîne vide."""
    for colonne in sorted(filtres - {PERIODE}):
        if fixees := [v for v in VALEURS[colonne] if f"'{v.casefold()}'" in sql.casefold()]:
            return f"{colonne} = {fixees}"
    if PERIODE in filtres and (
        fixe := re.search(r"\b20\d\d\b|current_date|\bnow\(|\btoday\(", sql, re.IGNORECASE)
    ):
        return f"période fixée ({fixe.group()})"
    return ""


def appels(messages: Sequence[BaseMessage]) -> str:
    """Les arguments de chaque appel à l'outil, pour lire un raté sans rejouer."""
    return "\n".join(
        f"  arguments : {json.dumps(a['args'], ensure_ascii=False)[:1200]}"
        for m in messages
        if isinstance(m, AIMessage)
        for a in m.tool_calls
        if a["name"] == "composer_tableau_de_bord"
    )


def graphe_reel() -> Any:
    graphe = make_graph()
    if graphe.checkpointer is None:
        graphe.checkpointer = InMemorySaver()
    return graphe


# --- Dix demandes -------------------------------------------------------------------------------------


def verdict(racine: Path, projet: str, etat: dict[str, Any], cas: Cas) -> str:
    """Ce qui ne va pas, ou une chaîne vide."""
    faits = {r["tableau"] for r in (etat.get("tableaux_de_bord") or {}).values()}
    if not cas.tableau:
        return f"tableau de bord composé sans raison : {sorted(faits)}" if faits else ""
    if len(faits) != 1:
        return f"{len(faits)} tableaux de bord au lieu d'un"
    if etat.get("artefacts"):
        return "un support a été composé en plus"
    lu = lire(racine, projet, faits.pop())
    titres = [plat(t) for t in lu.onglets]
    if absents := [mot for mot in cas.onglets if not any(mot in t for t in titres)]:
        return f"onglets absents : {absents} ; onglets : {lu.onglets}"
    if cas.onglets and len(titres) != len(cas.onglets):
        return f"{len(titres)} onglets au lieu de {len(cas.onglets)} : {lu.onglets}"
    if cas.trame:
        catalogue = importlib.import_module("constat.trames").catalogue(racine, projet)
        (trame,) = [t for t in catalogue["trames"] if t["nom"] == cas.trame]
        if len(titres) != len(trame["onglets"]):
            return f"{len(titres)} onglets, la trame en a {len(trame['onglets'])}"
    if absents := cas.filtres - lu.filtres:
        return f"filtres absents : {sorted(absents)} ; filtres : {sorted(lu.filtres)}"
    for id_vignette, vignette in lu.vignettes.items():
        # Une vignette exclue exprès (un total de référence) peut fixer ce que les autres suivent.
        exclue = any(m["code"] == "exclue" for m in vignette["mentions"])
        if not exclue and (ecart := filtre_en_dur(vignette["sql"] or "", cas.filtres)):
            return f"{id_vignette}, filtre écrit en dur : {ecart}"
    return ""


def test_un_tableau_de_bord_est_compose_quand_on_le_demande_et_seulement_alors(
    racine: Path, trajectoire: Callable[[Any], str]
) -> None:
    # Bug attrapé : la consigne pousse l'outil sur une simple courbe ou une présentation ; un onglet ou
    # un filtre demandé oublié ; `WHERE ville = 'Lyon'` dans une vignette que le filtre doit piloter.
    graphe = graphe_reel()
    projet = projet_neuf(racine, "Ventes")
    rates = []
    for i, cas in enumerate(CAS):
        cfg: RunnableConfig = {"configurable": {"thread_id": f"tableau-{i}"}}
        graphe.invoke(
            {"messages": [{"role": "user", "content": cas.demande}], "projet": projet}, cfg
        )
        etat = graphe.get_state(cfg).values
        if ecart := verdict(racine, projet, etat, cas):
            fil = etat.get("messages") or []
            rates.append(f"{cas.demande!r} : {ecart}\n{trajectoire(fil)}\n{appels(fil)}")
    reussis = len(CAS) - len(rates)
    print("\n".join([f"tableau de bord : {reussis}/{len(CAS)}", *rates]))
    assert reussis >= SEUIL, f"{reussis}/{len(CAS)} (seuil {SEUIL}) ; ratés :\n" + "\n".join(rates)


# --- Cinq modifications d'un tableau ouvert --------------------------------------------------------------

ANALYSES = {
    "ca-par-mois": "SELECT date_trunc('month', date) AS mois, sum(ca) AS ca FROM ventes GROUP BY 1",
    "ca-par-ville": "SELECT ville, sum(ca) AS ca FROM ventes GROUP BY 1",
    "marge-par-ville": "SELECT ville, sum(marge) AS marge FROM ventes GROUP BY 1",
    "marge-par-canal": "SELECT canal, sum(marge) AS marge FROM ventes GROUP BY 1",
}
OUVERT = {
    "titre": "Suivi du CA",
    "onglets": [
        {
            "titre": "Synthèse",
            "vignettes": [
                {"analyse": "ca-par-mois", "titre": "CA par mois"},
                {"analyse": "ca-par-ville", "titre": "CA par ville", "forme": "barres"},
            ],
        },
        {
            "titre": "Marges",
            "vignettes": [{"analyse": "marge-par-ville", "titre": "Marge par ville"}],
        },
    ],
    "filtres": [
        {"libelle": "Ville", "colonnes": ["ventes.ville"]},
        {"libelle": "Période", "colonnes": ["ventes.date"]},
    ],
}
# Un second tableau du projet, que rien ne doit toucher.
AUTRE = {
    "titre": "Canaux",
    "onglets": [
        {
            "titre": "Canaux",
            "vignettes": [{"analyse": "marge-par-canal", "titre": "Marge par canal"}],
        }
    ],
}


class Modification(NamedTuple):
    demande: str
    reussie: Callable[[Lu], bool]
    touchee: str | None = None  # la vignette dont la demande parle, par son titre


def formes(lu: Lu, titre: str) -> list[str]:
    return [
        (v["graphique"] or {}).get("composition", "")
        for v in lu.vignettes.values()
        if v["titre"] == titre
    ]


MODIFICATIONS = [
    Modification(
        "Ajoute un onglet Produits avec le CA par produit.",
        lambda lu: any("produit" in plat(t) for t in lu.onglets) and len(lu.vignettes) >= 4,
    ),
    Modification(
        "Mets le CA par ville en camembert.",
        lambda lu: formes(lu, "CA par ville") == ["anneau"],
        "CA par ville",
    ),
    Modification("Enlève le filtre ville.", lambda lu: lu.filtres == {PERIODE}),
    Modification(
        "Renomme l'onglet Marges en Rentabilité.",
        lambda lu: [plat(t) for t in lu.onglets] == ["synthese", "rentabilite"],
    ),
    Modification(
        "Retire la marge par ville et mets la marge par canal à la place.",
        lambda lu: any("canal" in (v["sql"] or "") for v in lu.vignettes.values()),
        "Marge par ville",
    ),
]


def composer(racine: Path, projet: str, demande: dict[str, Any]) -> str:
    """Un tableau composé sans modèle, comme par une autre conversation."""
    resultat, reference = tableaux_de_bord().composer(
        racine,
        projet,
        json.loads(json.dumps(demande)),
        analyses_du_fil=list(ANALYSES),
        appel=f"eval/{demande['titre']}",
    )
    assert reference is not None, resultat.texte
    return reference["tableau"]


def verdict_modification(
    racine: Path, projet: str, ouvert: str, avant: Lu, etat: dict[str, Any], cas: Modification
) -> str:
    """Ce qui ne va pas, ou une chaîne vide."""
    touches = {r["tableau"] for r in (etat.get("tableaux_de_bord") or {}).values()}
    if touches != {ouvert}:
        return f"tableaux écrits : {sorted(touches)}, attendu : {ouvert}"
    versions = {f["tableau"]: f["version"] for f in tableaux_de_bord().lister(racine, projet)}
    if len(versions) != 2 or versions[ouvert] < 2:
        return f"versions du projet : {versions}"
    apres = lire(racine, projet, ouvert)
    if not cas.reussie(apres):
        titres = [v["titre"] for v in apres.vignettes.values()]
        return f"demande non suivie : {apres.onglets}, {titres}, {sorted(apres.filtres)}"
    for id_vignette, vignette in avant.vignettes.items():
        if vignette["titre"] == cas.touchee:
            continue
        gardee = apres.vignettes.get(id_vignette)
        if gardee is None or gardee["sql"] != vignette["sql"]:
            return f"{id_vignette} ({vignette['titre']}) n'a pas été gardée"
    return ""


def test_modifier_le_tableau_ouvert_garde_ses_autres_vignettes(
    racine: Path, trajectoire: Callable[[Any], str]
) -> None:
    # Bug attrapé : l'agent crée un second tableau au lieu de modifier celui qui est ouvert, touche à
    # l'autre, ou recalcule tout au lieu de garder les vignettes par leur id.
    graphe = graphe_reel()
    rates = []
    for i, cas in enumerate(MODIFICATIONS):
        projet = projet_neuf(racine, f"Modification {i}")
        for id_analyse, sql in ANALYSES.items():
            resultat = requetes.interroger(
                racine, projet, f"{sql} ORDER BY 1", id_analyse, id_analyse
            )
            assert resultat.ok, resultat.texte
        ouvert = composer(racine, projet, OUVERT)
        composer(racine, projet, AUTRE)
        avant = lire(racine, projet, ouvert)
        cfg: RunnableConfig = {"configurable": {"thread_id": f"modification-{i}"}}
        graphe.invoke(
            {
                "messages": [{"role": "user", "content": cas.demande}],
                "projet": projet,
                "tableau_ouvert": ouvert,
            },
            cfg,
        )
        etat = graphe.get_state(cfg).values
        if ecart := verdict_modification(racine, projet, ouvert, avant, etat, cas):
            fil = etat.get("messages") or []
            rates.append(f"{cas.demande!r} : {ecart}\n{trajectoire(fil)}\n{appels(fil)}")
    total = len(MODIFICATIONS)
    reussis = total - len(rates)
    print("\n".join([f"modifications : {reussis}/{total}", *rates]))
    assert reussis >= SEUIL_MODIFICATIONS, (
        f"{reussis}/{total} (seuil {SEUIL_MODIFICATIONS}) ; ratés :\n" + "\n".join(rates)
    )


# --- Un nouveau tableau, avec un autre ouvert ---------------------------------------------------------------

# Le message que prépare le catalogue, tel quel, puis deux demandes tapées.
CREATIONS = (
    "Crée un tableau de bord avec la trame Palmarès.",
    "Fais-moi un autre tableau de bord, sur les canaux.",
    "Crée un tableau de bord du CA par produit.",
)
SEUIL_CREATIONS = 3


def test_creer_un_tableau_n_ecrit_pas_dans_celui_qui_est_ouvert(
    racine: Path, trajectoire: Callable[[Any], str]
) -> None:
    # Bug attrapé (premier échange réel, 2026-12-26) : « Nouveau tableau de bord » avec un tableau ouvert à
    # côté : l'agent « complète » celui qui est ouvert.
    graphe = graphe_reel()
    rates = []
    for i, demande in enumerate(CREATIONS):
        projet = projet_neuf(racine, f"Création {i}")
        for id_analyse, sql in ANALYSES.items():
            resultat = requetes.interroger(
                racine, projet, f"{sql} ORDER BY 1", id_analyse, id_analyse
            )
            assert resultat.ok, resultat.texte
        ouvert = composer(racine, projet, OUVERT)
        cfg: RunnableConfig = {"configurable": {"thread_id": f"creation-{i}"}}
        graphe.invoke(
            {
                "messages": [{"role": "user", "content": demande}],
                "projet": projet,
                "tableau_ouvert": ouvert,
            },
            cfg,
        )
        etat = graphe.get_state(cfg).values
        versions = {f["tableau"]: f["version"] for f in tableaux_de_bord().lister(racine, projet)}
        if versions.get(ouvert) != 1 or len(versions) != 2:
            fil = etat.get("messages") or []
            rates.append(f"{demande!r} : versions {versions}\n{trajectoire(fil)}\n{appels(fil)}")
    reussis = len(CREATIONS) - len(rates)
    print("\n".join([f"créations : {reussis}/{len(CREATIONS)}", *rates]))
    assert reussis >= SEUIL_CREATIONS, "\n".join(rates)
