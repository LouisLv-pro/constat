"""Spec 112, constats de la relecture : dates sans fin, bornes et moyennes qui montrent une valeur
sensible, structure coupée dans la queue du tour, vignette gardée dont la forme ou les mesures changent,
deux appels sur le même tableau. Ni réseau ni clé.

Le projet et les aides sont ceux de `test_spec_112_moteur.py`, chargés par chemin (mode importlib).
"""

import importlib.util
import json
import re
import sys
from datetime import date
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from constat import config, middleware, requetes
from constat.graph import build_agent

_CHEMIN = Path(__file__).with_name("test_spec_112_moteur.py")
_spec = importlib.util.spec_from_file_location("t112_aides_relecture", _CHEMIN)
assert _spec is not None and _spec.loader is not None
t: ModuleType = importlib.util.module_from_spec(_spec)
sys.modules["t112_aides_relecture"] = t
_spec.loader.exec_module(t)

base_figee, p = t.base_figee, t.p  # les fixtures du projet

MASQUE = requetes.MASQUE


def ecrite(projet: Any, tableau: Any, version: int) -> dict[str, Any]:
    """La première vignette d'une version, telle que la définition la garde."""
    definition = json.loads(projet.versions_ecrites()[f"{tableau.id}/v{version}.json"])
    return definition["onglets"][0]["vignettes"][0]


# --- Périodes --------------------------------------------------------------------------------------


@pytest.mark.parametrize("sans_fin", ["9999-12-31", "9999-01-01", "2999-12-31", "0001-01-01"])
def test_une_date_sans_fin_ne_casse_rien_et_ne_fait_pas_le_dernier_mois(
    p: Any, sans_fin: str
) -> None:
    # Bug attrapé : « pas de fin » écrit 9999-12-31 : le mois suivant n'existe pas, `ValueError` rend tout
    # le tableau illisible, même avec « tout ». Ou le « dernier mois » est décembre 9999, donc vide.
    lignes = [("2025-10-05", 100), ("2025-11-17", 40), (sans_fin, 7)]
    p.deposer("abonnements", ("echeance", "montant"), lignes)
    p.interroger("engage", "SELECT sum(montant) AS total FROM abonnements")
    echeance = {"libelle": "Échéance", "colonnes": ["abonnements.echeance"]}
    voulue = t.une_vignette("engage", "Montant engagé", [echeance])
    tableau = p.creer(voulue, analyses_du_fil=["engage"])

    lus = {choix: tableau.lire({"Échéance": choix}) for choix in ("tout", "dernier_mois", "annee")}

    # « Tout » garde la ligne sans fin ; une période, non.
    assert {choix: lu["vignettes"][0]["lignes"] for choix, lu in lus.items()} == {
        "tout": [["147"]],
        "dernier_mois": [["40"]],
        "annee": [["140"]],
    }
    lu = t.filtre(lus["dernier_mois"], "Échéance")
    assert (lu["debut"], lu["fin"]) == ("2025-11-01", "2025-11-17")
    assert lu["bornes"] == {"debut": "2025-10-05", "fin": "2025-11-17"}

    # Une colonne qui n'a que cela ne désactive que son filtre.
    p.deposer("abonnements", ("echeance", "montant"), [(sans_fin, 7)])
    lu = tableau.lire({"Échéance": "12_mois"})
    assert t.filtre(lu, "Échéance")["actif"] is False
    assert lu["vignettes"][0]["lignes"] == [["7"]]


NAISSANCES = ("1961-03-07", "1974-08-21", "1988-11-30")


@pytest.mark.parametrize("cas", ["jour", "heure", "heure-retiree", "illisible"])
@pytest.mark.parametrize("choix", ["tout", "12_mois", ("1970-01-01", "1980-01-01")])
def test_les_bornes_d_une_periode_ne_montrent_pas_une_date_sensible(
    p: Any, cas: str, choix: Any
) -> None:
    # Bug attrapé : `ouverte_le` recopie la date de naissance sans être marquée : la première et la
    # dernière sortent en clair, comme bornes du filtre. Ou l'heure coupée de la date, qui échappe à
    # l'égalité ; ou des valeurs sensibles illisibles, donc inconnues, et des bornes montrées quand même.
    dates = [f"{d} 06:41:00" if cas.startswith("heure") else d for d in NAISSANCES]
    recopiees = NAISSANCES if cas == "heure-retiree" else dates
    p.deposer("clients", ("nom", "naissance"), list(zip("abc", dates, strict=True)))
    p.deposer("cartes", ("ouverte_le", "points"), [(d, 10) for d in recopiees])
    p.marquer("clients")
    p.marquer("cartes")
    p.interroger("points", "SELECT sum(points) AS points FROM cartes")
    ouverture = {"libelle": "Ouverture", "colonnes": ["cartes.ouverte_le"]}
    voulue = t.une_vignette("points", "Points", [ouverture])
    tableau = p.creer(voulue, analyses_du_fil=["points"])
    (avant,) = tableau.lire({"Ouverture": choix})["filtres"]
    assert avant["bornes"] == {"debut": NAISSANCES[0], "fin": NAISSANCES[-1]}

    p.marquer("clients", "naissance")
    if cas == "illisible":
        (p.dossier / "sources" / "clients.csv").unlink()

    lu = tableau.lire({"Ouverture": choix})
    assert t.fuites(lu, NAISSANCES) == []
    (filtre,) = lu["filtres"]  # source illisible : son libellé est masqué aussi
    assert (filtre["actif"], filtre["bornes"], filtre["debut"]) == (False, None, None)
    assert "sensible" in filtre["raison"]
    if cas != "illisible":
        assert lu["vignettes"][0]["lignes"] == [["30"]]


# --- Moyenne arrondie sous un filtre ---------------------------------------------------------------

SALAIRES = [
    (ville, service, 48213.4 + 1000 * i + 137 * j)
    for i, ville in enumerate(("Brest", "Lyon", "Nice"))
    for j, service in enumerate(("Direction", "Vente", "Vente"))
]


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT ville, round(avg(salaire)) AS moyen FROM employes GROUP BY 1 ORDER BY 1",
        "WITH m AS (SELECT ville, avg(salaire) AS s FROM employes GROUP BY 1) "
        "SELECT ville, round(s) AS moyen FROM m ORDER BY 1",
    ],
    ids=["direct", "with"],
)
def test_une_moyenne_arrondie_sous_un_filtre_ne_montre_pas_le_salaire_d_une_personne(
    p: Any, sql: str
) -> None:
    # Bug attrapé : un seul directeur par ville : filtrée sur Direction, la moyenne arrondie est son
    # salaire à un euro près, et l'égalité ne la reconnaît pas. Ou les moyennes de tout le monde masquées
    # aussi, sans filtre ou dans une vignette que le filtre ne touche pas.
    p.deposer("employes", ("ville", "service", "salaire"), SALAIRES)
    p.marquer("employes")
    p.interroger("moyen", sql)
    p.interroger("effectif", "SELECT ville, count(*) AS n FROM employes GROUP BY 1 ORDER BY 1")
    voulue = t.demande(
        t.onglet(
            "Équipe",
            t.vignette("moyen", "Salaire moyen", forme="barres"),
            t.vignette("moyen", "Référence", hors_filtres=["Service"]),
            t.vignette("effectif", "Effectif"),
        ),
        filtres=[{"libelle": "Service", "colonnes": ["employes.service"]}],
    )
    tableau = p.creer(voulue, analyses_du_fil=["moyen", "effectif"])
    libres = {nom: v["lignes"] for nom, v in t.vignettes(tableau.lire()).items()}
    directeurs = [str(round(s)) for _, service, s in SALAIRES if service == "Direction"]
    filtre = {"Service": ["Direction"]}
    moyennes = t.vignettes(tableau.lire(filtre))["Salaire moyen"]["lignes"]
    assert [ligne[1] for ligne in moyennes] == directeurs

    p.marquer("employes", "salaire")

    lu = tableau.lire(filtre)
    assert t.fuites(lu, directeurs) == []
    lues = t.vignettes(lu)
    assert (lues["Salaire moyen"]["etat"], lues["Salaire moyen"]["lignes"]) == (
        "pret",
        [[MASQUE, MASQUE]] * 3,
    )
    assert [m["code"] for m in lues["Salaire moyen"]["mentions"]] == ["masquee"]
    assert lues["Référence"]["lignes"] == libres["Référence"]
    assert [m["code"] for m in lues["Référence"]["mentions"]] == ["exclue"]
    assert lues["Effectif"]["lignes"] == [["Brest", "1"], ["Lyon", "1"], ["Nice", "1"]]
    assert lues["Effectif"]["mentions"] == []
    sans_filtre = t.vignettes(tableau.lire())
    assert {nom: v["lignes"] for nom, v in sans_filtre.items()} == libres
    assert [m for v in sans_filtre.values() for m in v["mentions"]] == []


# --- Queue du tour -----------------------------------------------------------------------------------


def test_un_grand_tableau_ouvert_garde_ses_filtres_et_ses_onglets_entiers_dans_la_queue(
    p: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Bug attrapé : la ligne du filtre, la plus longue, coupée la première : le modèle renvoie ce qu'il
    # lit, et le filtre perd la colonne des objectifs ou sa période de départ. Ou les trames gardées au
    # prix de la structure.
    long = "de tous les magasins du réseau, franchises et succursales comprises, hors boutique en ligne"
    onglets = [
        t.onglet(
            f"Onglet {nom} {long}",
            *(t.vignette("par-ville", f"CA {rang} {long}") for rang in "abcdefghijkl"),
        )
        for nom in "ABCD"
    ]
    filtres = [
        {"libelle": f"Ville {long}", "colonnes": t.VILLE["colonnes"]},
        {"libelle": f"Période {long}", "colonnes": ["ventes.jour"], "defaut": "12_mois"},
    ]
    ouvert = p.creer(t.demande(*onglets, filtres=filtres))
    p.creer(t.demande(t.ENSEMBLE, titre="Autre tableau"))
    entieres = p.moteur.structure(p.racine, p.id, ouvert.id).splitlines()
    fixes = [li for li in entieres if not li.startswith("  ")]
    assert len(fixes) == 1 + 2 + 4

    gardes = []
    for plafond in range(4500, 0, -500):
        monkeypatch.setattr(config, "MAX_TABLEAUX_CARACTERES", plafond)
        queue = middleware.queue_du_tour(
            p.racine,
            p.id,
            "Ajoute un onglet au tableau de bord.",
            [],
            date(2026, 12, 26),
            tableau_ouvert=ouvert.id,
        )
        assert [li for li in fixes if li not in queue.splitlines()] == [], plafond
        ids = re.findall(r"^  - (v\d+) « CA [a-l]", queue, re.MULTILINE)
        assert ids == [f"v{n}" for n in range(1, 49)], plafond
        gardes.append((middleware.INTITULE_TRAMES in queue, "Autre tableau" in queue))

    # Les titres se coupent d'abord, puis les trames partent, puis les autres tableaux.
    assert list(dict.fromkeys(gardes)) == [(True, True), (False, True), (False, False)]


# --- Vignette gardée ---------------------------------------------------------------------------------


@pytest.mark.parametrize("forme", ["chiffre_cle", "forme-inventee"])
def test_une_forme_impossible_sur_une_vignette_gardee_laisse_sa_place_et_se_dit(
    p: Any, forme: str
) -> None:
    # Bug attrapé : « mets-la en chiffre » sur vingt-trois mois : la place devient celle d'un chiffre, une
    # ligne de haut, et le graphique qui remplace la forme s'y écrase. Rien ne le dit à l'agent.
    nouvelle, _ = p.composer(t.une_vignette("par-mois", "CA par mois") | {"titre": "Neuf"})
    tableau = p.creer(t.une_vignette("par-mois", "CA par mois"))
    avant = tableau.lire()["vignettes"][0]["place"]
    demandee, _ = p.composer(
        t.demande(
            t.onglet("Vue d'ensemble", t.vignette("par-mois", "CA", forme=forme)), titre="Témoin"
        )
    )
    (remarque,) = [li for li in demandee.texte.splitlines() if li.startswith("v1 : ")]
    assert remarque not in nouvelle.texte

    voulue = t.demande(t.onglet("Vue d'ensemble", tableau.garder("CA par mois", forme=forme)))
    resultat, _ = p.composer({**voulue, "tableau": tableau.id})

    assert remarque in resultat.texte.splitlines()
    assert tableau.lire()["vignettes"][0]["place"] == avant
    assert ecrite(p, tableau, 2)["role"] == ecrite(p, tableau, 1)["role"]

    # Une forme possible, elle, donne son rôle.
    voulue = t.demande(t.onglet("Vue d'ensemble", tableau.garder("CA par mois", forme="tableau")))
    tableau.modifier(voulue)
    assert ecrite(p, tableau, 3)["role"] == "detail"


def test_des_mesures_inconnues_sur_une_vignette_gardee_sont_refusees(p: Any) -> None:
    # Bug attrapé : une version de plus et « Tableau de bord écrit », alors que rien ne change à l'écran :
    # l'agent annonce une réussite.
    tableau = p.creer(t.une_vignette("deux-mesures", "Commandes par ville"))

    garder = tableau.garder("Commandes par ville", mesures=["commandes", "marge"])
    texte = p.refuser({**t.demande(t.onglet("Vue d'ensemble", garder)), "tableau": tableau.id})

    assert "v1" in texte
    assert "mesures" in texte
    assert [v["version"] for v in tableau.versions()] == [1]


def test_changer_la_forme_d_une_vignette_qui_ne_se_calcule_plus_garde_son_role_et_le_dit(
    p: Any,
) -> None:
    # Bug attrapé : la requête en échec arrête toute la modification, ou la forme est dite impossible
    # alors que personne n'a pu le vérifier.
    tableau = p.creer(t.une_vignette("par-ville", "CA par ville"))
    p.deposer("ventes", ["recette" if c == "montant" else c for c in t.VENTES], t.LIGNES)

    garder = tableau.garder("CA par ville", forme="chiffre_cle")
    resultat, _ = p.composer(
        {**t.demande(t.onglet("Vue d'ensemble", garder)), "tableau": tableau.id}
    )

    assert resultat.ok, resultat.texte
    (remarque,) = [li for li in resultat.texte.splitlines() if li.startswith("v1 : ")]
    assert "montant" in remarque
    assert "pas possible" not in remarque
    assert ecrite(p, tableau, 2)["role"] == ecrite(p, tableau, 1)["role"]


# --- Deux appels dans un message ---------------------------------------------------------------------


def test_deux_appels_sur_le_meme_tableau_dans_un_message_sont_refuses_tous_les_deux(
    p: Any, faux_modele: Any
) -> None:
    # Bug attrapé : chaque appel porte la structure entière, telle qu'elle était avant le message : le
    # second efface l'onglet que le premier vient d'ajouter, et les deux annoncent une réussite.
    tableau = p.creer(t.une_vignette("par-ville", "CA par ville"))
    autre = p.creer(t.une_vignette("par-mois", "CA par mois"))
    avant = p.definitions()
    garder = t.onglet("Vue d'ensemble", {"vignette": "v1"})

    def appel(identifiant: str, analyse: str, vise: str) -> Any:
        onglets = [garder, t.onglet("Ajout", t.vignette(analyse, "Ajout"))]
        args = {"titre": "Ventes", "onglets": onglets, "tableau": vise}
        args["filtres"] = [t.VILLE, t.PERIODE]
        nom = "composer_tableau_de_bord"
        return {"name": nom, "args": args, "id": identifiant, "type": "tool_call"}

    def mener(*appels: Any) -> dict[str, ToolMessage]:
        modele = faux_modele(AIMessage(content="", tool_calls=list(appels)), "Voici.")
        etat = build_agent(modele, racine=p.racine).invoke(
            {
                "messages": [HumanMessage(content="Ajoute deux onglets.")],
                "projet": p.id,
                "analyses_du_fil": list(t.ANALYSES),
            }
        )
        return {m.tool_call_id: m for m in etat["messages"] if isinstance(m, ToolMessage)}

    retours = mener(
        appel("a", "par-produit", tableau.id),
        appel("b", "stock", tableau.id),
        appel("c", "stock", autre.id),
    )

    assert {i: m.status for i, m in retours.items()} == {
        "a": "error",
        "b": "error",
        "c": "success",
    }
    assert all("un seul appel" in str(retours[i].content) for i in "ab")
    assert set(p.definitions()) - set(avant) == {f"{autre.id}/v2.json"}

    # Le même appel, seul dans le message suivant, passe.
    assert mener(appel("d", "par-produit", tableau.id))["d"].status == "success"
