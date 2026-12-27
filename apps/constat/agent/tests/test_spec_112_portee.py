"""Spec 112, « Aucun filtre muet » et aucune fausse alerte : quelles tables suivent un filtre posé sur une
autre, d'après la requête et les relations confirmées (`constat.portee`). Vu au premier échange réel :
filtrer les commandes filtre leurs lignes, et chaque vignette disait pourtant « Suit en partie ».
Ni réseau ni clé.
"""

import importlib.util
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from constat import portee, relations

_CHEMIN = Path(__file__).with_name("test_spec_112_moteur.py")
_spec = importlib.util.spec_from_file_location("t112_aides_portee", _CHEMIN)
assert _spec is not None and _spec.loader is not None
t: ModuleType = importlib.util.module_from_spec(_spec)
sys.modules["t112_aides_portee"] = t
_spec.loader.exec_module(t)

base_figee, p = t.base_figee, t.p  # les fixtures du projet

LIENS = [
    ("lignes.commande_id", "commandes.commande_id"),
    ("lignes.produit_id", "produits.produit_id"),
    ("produits.fournisseur_id", "fournisseurs.fournisseur_id"),
    ("commandes.magasin_id", "magasins.magasin_id"),
    ("objectifs.magasin_id", "magasins.magasin_id"),
]
MESURES = {
    "commandes": {"montant"},
    "lignes": {"quantite", "prix"},
    "produits": {"cout"},
    "magasins": {"surface"},
    "objectifs": {"objectif"},
}
JOINTES = (
    "FROM lignes l JOIN commandes c ON c.commande_id = l.commande_id "
    "JOIN produits p ON p.produit_id = l.produit_id"
)


def suivent(sql: str, *filtrees: str, liens: Any = LIENS) -> set[str]:
    return portee.suivent(sql, set(filtrees), liens, MESURES)


@pytest.mark.parametrize(
    ("sql", "filtrees", "attendues"),
    [
        pytest.param(
            f"SELECT p.categorie, sum(l.quantite * l.prix) {JOINTES} GROUP BY 1",
            {"commandes"},
            {"lignes", "produits"},
            id="lignes-de-commandes-filtrees",
        ),
        pytest.param(
            f"WITH base AS (SELECT p.nom, l.quantite {JOINTES}) SELECT nom, sum(quantite) FROM base GROUP BY 1",
            {"commandes"},
            {"lignes", "produits"},
            id="dans-un-with",
        ),
        pytest.param(
            f"SELECT p.categorie, sum(p.cout) {JOINTES} GROUP BY 1",
            {"commandes"},
            {"lignes"},
            id="montant-de-la-table-de-libelles",
        ),
        pytest.param(
            f"SELECT count(DISTINCT l.commande_id) {JOINTES}",
            {"produits"},
            {"lignes", "commandes"},
            id="commandes-comptees-par-produit",
        ),
        pytest.param(
            f"SELECT avg(c.montant) {JOINTES}",
            {"produits"},
            {"lignes"},
            id="montant-entier-de-la-commande",
        ),
        pytest.param(
            "SELECT f.nom, sum(l.quantite) FROM lignes l JOIN produits p USING (produit_id) "
            "JOIN fournisseurs f ON f.fournisseur_id = p.fournisseur_id "
            "JOIN commandes c USING (commande_id) GROUP BY 1",
            {"commandes"},
            {"lignes", "produits", "fournisseurs"},
            id="libelles-de-libelles-et-using",
        ),
    ],
)
def test_une_table_reliee_suit_le_filtre(sql: str, filtrees: set[str], attendues: set[str]) -> None:
    # Bug attrapé : « Suit en partie » sous chaque vignette d'un projet à plusieurs tables : l'alerte est
    # fausse, et celles qui sont vraies ne se lisent plus. Ou l'inverse, une somme entière sans un mot.
    assert suivent(sql, *filtrees) == attendues


@pytest.mark.parametrize(
    "sql",
    [
        pytest.param(
            "SELECT sum(l.quantite) FROM lignes l LEFT JOIN commandes c ON c.commande_id = l.commande_id",
            id="jointure-externe",
        ),
        pytest.param(
            "WITH l AS (SELECT commande_id, sum(quantite) AS q FROM lignes GROUP BY 1) "
            "SELECT sum(l.q) FROM l JOIN commandes c ON c.commande_id = l.commande_id",
            id="agregee-avant-la-jointure",
        ),
        pytest.param(
            "SELECT sum(l.quantite), sum(c.montant) FROM lignes l JOIN commandes c ON c.magasin_id = l.produit_id",
            id="jointe-sur-autre-chose",
        ),
        pytest.param(
            "SELECT sum(montant) FROM commandes UNION ALL SELECT sum(quantite) FROM lignes",
            id="lue-a-part",
        ),
        pytest.param("SELECT * FROM lignes, commandes", id="produit-cartesien"),
        pytest.param("SELECT illisible FROM (", id="requete-illisible"),
    ],
)
def test_dans_le_doute_la_table_ne_suit_pas(sql: str) -> None:
    # Bug attrapé : une règle trop large qui efface une alerte vraie.
    assert suivent(sql, "commandes") == set()


def test_un_objectif_ne_suit_pas_les_ventes_du_meme_magasin() -> None:
    # Bug attrapé : commandes et objectifs partagent le magasin ; une période posée sur les commandes ne
    # réduit pas l'objectif, et l'écart affiché serait faux sans un mot.
    sql = (
        "SELECT m.nom, sum(c.montant), max(o.objectif) FROM commandes c "
        "JOIN magasins m ON m.magasin_id = c.magasin_id "
        "JOIN objectifs o ON o.magasin_id = m.magasin_id GROUP BY 1"
    )
    assert suivent(sql, "commandes") == {"magasins"}


def test_sans_relation_confirmee_rien_ne_suit() -> None:
    # Bug attrapé : une relation devinée par le nom d'une colonne.
    assert suivent(f"SELECT sum(l.quantite) {JOINTES}", "commandes", liens=[]) == set()


def test_l_ecran_ne_dit_plus_qu_une_ligne_de_commande_suit_en_partie(p: Any) -> None:
    # Bug attrapé : la règle juste, mais pas branchée, ou branchée sur une relation seulement proposée.
    p.deposer(
        "commandes", ("commande_id", "passee_le"), [("a1", "2025-01-04"), ("a2", "2025-02-05")]
    )
    p.deposer("lignes", ("commande_id", "quantite"), [("a1", 3), ("a1", 4), ("a2", 5)])
    sql = "SELECT sum(l.quantite) AS unites FROM lignes l JOIN commandes c ON c.commande_id = l.commande_id"
    p.interroger("unites", sql)
    periode = {"libelle": "Période", "colonnes": ["commandes.passee_le"]}
    lien = {"de": "lignes.commande_id", "vers": "commandes.commande_id", "cardinalite": "n-1"}

    def mentions(statut: str) -> list[str]:
        relations.definir_relations(p.racine, p.id, [{**lien, "statut": statut}])
        tableau = p.creer(t.une_vignette("unites", "Unités", [periode]), analyses_du_fil=["unites"])
        (vignette,) = tableau.lire({"Période": "dernier_mois"})["vignettes"]
        assert vignette["lignes"] == [["5"]]
        return [m["code"] for m in vignette["mentions"]]

    assert mentions("proposee") == ["filtre_partiel"]
    assert mentions("confirmee") == []
