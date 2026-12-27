"""Spec 112, défauts vus dans le premier échange avec un vrai modèle (`deepseek-flash`, 2026-12-26) :
ce qu'il omet, les mots qu'il reprend de nos trames, et ce que l'écran montre alors. Ni réseau ni clé.

Le projet et les aides sont ceux de `test_spec_112_moteur.py`, chargés par chemin (mode importlib).
"""

import importlib.util
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

_CHEMIN = Path(__file__).with_name("test_spec_112_moteur.py")
_spec = importlib.util.spec_from_file_location("t112_aides_echange", _CHEMIN)
assert _spec is not None and _spec.loader is not None
t: ModuleType = importlib.util.module_from_spec(_spec)
sys.modules["t112_aides_echange"] = t
_spec.loader.exec_module(t)

base_figee, p = t.base_figee, t.p  # les fixtures du projet


def mentions(lu: dict[str, Any]) -> list[str]:
    return [m["code"] for v in lu["vignettes"] for m in v["mentions"]]


# --- Filtres omis à la modification -----------------------------------------------------------------


def test_une_modification_qui_ne_parle_pas_des_filtres_les_garde(p: Any) -> None:
    # Bug attrapé : l'agent corrige une vignette sans renvoyer `filtres` : la barre de filtres disparaît,
    # avec la période de départ, alors qu'il annonce trois filtres.
    depart = {**t.PERIODE, "defaut": "12_mois"}
    tableau = p.creer(t.une_vignette("par-ville", "CA par ville", [t.VILLE, depart]))
    avant = tableau._lire()["filtres"]
    garder = t.onglet("Vue d'ensemble", tableau.garder("CA par ville", titre="Ventes par ville"))
    voulue = {"titre": "Suivi", "onglets": [garder]}

    tableau.modifier(voulue)

    apres = tableau._lire()
    assert apres["filtres"] == avant
    assert t.filtre(apres, "Période")["periode"] == "12_mois"

    # Une liste vide, elle, les retire : « enlève les filtres ».
    tableau.modifier({**voulue, "filtres": []})
    assert tableau._lire()["filtres"] == []


def test_un_filtre_garde_mais_casse_ne_bloque_pas_une_modification(p: Any) -> None:
    # Bug attrapé : la colonne du filtre a disparu ; « ajoute un onglet » est refusé à cause d'elle, sans
    # que l'appel en parle.
    tableau = p.creer(t.une_vignette("par-mois", "CA par mois", [t.VILLE, t.PERIODE]))
    sans_ville = [[jour, produit, montant] for jour, _, produit, montant in t.LIGNES]
    p.deposer("ventes", ("jour", "produit", "montant"), sans_ville)
    p.interroger("par-mois", t.ANALYSES["par-mois"])

    onglets = [
        t.onglet("Vue d'ensemble", tableau.garder("CA par mois")),
        t.onglet("Encore", t.vignette("par-mois", "Le même")),
    ]
    tableau.modifier({"titre": "Suivi", "onglets": onglets}, analyses_du_fil=["par-mois"])

    lu = tableau._lire()
    assert [o["titre"] for o in lu["onglets"]] == ["Vue d'ensemble", "Encore"]
    assert [f["actif"] for f in lu["filtres"]] == [False, True]


# --- Mots des trames pris pour des formes -------------------------------------------------------------


@pytest.mark.parametrize("mot", ["chiffre", "Comparaison"])
def test_un_role_de_trame_donne_comme_forme_laisse_le_moteur_choisir(p: Any, mot: str) -> None:
    # Bug attrapé : la trame dit « chiffre : panier moyen », l'agent envoie `forme: "chiffre"`, et chaque
    # chiffre porte « La forme demandée n'est pas possible ». Un rôle n'est pas une forme.
    sans, _ = p.composer(t.une_vignette("par-ville", "CA par ville") | {"titre": "Témoin"})
    voulue = t.demande(
        t.onglet("Vue d'ensemble", t.vignette("par-ville", "CA par ville", forme=mot))
    )

    resultat, reference = p.composer(voulue)

    lu = p.moteur.lire(p.racine, p.id, reference["tableau"])["tableau_de_bord"]
    assert mentions(lu) == []
    remarques = [li for li in resultat.texte.splitlines() if li.startswith("v1 : ")]
    assert remarques == [li for li in sans.texte.splitlines() if li.startswith("v1 : ")]


def test_le_role_detail_donne_un_tableau(p: Any) -> None:
    # Bug attrapé : « detail : par ville » dessiné en barres, comme le graphique d'à côté.
    voulue = t.demande(
        t.onglet("Vue d'ensemble", t.vignette("par-ville", "CA par ville", forme="detail"))
    )
    (vignette,) = p.creer(voulue)._lire()["vignettes"]
    assert vignette["graphique"]["composition"] == "tableau"


def test_une_forme_inventee_se_dit_a_l_agent_pas_a_l_ecran(p: Any) -> None:
    # Bug attrapé : « donut3d » reste dans la définition, et l'écran répète pour toujours qu'elle n'est
    # « pas possible avec ces données », alors qu'elle n'existe pas.
    resultat, reference = p.composer(
        t.demande(t.onglet("Vue", t.vignette("par-ville", "CA par ville", forme="donut3d")))
    )

    assert [li for li in resultat.texte.splitlines() if "donut3d" in li] != []
    assert mentions(p.moteur.lire(p.racine, p.id, reference["tableau"])["tableau_de_bord"]) == []


# --- Demande de correction ------------------------------------------------------------------------------


def test_la_demande_de_correction_nomme_la_colonne_apparue_et_les_autres_vignettes_cassees(
    p: Any,
) -> None:
    # Bug attrapé : `categorie` renommée `famille` ; l'agent, qui ne le sait pas, se rabat sur
    # `sous_categorie`, dit que c'est la même, et laisse cassée une vignette d'un autre onglet.
    voulue = t.demande(
        t.onglet(
            "Vue d'ensemble",
            t.vignette("par-produit", "CA par produit"),
            t.vignette("par-ville", "CA par ville"),
        ),
        t.onglet("Détail", t.vignette("podium", "Les 3 premiers produits")),
    )
    tableau = p.creer(voulue)
    renommees = ["gamme" if c == "produit" else c for c in t.VENTES] + ["secret"]
    p.deposer("ventes", renommees, [(*ligne, "xx") for ligne in t.LIGNES])
    p.marquer("ventes", "secret")

    lues = t.vignettes(tableau._lire())

    demande = lues["CA par produit"]["erreur"]["demande"]
    absents = [n for n in ("ventes.gamme", "Les 3 premiers produits") if n not in demande]
    assert absents == []
    assert "CA par ville" not in demande and "secret" not in demande
    assert lues["CA par ville"]["etat"] == "pret"
    # À l'écran, la vignette ne dit que ce qui lui arrive.
    assert "gamme" not in lues["CA par produit"]["erreur"]["texte"]


# --- Ce que lit l'agent----------------------------------------------------------------------------------


def test_la_reponse_de_l_outil_ne_demande_pas_de_citer_les_ids(p: Any) -> None:
    # Bug attrapé : « Pour le modifier, cite ces ids » : l'agent dit à l'utilisateur « v22 » et « v23 »,
    # que l'écran ne montre nulle part.
    resultat, _ = p.composer(t.une_vignette("par-ville", "CA par ville"))
    assert "ne les montre pas à l'utilisateur" in resultat.texte
    assert "cite ces ids" not in resultat.texte


# --- Mois --------------------------------------------------------------------------------------------------


def categories(vignette: dict[str, Any]) -> list[str]:
    return vignette["graphique"]["donnees"]["categories"]


def test_un_mois_tronque_se_lit_comme_un_mois(p: Any) -> None:
    # Bug attrapé : `date_trunc('month', …)` rend un premier du mois ; l'axe de chaque courbe mensuelle
    # écrit « 1 déc. 2025 ». Les données copiées en CSV, elles, restent telles que la requête les rend.
    sql = "SELECT date_trunc('month', jour) AS mois, sum(montant) AS ca FROM ventes GROUP BY 1 ORDER BY 1"
    p.interroger("tronque", sql)
    tableau = p.creer(t.une_vignette("tronque", "CA par mois"), analyses_du_fil=["tronque"])

    (vignette,) = tableau._lire()["vignettes"]

    lus = categories(vignette)
    assert lus[0] == "2024-01" and all(len(c) == 7 for c in lus)
    assert vignette["lignes"][0][0] == "2024-01-01"


@pytest.mark.parametrize("pas", ["quarter", "year", "week"], ids=["trimestre", "annee", "semaine"])
def test_un_autre_pas_de_temps_n_est_pas_pris_pour_des_mois(p: Any, pas: str) -> None:
    # Bug attrapé : des trimestres lus comme des mois : le moteur ajoute les mois « manquants », et la
    # courbe devient des points isolés.
    sql = f"SELECT date_trunc('{pas}', jour) AS debut, sum(montant) AS ca FROM ventes GROUP BY 1 ORDER BY 1"
    p.interroger("pas", sql)
    tableau = p.creer(t.une_vignette("pas", "CA"), analyses_du_fil=["pas"])

    (vignette,) = tableau._lire()["vignettes"]

    assert categories(vignette) == [ligne[0] for ligne in vignette["lignes"]]


def test_un_premier_du_mois_sensible_reste_masque(p: Any) -> None:
    # Bug attrapé : le jour retiré avant le masquage : « 1961-03 » n'est plus égal à la date de naissance
    # « 1961-03-01 », et sort en clair.
    dates = ["1961-03-01", "1961-04-01", "1961-05-01"]
    p.deposer("clients", ("nom", "naissance"), list(zip("abc", dates, strict=True)))
    p.deposer("cartes", ("ouverte_le", "points"), [(d, 10) for d in dates])
    p.interroger(
        "cartes", "SELECT ouverte_le, sum(points) AS points FROM cartes GROUP BY 1 ORDER BY 1"
    )
    tableau = p.creer(t.une_vignette("cartes", "Points"), analyses_du_fil=["cartes"])
    p.marquer("clients", "naissance")
    p.marquer("cartes")

    assert t.fuites(tableau._lire(), ["1961-03", "1961-04", "1961-05"]) == []
