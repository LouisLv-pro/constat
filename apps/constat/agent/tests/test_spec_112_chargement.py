"""Spec 112 : les types d'une source sont décidés une fois sur tout le fichier, puis gardés tant qu'il ne
change pas (les redécider à chaque filtre prend l'essentiel de la seconde permise). Une vignette doit donc
rendre exactement ce qu'`interroger` a rendu, et suivre le fichier. Ni réseau ni clé.

Le projet et les aides sont ceux de `test_spec_112_moteur.py`, chargés par chemin (mode importlib).
"""

import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from constat import projets, requetes

_CHEMIN = Path(__file__).with_name("test_spec_112_moteur.py")
_spec = importlib.util.spec_from_file_location("t112_aides_chargement", _CHEMIN)
assert _spec is not None and _spec.loader is not None
t: ModuleType = importlib.util.module_from_spec(_spec)
sys.modules["t112_aides_chargement"] = t
_spec.loader.exec_module(t)

TOUT = "SELECT * FROM fiches"
# Le dernier type ne se voit qu'après les 20 480 premières lignes, l'échantillon habituel de DuckDB.
LONGUE = "ref,valeur\n" + "".join(f"{n},{n}\n" for n in range(25_000)) + "A1,1.5\n"


def calculee(p: Any, sql: str) -> list[list[str]]:
    """Les lignes qu'`interroger` a écrites pour cette requête."""
    p.interroger("fiches", sql)
    contenu = (p.dossier / "analyses" / "fiches.csv").read_bytes()
    return requetes.tableau(contenu, "fiches")[1]


@pytest.mark.parametrize(
    ("contenu", "sql"),
    [
        pytest.param("ref,n\n#x,1\n#y,2\n", TOUT, id="diese"),
        pytest.param('a;b,n\n"x, y",1\n"d\'un ""mot""",2\n', TOUT, id="guillemets"),
        pytest.param("jour,n\n31/01/2025,1\n01/02/2025,2\n", TOUT, id="date-francaise"),
        pytest.param("code\n7\n8\n", TOUT, id="une-seule-colonne"),
        pytest.param("code,vide\n01,\n02,\n", TOUT, id="colonne-vide"),
        pytest.param(LONGUE, f"{TOUT} ORDER BY valeur LIMIT 5", id="type-au-dela-de-l-echantillon"),
    ],
)
def test_une_vignette_lit_la_source_comme_interroger(
    tmp_path: Path, contenu: str, sql: str
) -> None:
    # Bug attrapé : une source relue avec d'autres types ou d'autres séparateurs : des lignes perdues, une
    # date lue à l'envers, ou « La source ne se lit pas » pour un fichier que l'agent interroge.
    p = t.Projet112(tmp_path / "donnees")
    projets.ajouter_source(p.racine, p.id, "fiches.csv", contenu.encode("utf-8"))
    attendues = calculee(p, sql)
    tableau = p.creer(t.une_vignette("fiches", "Fiches", ()), analyses_du_fil=["fiches"])

    for _ in range(2):  # la seconde lecture reprend les types gardés
        (vignette,) = tableau._lire()["vignettes"]
        assert (vignette["etat"], vignette["lignes"]) == ("pret", attendues), json.dumps(vignette)


def test_une_requete_qui_designe_la_source_entiere_est_refusee(tmp_path: Path) -> None:
    # Bug attrapé : `memory.main.fiches` échappe à la copie filtrée ; la vignette garde tout le réseau à
    # côté du filtre, sans un mot. `main.fiches`, elle, suit le filtre.
    p = t.Projet112(tmp_path / "donnees")
    projets.ajouter_source(p.racine, p.id, "fiches.csv", b"ville,n\nLyon,1\nNice,2\n")
    filtre = {"libelle": "Ville", "colonnes": ["fiches.ville"]}
    voulue = t.une_vignette("fiches", "Fiches", [filtre])
    for prefixe, permise in (("memory.main", False), ("main", True)):
        p.interroger("fiches", f"SELECT ville, n FROM {prefixe}.fiches ORDER BY n")
        if not permise:
            assert "fiches" in p.refuser(voulue, analyses_du_fil=["fiches"])
            continue
        lu = p.creer(voulue, analyses_du_fil=["fiches"]).lire({"Ville": ["Nice"]})
        assert [v["lignes"] for v in lu["vignettes"]] == [[["Nice", "2"]]]


def test_une_source_redeposee_avec_d_autres_types_est_relue(tmp_path: Path) -> None:
    # Bug attrapé : les types de l'ancien fichier appliqués au nouveau, de même nom et de même taille.
    p = t.Projet112(tmp_path / "donnees")
    projets.ajouter_source(p.racine, p.id, "fiches.csv", b"code,n\n10,1\n20,2\n")
    p.interroger("fiches", "SELECT code, n FROM fiches ORDER BY n")
    tableau = p.creer(t.une_vignette("fiches", "Fiches", ()), analyses_du_fil=["fiches"])
    assert tableau._lire()["vignettes"][0]["lignes"] == [["10", "1"], ["20", "2"]]

    projets.ajouter_source(p.racine, p.id, "fiches.csv", b"code,n\nA1,1\nB2,2\n")

    assert tableau._lire()["vignettes"][0]["lignes"] == [["A1", "1"], ["B2", "2"]]
