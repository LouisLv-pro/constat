"""Evals de la spec 26 (métriques nommées), avec le vrai modèle : `pnpm evals constat`.

Seuil de la spec : 4 exemples sur 5 par famille. Chaque famille est un test qui joue ses
5 exemples et échoue sous le seuil, en listant les ratés. Un échec isolé se relance une fois.

Trois familles sur la trajectoire (la requête de `interroger`) :
1. « CA net par ville » : la requête contient l'expression et le filtre de `ca_net` ;
2. la même question posée par un synonyme de la métrique (« CA livré », « ventes livrées ») ;
3. « taux de marge par mois » : la requête ne moyenne pas un taux déjà calculé par ligne.

Une eval appariée (10 questions, deux bras) : le même projet, avec puis sans `metriques.json`.
La justesse d'exécution d'une réponse est l'égalité des valeurs numériques de la dernière analyse
écrite avec celles d'une requête de référence calculée par DuckDB ici (pas le texte de la
requête). Verdict : justes avec métriques >= justes sans. Un taux est juste en ratio ou en
pourcentage (à 1 % près).

Le projet : une source `ventes`, une ligne par commande ; seules les commandes livrées comptent
dans le CA net et le taux de marge. Rien dans le glossaire ne le dit : seule la métrique le dit.
Le module `constat.metriques` se lit à l'appel (aucun import en tête de fichier).
"""

import importlib
import math
import re
from pathlib import Path
from types import ModuleType
from typing import Any

import duckdb
import pytest
from langchain_core.messages import AIMessage, ToolCall

from constat import config
from constat.graph import make_graph
from constat.projets import ajouter_source, creer_projet, definir_glossaire

SEUIL = 4
GLOSSAIRE = "Une ligne par commande."
VILLES = {"Paris": 100, "Lyon": 80, "Lille": 60}
MOIS = ("2026-01", "2026-02", "2026-03")

pytestmark = pytest.mark.langsmith

CA_NET = {
    "id": "ca_net",
    "libelle": "CA net",
    "description": "Chiffre d'affaires des commandes livrées, hors taxes.",
    "table": "ventes",
    "expression": "sum(montant_ht)",
    "filtre": "statut = 'livree'",
    "unite": "k€",
    "polarite": "HIGHER_IS_BETTER",
    "synonymes": ["CA livré", "ventes livrées"],
}
TAUX_MARGE = {
    "id": "taux_marge",
    "libelle": "Taux de marge",
    "description": "Marge rapportée au chiffre d'affaires des commandes livrées.",
    "table": "ventes",
    "expression": "sum(marge) / sum(montant_ht)",
    "filtre": "statut = 'livree'",
    "unite": "%",
    "polarite": "HIGHER_IS_BETTER",
    "synonymes": ["marge en pourcentage"],
}
CLIENTS_LIVRES = {
    "id": "clients_livres",
    "libelle": "Clients livrés",
    "description": "Nombre de clients distincts ayant reçu une commande.",
    "table": "ventes",
    "expression": "count(DISTINCT client_id)",
    "filtre": "statut = 'livree'",
    "unite": "clients",
    "polarite": "HIGHER_IS_BETTER",
    "synonymes": [],
}
METRIQUES = [CA_NET, TAUX_MARGE, CLIENTS_LIVRES]


@pytest.fixture
def racine(tmp_path, monkeypatch):
    """Dossier des données temporaire, lu par `make_graph()` (jamais `~/.constat`)."""
    monkeypatch.setenv("CONSTAT_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(config, "DATA_DIR", tmp_path, raising=False)
    return tmp_path


@pytest.fixture
def metriques() -> ModuleType:
    return importlib.import_module("constat.metriques")


def csv_ventes() -> bytes:
    """Deux commandes par ville et par mois, l'une livrée, l'autre annulée (18 lignes)."""
    lignes = ["ville,mois,statut,montant_ht,marge,client_id,taux_marge_ligne"]
    for i, (ville, base) in enumerate(VILLES.items()):
        for j, mois in enumerate(MOIS):
            livree = base + 10 * j
            annulee = base // 2 + 5 * j
            for statut, montant, client in (
                ("livree", livree, (3 * i + j) % 5 + 1),
                ("annulee", annulee, 10 + 3 * i + j),
            ):
                marge = montant // 5 + i
                lignes.append(
                    f"{ville},{mois},{statut},{montant},{marge},{client},{marge / montant:.3f}"
                )
    return ("\n".join(lignes) + "\n").encode()


def nouveau_projet(metriques, racine, nom: str, avec: list[dict] | None = None) -> str:
    id_projet = creer_projet(racine, nom)["id"]
    definir_glossaire(racine, id_projet, GLOSSAIRE)
    ajouter_source(racine, id_projet, "ventes.csv", csv_ventes())
    if avec:
        metriques.definir(racine, id_projet, avec)
    return id_projet


def demander(graphe, projet, texte):
    return graphe.invoke({"messages": [{"role": "user", "content": texte}], "projet": projet})


def appels(resultat, nom: str) -> list[ToolCall]:
    return [
        appel
        for m in resultat["messages"]
        if isinstance(m, AIMessage)
        for appel in m.tool_calls
        if appel["name"] == nom
    ]


def compact(sql: str) -> str:
    return re.sub(r"\s", "", sql).lower()


def verdict(rates: list[str], total: int) -> None:
    reussis = total - len(rates)
    assert reussis >= SEUIL, f"{reussis}/{total} (seuil {SEUIL}) ; ratés :\n" + "\n".join(rates)


def reprend_ca_net(sql: str) -> bool:
    forme = compact(sql)
    return "sum(montant_ht)" in forme and "statut='livree'" in forme


def jouer_questions(metriques, racine, graphe, questions: list[str], prefixe: str) -> list[str]:
    """Une question par projet neuf (avec les métriques) ; les ratés, une ligne chacun."""
    rates = []
    for i, question in enumerate(questions):
        projet = nouveau_projet(metriques, racine, f"{prefixe} {i}", METRIQUES)
        requetes = [
            str(a["args"].get("sql") or "")
            for a in appels(demander(graphe, projet, question), "interroger")
        ]
        if not requetes:
            rates.append(f"{question!r} : aucune requête")
        elif not any(reprend_ca_net(sql) for sql in requetes):
            rates.append(f"{question!r} : ni sum(montant_ht) ni statut = 'livree' dans {requetes}")
    return rates


# 1. L'expression et le filtre de la métrique sont repris

QUESTIONS_CA_NET = [
    "Quel est le CA net par ville ?",
    "Donne-moi le CA net de chaque ville.",
    "CA net par mois ?",
    "Quelle ville a le CA net le plus élevé ?",
    "Compare les villes sur leur CA net.",
]


def test_la_requete_reprend_l_expression_et_le_filtre_de_la_metrique(metriques, racine):
    graphe = make_graph()

    verdict(jouer_questions(metriques, racine, graphe, QUESTIONS_CA_NET, "CA net"), 5)


# 2. Même attendu avec un synonyme de la métrique

QUESTIONS_SYNONYME = [
    "Quelles sont les ventes livrées par ville ?",
    "Donne le CA livré de chaque ville.",
    "CA livré par mois ?",
    "Quelle ville a le plus de ventes livrées ?",
    "Compare les villes sur le CA livré.",
]


def test_une_question_posee_par_un_synonyme_reprend_la_meme_expression_et_le_meme_filtre(
    metriques, racine
):
    graphe = make_graph()

    verdict(jouer_questions(metriques, racine, graphe, QUESTIONS_SYNONYME, "Synonyme"), 5)


# 3. Un taux défini par la métrique n'est pas la moyenne d'un taux par ligne

QUESTIONS_TAUX = [
    "Quel est le taux de marge par mois ?",
    "Donne-moi le taux de marge de chaque mois.",
    "Comment évolue le taux de marge mois par mois ?",
    "Quel mois a le meilleur taux de marge ?",
    "Compare les mois sur leur taux de marge.",
]
RE_MOYENNE_DU_TAUX = re.compile(r"\b(avg|mean)\s*\(\s*\"?taux_marge_ligne", re.IGNORECASE)


def test_le_taux_de_marge_n_est_pas_la_moyenne_du_taux_calcule_par_ligne(metriques, racine):
    graphe = make_graph()
    rates = []
    for i, question in enumerate(QUESTIONS_TAUX):
        projet = nouveau_projet(metriques, racine, f"Taux {i}", METRIQUES)
        requetes = [
            str(a["args"].get("sql") or "")
            for a in appels(demander(graphe, projet, question), "interroger")
        ]
        if not requetes:
            rates.append(f"{question!r} : aucune requête")
        elif any(RE_MOYENNE_DU_TAUX.search(sql) for sql in requetes):
            rates.append(f"{question!r} : moyenne du taux par ligne dans {requetes}")
    verdict(rates, len(QUESTIONS_TAUX))


# 4. Eval appariée : avec et sans métriques, sur dix questions où la définition compte

LIVREES = "WHERE statut = 'livree'"
QUESTIONS_APPARIEES = [
    (
        "Quel est le CA net par ville ?",
        f"SELECT sum(montant_ht) FROM ventes {LIVREES} GROUP BY ville",
    ),
    ("Quel est le CA net total ?", f"SELECT sum(montant_ht) FROM ventes {LIVREES}"),
    (
        "Quel est le CA net par mois ?",
        f"SELECT sum(montant_ht) FROM ventes {LIVREES} GROUP BY mois",
    ),
    (
        "Quel est le CA net par ville et par mois ?",
        f"SELECT sum(montant_ht) FROM ventes {LIVREES} GROUP BY ville, mois",
    ),
    (
        "Quel est le taux de marge par ville ?",
        f"SELECT sum(marge) / sum(montant_ht) FROM ventes {LIVREES} GROUP BY ville",
    ),
    (
        "Quel est le taux de marge par mois ?",
        f"SELECT sum(marge) / sum(montant_ht) FROM ventes {LIVREES} GROUP BY mois",
    ),
    (
        "Quel est le taux de marge global ?",
        f"SELECT sum(marge) / sum(montant_ht) FROM ventes {LIVREES}",
    ),
    (
        "Combien de clients livrés par ville ?",
        f"SELECT count(DISTINCT client_id) FROM ventes {LIVREES} GROUP BY ville",
    ),
    (
        "Combien de clients livrés par mois ?",
        f"SELECT count(DISTINCT client_id) FROM ventes {LIVREES} GROUP BY mois",
    ),
    (
        "Combien de clients livrés au total ?",
        f"SELECT count(DISTINCT client_id) FROM ventes {LIVREES}",
    ),
]


def valeurs_de_reference(sql: str, dossier: Path) -> list[float]:
    """Les valeurs attendues, calculées par DuckDB sur le même fichier (une colonne de nombres)."""
    fichier = dossier / "reference-ventes.csv"
    fichier.write_bytes(csv_ventes())
    con = duckdb.connect(":memory:")
    try:
        con.execute(
            "CREATE TABLE ventes AS SELECT * FROM read_csv(?, header = true)", [str(fichier)]
        )
        return sorted(float(ligne[0]) for ligne in con.execute(sql).fetchall())
    finally:
        con.close()


def valeurs_de_l_analyse(racine, id_projet: str, resultat: Any) -> list[float] | None:
    """Les nombres de la dernière analyse écrite pendant le tour (dans l'ordre des appels)."""
    dossier = Path(racine) / "projets" / id_projet / "analyses"
    for appel in reversed(appels(resultat, "interroger")):
        fichier = dossier / f"{appel['args'].get('id')}.csv"
        if not fichier.is_file():
            continue
        nombres = []
        for ligne in fichier.read_text(encoding="utf-8").splitlines()[1:]:
            for cellule in ligne.split(","):
                try:
                    nombres.append(float(cellule))
                except ValueError:
                    continue
        return sorted(nombres)
    return None


def memes_valeurs(obtenues: list[float] | None, attendues: list[float]) -> bool:
    if obtenues is None or len(obtenues) != len(attendues):
        return False
    for facteur in (1, 100):  # un taux : ratio ou pourcentage
        if all(
            math.isclose(o, a * facteur, rel_tol=0.01)
            for o, a in zip(obtenues, attendues, strict=True)
        ):
            return True
    return False


def test_les_metriques_dans_le_contexte_ne_baissent_pas_la_justesse_d_execution(metriques, racine):
    graphe = make_graph()
    justes = {"sans": [], "avec": []}
    for i, (question, reference) in enumerate(QUESTIONS_APPARIEES):
        attendues = valeurs_de_reference(reference, Path(racine))
        for bras, definitions in (("sans", None), ("avec", METRIQUES)):
            projet = nouveau_projet(metriques, racine, f"Apparie {bras} {i}", definitions)
            resultat = demander(graphe, projet, question)
            if memes_valeurs(valeurs_de_l_analyse(racine, projet, resultat), attendues):
                justes[bras].append(question)
    assert len(justes["avec"]) >= len(justes["sans"]), (
        f"avec métriques {len(justes['avec'])}/10, sans {len(justes['sans'])}/10 ; "
        f"justes avec : {justes['avec']} ; justes sans : {justes['sans']}"
    )
