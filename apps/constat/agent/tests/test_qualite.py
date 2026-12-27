"""Qualité déclarée et dérive au dépôt (spec 27), sans modèle.

Compte rendu d'un dépôt : `projets.ajouter_source` rend le profil et, en plus, une clé
`compte_rendu` que `profil.json` ne porte pas :

    "compte_rendu": {
        "derive":  {"etat": "faite", "constats": [{type, colonne, avant, apres, detail}, ...]},
        "qualite": {"etat": "faite", "resultats": [{id, etat, constate}, ...],
                    "retires": [{id, type, raison}, ...]},
    }

Fichiers : `sources/<table>.qualite.json` (`{controle_le, empreinte, resultats}`) et
`sources/<table>.depots.json` (le journal). L'horloge de `fraicheur` (`qualite.aujourd_hui`) est
figée au 2026-11-14 pour tout le fichier ; celle de la durée du dépôt (`projets.chrono`) est
remplacée par les tests du délai.

En fin de fichier, des tests que la couverture rattache à ce module : redépôt d'une source et
contrat (clé, `cle_unique`, champs gardés, relations, specs 22, 25, 39, 08).
"""

import csv
import io
import json
import re
from collections.abc import Callable, Mapping, Sequence
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from constat import (
    automatisations,
    config,
    contrats,
    projets,
    qualite,
    relations,
    requetes,
    supports,
)
from constat import middleware as mw
from constat.graphe_projet import build_graphe_projet
from constat.middleware import contexte_projet
from constat.projets import ErreurProjet

AUJOURD_HUI = date(2026, 11, 14)


# --- Outils communs -----------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def horloge(monkeypatch: pytest.MonkeyPatch) -> None:
    """L'horloge de `fraicheur` est le 2026-11-14."""
    monkeypatch.setattr(qualite, "aujourd_hui", lambda: AUJOURD_HUI)


@pytest.fixture
def racine(tmp_path: Path) -> Path:
    return tmp_path / "donnees"


def csv_de(entete: Sequence[str], lignes: Sequence[Sequence[Any]]) -> bytes:
    f = io.StringIO()
    ecrivain = csv.writer(f)
    ecrivain.writerow(entete)
    ecrivain.writerows(lignes)
    return f.getvalue().encode("utf-8")


def deposer(
    racine: Path, id_projet: str, table: str, entete: Sequence[str], lignes: Sequence[Sequence[Any]]
) -> dict:
    return projets.ajouter_source(racine, id_projet, f"{table}.csv", csv_de(entete, lignes))


def dossier(racine: Path, id_projet: str) -> Path:
    return racine / "projets" / id_projet


def sources_de(racine: Path, id_projet: str) -> Path:
    return dossier(racine, id_projet) / "sources"


def profil_ecrit(racine: Path, id_projet: str, table: str) -> dict:
    chemin = sources_de(racine, id_projet) / f"{table}.profil.json"
    return json.loads(chemin.read_text(encoding="utf-8"))


def instantane(chemin: Path) -> dict[str, bytes]:
    return {
        str(p.relative_to(chemin)): p.read_bytes() for p in sorted(chemin.rglob("*")) if p.is_file()
    }


def creer(racine: Path, nom: str = "Qualite") -> str:
    return projets.creer_projet(racine, nom)["id"]


def reussite(sortie: dict) -> Any:
    assert sortie["ok"] is True, sortie
    return sortie["resultat"]


def declarer(racine: Path, id_projet: str, table: str, *tests: dict) -> list[dict]:
    """Remplace les tests du contrat ; rend les tests relus (avec leurs ids)."""
    contrat = contrats.lire_contrat(racine, id_projet, table)
    contrat["tests"] = [dict(t) for t in tests]
    contrats.definir_contrat(racine, id_projet, table, contrat)
    return contrats.lire_contrat(racine, id_projet, table)["tests"]


def controle(racine: Path, id_projet: str, table: str) -> dict:
    relu = qualite.lire_controle(dossier(racine, id_projet), table)
    assert isinstance(relu, dict), relu
    return relu


def resultats_par_id(racine: Path, id_projet: str, table: str) -> dict:
    return {r["id"]: r for r in controle(racine, id_projet, table)["resultats"]}


def bloquant(**test: Any) -> dict:
    return {"severite": "bloquant", **test}


def avertissement(**test: Any) -> dict:
    return {"severite": "avertissement", **test}


def mot(nombre: int) -> str:
    """Le nombre comme un mot entier (le texte ne coupe pas 3 dans 13)."""
    return rf"\b{nombre}\b"


def compte(depot: dict) -> dict:
    return depot["compte_rendu"]


def constats(depot: dict) -> list[dict]:
    derive = compte(depot)["derive"]
    assert derive["etat"] == "faite", derive
    return derive["constats"]


def types_de(depot: dict) -> list[str]:
    return [c["type"] for c in constats(depot)]


def du_type(depot: dict, type_: str) -> list[dict]:
    return [c for c in constats(depot) if c["type"] == type_]


def colonnes_du_type(depot: dict, type_: str) -> list[str]:
    return [c["colonne"] for c in du_type(depot, type_)]


def resultats_du_depot(depot: dict) -> dict:
    qualite_depot = compte(depot)["qualite"]
    assert qualite_depot["etat"] == "faite", qualite_depot
    return {r["id"]: r for r in qualite_depot["resultats"]}


def jour(i: int) -> str:
    return (date(2026, 1, 1) + timedelta(days=i)).isoformat()


ENTETE_BASE = ("ville", "ca", "jour")


def base(
    n: int = 20,
    ville: Callable[[int], Any] = lambda i: ("Paris", "Lyon")[i % 2],
    ca: Callable[[int], Any] = lambda i: 10 + i,
    jours: Callable[[int], Any] = jour,
) -> list[tuple[Any, ...]]:
    return [(ville(i), ca(i), jours(i)) for i in range(n)]


Version = tuple[Sequence[str], Sequence[Sequence[Any]]]


def successifs(racine: Path, *versions: Version) -> list[dict]:
    """Dépose chaque version de `ventes` l'une après l'autre ; rend les résultats des dépôts."""
    id_projet = creer(racine)
    return [deposer(racine, id_projet, "ventes", entete, lignes) for entete, lignes in versions]


def premier_puis_second(
    racine: Path,
    avant: Sequence[Sequence[Any]],
    apres: Sequence[Sequence[Any]],
    entete: Sequence[str] = ENTETE_BASE,
) -> dict:
    """Dépose `avant`, puis `apres` (même table `ventes`) ; rend le résultat du second dépôt."""
    return successifs(racine, (entete, avant), (entete, apres))[-1]


def col(contrat: dict, nom: str) -> dict:
    return next(c for c in contrat["colonnes"] if c["nom"] == nom)


class Chrono:
    """Horloge de durée : `avant_saut` lectures à 0, puis `saut` secondes (le temps réel ne compte
    pas, donc le test ne dépend pas de la vitesse de la machine)."""

    def __init__(self, saut: float, avant_saut: int = 1) -> None:
        self.saut, self.avant_saut, self.lectures = saut, avant_saut, 0

    def __call__(self) -> float:
        self.lectures += 1
        return 0.0 if self.lectures <= self.avant_saut else self.saut


# --- Chaque type de test : réussit sur un fichier sain, échoue sur un fichier fautif -------------

ENTETE_SAIN = ("id", "ville", "a", "b", "ca", "grand", "jour", "commune", "maj")
LIGNES_SAINES = [
    (1, "Paris", 1, "x", 0, 5, "2026-01-01", "Paris", "2026-09-01"),
    (2, "Paris", 1, "y", 100, 9000, "2026-06-15", "", "2026-09-30"),
    (3, "Lyon", 2, "x", 50, 10, "2026-12-31", "L'Haÿ-les-Roses", "2026-09-01"),
    (4, "Lyon", 2, "y", None, 20, "2026-03-01", "Paris", "2026-09-15"),
]
# Un test par type ou variante ; les bornes sont incluses (« toutes les valeurs dans la plage »).
TESTS_SAINS = [
    bloquant(type="non_nul", colonne="ville"),
    bloquant(type="unique", colonnes=["id"]),  # `ville` a des doublons, `id` non
    bloquant(type="unique", colonnes=["a", "b"]),  # chaque colonne seule a des doublons
    bloquant(type="plage", colonne="ca", min=0, max=100),  # bornes atteintes, vide ignoré
    bloquant(type="plage", colonne="grand", min=5),  # un seul bord
    bloquant(type="plage", colonne="jour", min="2026-01-01", max="2026-12-31"),
    bloquant(type="valeurs_admises", colonne="commune", valeurs=["Paris", "L'Haÿ-les-Roses"]),
    bloquant(type="lignes_min", minimum=4),  # exactement atteint
    bloquant(type="fraicheur", colonne="maj", jours=45),  # 2026-09-30 : 45 jours avant le 14/11
]


def test_chaque_type_de_test_reussit_sur_un_fichier_sain_et_le_controle_s_ecrit_comme_la_spec(
    racine, monkeypatch
):
    # Bug attrapé : un type trop sévère (borne exclue, vide compté, apostrophe qui casse le SQL,
    # limite de fraîcheur exclue) fait échouer un fichier sain ; `qualite.json` sans `empreinte`,
    # `controle_le` qui n'est pas une date-heure, ou des clés en plus ; l'horloge du système lue
    # au lieu de `aujourd_hui` (avancer l'horloge d'un jour fait passer 45 à 46 jours).
    id_projet = creer(racine)
    deposer(racine, id_projet, "ventes", ENTETE_SAIN, LIGNES_SAINES)
    declares = declarer(racine, id_projet, "ventes", *TESTS_SAINS)

    qualite.controler(racine, id_projet, "ventes")

    ecrit = json.loads((sources_de(racine, id_projet) / "ventes.qualite.json").read_text("utf-8"))
    assert set(ecrit) == {"controle_le", "empreinte", "resultats"}
    assert ecrit["empreinte"] == profil_ecrit(racine, id_projet, "ventes")["empreinte"]
    assert datetime.fromisoformat(ecrit["controle_le"])
    assert qualite.lire_controle(dossier(racine, id_projet), "ventes") == ecrit
    assert [r["id"] for r in ecrit["resultats"]] == [t["id"] for t in declares]
    for test, resultat in zip(TESTS_SAINS, ecrit["resultats"], strict=True):
        assert set(resultat) == {"id", "etat", "constate"}
        assert resultat["etat"] == "ok", (test, resultat)
        assert isinstance(resultat["constate"], str)

    monkeypatch.setattr(qualite, "aujourd_hui", lambda: AUJOURD_HUI + timedelta(days=1))
    qualite.controler(racine, id_projet, "ventes")

    fraicheur = resultats_par_id(racine, id_projet, "ventes")[declares[-1]["id"]]
    assert fraicheur["etat"] == "echec", fraicheur
    assert re.search(mot(46), fraicheur["constate"]), fraicheur


ENTETE_FAUTIF = ("id", "ville", "a", "b", "ca", "jour", "commune", "nom", "maj")
NOMS_HORS_LISTE = ["Alpha", "Bravo", "Cobalt", "Delta", "Eclair", "Fanal", "Gamma"]
COLONNES_FAUTIVES: dict[str, list[Any]] = {
    # trois combinaisons en double (1, 2, 3), chacune deux fois : 6 lignes concernées
    "id": [1, 1, 2, 2, 3, 3, 4, 5, 6],
    "ville": ["Paris", "", "", "Lyon", "", "Nice", "Pau", "Brest", "Lille"],  # 3 manquantes
    "a": [1, 1, 2, 3, 4, 5, 6, 7, 8],
    "b": ["x", "x", "y", "z", "w", "v", "u", "t", "s"],  # la paire (1, x) en double
    "ca": [5, 50, 150, 200, -1, 100, 0, 7, None],  # 3 hors de 0 à 100
    "jour": [
        "2025-12-31",
        "2027-01-01",
        *(f"2026-0{m}-01" for m in range(1, 8)),
    ],  # 2 hors de l'année 2026
    "commune": ["Paris", "Lyon", "Brest", "Pau", "Vannes", "Paris", "", "Lyon", "Paris"],
    "nom": ["Paris", *NOMS_HORS_LISTE, "Z" * 60],  # 8 hors liste, dont une de 60 caractères
    "maj": ["2026-09-01", "2026-09-30", *["2026-09-01"] * 7],
}
LIGNES_FAUTIVES = list(zip(*(COLONNES_FAUTIVES[c] for c in ENTETE_FAUTIF), strict=True))
# (test, motifs que `constate` doit porter, motifs qu'il ne doit pas porter), dans l'ordre du contrat
TESTS_FAUTIFS: list[tuple[dict, list[str], list[str]]] = [
    (bloquant(type="non_nul", colonne="ville"), [mot(3)], []),
    (bloquant(type="lignes_min", minimum=3), [], []),  # le seul qui passe
    (bloquant(type="unique", colonnes=["id"]), [mot(3)], [mot(6)]),
    (bloquant(type="unique", colonnes=["a", "b"]), [mot(1)], []),
    (bloquant(type="plage", colonne="ca", min=0, max=100), [mot(3)], []),
    (bloquant(type="plage", colonne="jour", min="2026-01-01", max="2026-12-31"), [mot(2)], []),
    (
        bloquant(type="valeurs_admises", colonne="commune", valeurs=["Paris", "Lyon"]),
        [mot(3), "Brest", "Pau", "Vannes"],
        [mot(4)],  # la valeur vide n'est pas comptée
    ),
    (bloquant(type="valeurs_admises", colonne="nom", valeurs=["Paris"]), [mot(8)], ["Z" * 41]),
    (avertissement(type="lignes_min", minimum=10), [mot(9), mot(10)], []),
    (bloquant(type="fraicheur", colonne="maj", jours=44), ["2026-09-30", mot(45)], []),
]


def test_chaque_type_de_test_echoue_sur_un_fichier_fautif_avec_le_compte_et_tous_tournent(racine):
    # Bug attrapé : un type qui ne détecte jamais rien, une phrase sans le compte, un compte faux
    # (lignes concernées au lieu de combinaisons, vide compté) ; `unique` sur plusieurs colonnes
    # qui teste chaque colonne seule ; toutes les valeurs hors liste citées, ou une valeur de 60
    # caractères citée en entier ; la boucle qui s'arrête au premier échec.
    id_projet = creer(racine)
    deposer(racine, id_projet, "ventes", ENTETE_FAUTIF, LIGNES_FAUTIVES)
    declares = declarer(racine, id_projet, "ventes", *(t for t, _, _ in TESTS_FAUTIFS))

    qualite.controler(racine, id_projet, "ventes")

    resultats = controle(racine, id_projet, "ventes")["resultats"]
    assert [r["id"] for r in resultats] == [t["id"] for t in declares]
    assert [r["etat"] for r in resultats] == ["echec", "ok", *["echec"] * 8]
    for (test, attendus, interdits), resultat in zip(TESTS_FAUTIFS, resultats, strict=True):
        for motif in attendus:
            assert re.search(motif, resultat["constate"]), (test, motif, resultat)
        for motif in interdits:
            assert not re.search(motif, resultat["constate"]), (test, motif, resultat)
    hors_liste = resultats[7]["constate"]
    cites = [nom for nom in (*NOMS_HORS_LISTE, "Z" * 40) if nom in hors_liste]
    assert len(cites) == 5, hors_liste


def test_un_test_impossible_a_l_etat_erreur_les_autres_tournent_et_le_depot_est_enregistre(
    racine,
):
    # Bug attrapé : une exception du premier test (une plage sur une colonne devenue texte)
    # interrompt le contrôle ou fait échouer tout le dépôt, ou le test est compté `ok`.
    id_projet = creer(racine)
    deposer(racine, id_projet, "ventes", ("id", "ca"), [(1, 10), (2, 20), (3, 30)])
    declares = declarer(
        racine,
        id_projet,
        "ventes",
        bloquant(type="plage", colonne="ca", min=0, max=100),
        bloquant(type="lignes_min", minimum=10),
        bloquant(type="lignes_min", minimum=2),
    )

    depot = deposer(racine, id_projet, "ventes", ("id", "ca"), [(1, "n/a"), (2, "n/a"), (3, "?")])

    assert depot["lignes"] == 3
    assert profil_ecrit(racine, id_projet, "ventes")["lignes"] == 3
    resultats = resultats_du_depot(depot)
    assert [resultats[t["id"]]["etat"] for t in declares] == ["erreur", "echec", "ok"]
    assert resultats[declares[0]["id"]]["constate"].strip()


def test_une_erreur_d_execution_sur_une_colonne_sensible_ne_cite_pas_la_valeur_en_cause(racine):
    # Bug attrapé : l'erreur de conversion de DuckDB (« Could not convert string
    # 'secret-salaire-xyz' to INT ») est recopiée telle quelle dans `constate`.
    id_projet = creer(racine)
    deposer(racine, id_projet, "employes", ("ref", "salaire"), [("r1", 7351982), ("r2", 8244110)])
    (declare,) = declarer(
        racine,
        id_projet,
        "employes",
        bloquant(type="plage", colonne="salaire", min=0, max=5_000_000),
    )

    depot = deposer(
        racine,
        id_projet,
        "employes",
        ("ref", "salaire"),
        [("r1", "secret-salaire-xyz"), ("r2", "autre-secret-abc")],
    )

    resultat = resultats_du_depot(depot)[declare["id"]]
    assert resultat["etat"] == "erreur", resultat
    assert resultat["constate"].strip()
    ecrit = json.dumps(compte(depot)) + (
        sources_de(racine, id_projet) / "employes.qualite.json"
    ).read_text(encoding="utf-8")
    for canari in ("secret-salaire-xyz", "autre-secret-abc"):
        assert canari not in ecrit


# --- Contrôle relancé : redépôt, contrat, délai ---------------------------------------------------


def test_un_redepot_relance_les_tests_et_s_enregistre_meme_quand_un_test_bloquant_echoue(racine):
    # Bug attrapé : le contrôle garde l'état du dépôt précédent (un fichier corrigé reste en
    # échec) ou l'empreinte d'un dépôt ancien ; le dépôt refusé ou annulé parce qu'un test
    # bloquant échoue ; l'échec visible seulement en relisant `qualite.json`.
    id_projet = creer(racine)
    deposer(racine, id_projet, "ventes", ("id", "ville"), [(1, "Paris"), (2, "Lyon")])
    unique, lignes_min = declarer(
        racine,
        id_projet,
        "ventes",
        bloquant(type="unique", colonnes=["id"]),
        bloquant(type="lignes_min", minimum=3),
    )
    assert resultats_par_id(racine, id_projet, "ventes")[lignes_min["id"]]["etat"] == "echec"

    depot = deposer(
        racine, id_projet, "ventes", ("id", "ville"), [(1, "Paris"), (1, "Lyon"), (2, "Nice")]
    )

    assert depot["lignes"] == 3
    assert profil_ecrit(racine, id_projet, "ventes")["empreinte"] == depot["empreinte"]
    assert "Nice" in (sources_de(racine, id_projet) / "ventes.csv").read_text(encoding="utf-8")
    resultat = resultats_du_depot(depot)[unique["id"]]
    assert resultat["etat"] == "echec"
    assert re.search(mot(1), resultat["constate"]), resultat
    relu = controle(racine, id_projet, "ventes")
    assert relu["empreinte"] == depot["empreinte"]
    assert {r["id"]: r for r in relu["resultats"]}[unique["id"]] == resultat
    assert {r["id"]: r["etat"] for r in relu["resultats"]}[lignes_min["id"]] == "ok"


def test_definir_contrat_relance_les_tests_seulement_quand_ils_changent(racine):
    # Bug attrapé : `definir_contrat` ne relance jamais le contrôle (l'état affiché est périmé),
    # ou le relance à chaque enregistrement (coût d'un clic sur un libellé).
    id_projet = creer(racine)
    deposer(racine, id_projet, "ventes", ("id", "ville"), [(1, "Paris"), (2, "Lyon")])
    chemin = sources_de(racine, id_projet) / "ventes.qualite.json"
    assert chemin.is_file()  # écrit par le dépôt
    chemin.unlink()

    contrat = contrats.lire_contrat(racine, id_projet, "ventes")
    contrat["colonnes"][0]["libelle"] = "Identifiant"
    contrats.definir_contrat(racine, id_projet, "ventes", contrat)
    assert not chemin.exists()

    (declare,) = declarer(racine, id_projet, "ventes", bloquant(type="lignes_min", minimum=5))
    assert resultats_par_id(racine, id_projet, "ventes")[declare["id"]]["etat"] == "echec"


def test_dans_le_delai_derive_et_tests_sont_faits_et_le_delai_se_lit_au_depot(racine, monkeypatch):
    # Bug attrapé : une étape marquée « non faite » alors que le délai n'est pas atteint (horloge
    # figée) ; 60 secondes écrites en dur (le réglage `DELAI_DEPOT_S` ne sert à rien).
    id_projet = creer(racine)
    deposer(racine, id_projet, "ventes", ("id", "ville"), [(1, "Paris")])
    monkeypatch.setattr(projets, "chrono", Chrono(saut=0.0))
    fige = deposer(racine, id_projet, "ventes", ("id", "ville"), [(1, "Paris"), (2, "Lyon")])
    monkeypatch.setattr(projets, "chrono", Chrono(saut=100.0))
    monkeypatch.setattr(config, "DELAI_DEPOT_S", 1000, raising=False)

    regle = deposer(racine, id_projet, "ventes", ("id", "ville"), [(1, "Paris"), (3, "Nice")])

    for depot in (fige, regle):
        assert compte(depot)["derive"]["etat"] == "faite"
        assert compte(depot)["qualite"]["etat"] == "faite"


def test_les_tests_non_faits_se_relancent_par_controler_qualite(racine, monkeypatch):
    # Bug attrapé : « non fait » sans issue : l'action propre de l'étape ne sait pas la refaire.
    id_projet = creer(racine)
    deposer(racine, id_projet, "ventes", ("id", "ville"), [(1, "Paris")])
    (declare,) = declarer(racine, id_projet, "ventes", bloquant(type="lignes_min", minimum=2))
    monkeypatch.setattr(projets, "chrono", Chrono(saut=1000.0))
    depot = deposer(racine, id_projet, "ventes", ("id", "ville"), [(1, "Paris"), (2, "Lyon")])
    assert compte(depot)["qualite"]["etat"] == "non_faite"
    monkeypatch.undo()
    graphe = build_graphe_projet(racine)

    sortie = reussite(
        graphe.invoke({"action": "controler_qualite", "projet": id_projet, "table": "ventes"})
    )

    relu = controle(racine, id_projet, "ventes")
    assert relu["empreinte"] == depot["empreinte"]
    assert {r["id"]: r["etat"] for r in relu["resultats"]} == {declare["id"]: "ok"}
    assert sortie["resultats"] == relu["resultats"]


# --- definir_contrat : refus, ids, plafond -------------------------------------------------------

DEPOT_REFUS = (("id", "ville", "ca", "jour"), [(1, "Paris", 10, "2026-01-01")])

REFUS: dict[str, dict] = {
    "type-inconnu": bloquant(type="mediane", colonne="ca"),
    "colonne-inconnue": bloquant(type="non_nul", colonne="magasin"),
    "colonne-inconnue-d-une-unicite": bloquant(type="unique", colonnes=["id", "magasin"]),
    "plage-sur-du-texte": bloquant(type="plage", colonne="ville", min=0, max=5),
    "plage-sans-borne": bloquant(type="plage", colonne="ca"),
    "unicite-de-quatre-colonnes": bloquant(type="unique", colonnes=["id", "ville", "ca", "jour"]),
    "unicite-sans-colonne": bloquant(type="unique", colonnes=[]),
    "valeurs-admises-vide": bloquant(type="valeurs_admises", colonne="ville", valeurs=[]),
    "valeurs-admises-de-51": bloquant(
        type="valeurs_admises", colonne="ville", valeurs=[f"v{i}" for i in range(51)]
    ),
    "fraicheur-sur-du-texte": bloquant(type="fraicheur", colonne="ville", jours=5),
    "severite-inconnue": {"type": "non_nul", "colonne": "ville", "severite": "critique"},
    "reference-vers-une-table-inconnue": bloquant(
        type="reference", relation={"de": "ventes.ville", "vers": "villes.nom"}
    ),
}


def test_definir_contrat_refuse_un_test_invalide_et_n_ecrit_rien(racine):
    # Bug attrapé : un test invalide est enregistré (et plante le contrôle de chaque dépôt), ou le
    # refus laisse un contrat à moitié écrit. Les deux bornes de l'unicité (0 et 4 colonnes) et
    # des valeurs admises (0 et 51 valeurs) sont refusées.
    id_projet = creer(racine)
    deposer(racine, id_projet, "ventes", *DEPOT_REFUS)
    avant = instantane(dossier(racine, id_projet))

    for nom, test in REFUS.items():
        contrat = contrats.lire_contrat(racine, id_projet, "ventes")
        contrat["tests"] = [test]
        with pytest.raises(ErreurProjet):
            contrats.definir_contrat(racine, id_projet, "ventes", contrat)
        assert instantane(dossier(racine, id_projet)) == avant, nom
        assert contrats.lire_contrat(racine, id_projet, "ventes")["tests"] == [], nom


def deux_tables(racine: Path, orphelins: Sequence[int] = ()) -> str:
    """`ventes(ville_id, ca)` et `villes(id, nom)` ; `orphelins` : ids de `ventes` absents de
    `villes`."""
    id_projet = creer(racine)
    villes = [(1, "Paris"), (2, "Lyon"), (3, "Nice"), (4, "Pau")]
    ventes = [(1, 10), (2, 20), (3, 30), (1, 40), (2, 50), (4, 60), *[(o, 5) for o in orphelins]]
    deposer(racine, id_projet, "villes", ("id", "nom"), villes)
    deposer(racine, id_projet, "ventes", ("ville_id", "ca"), ventes)
    return id_projet


RELATION = {"de": "ventes.ville_id", "vers": "villes.id"}


def relation(statut: str) -> dict:
    return {**RELATION, "cardinalite": "n-1", "statut": statut}


def test_definir_contrat_refuse_une_reference_sans_relation_confirmee(racine):
    # Bug attrapé : n'importe quelle paire de colonnes passe en `reference` (relation proposée ou
    # écartée comprise) : le test compare des colonnes que l'utilisateur n'a pas reliées.
    id_projet = deux_tables(racine)

    for statut in ("proposee", "ecartee"):
        relations.definir_relations(racine, id_projet, [relation(statut)])
        contrat = contrats.lire_contrat(racine, id_projet, "ventes")
        contrat["tests"] = [avertissement(type="reference", relation=RELATION)]
        avant = instantane(dossier(racine, id_projet))
        with pytest.raises(ErreurProjet):
            contrats.definir_contrat(racine, id_projet, "ventes", contrat)
        assert instantane(dossier(racine, id_projet)) == avant, statut


def test_definir_contrat_accepte_chaque_type_et_garde_les_ids_entiers_uniques_au_renvoi(racine):
    # Bug attrapé : un type valide refusé ; des ids absents, dupliqués ou non entiers ; les ids
    # renumérotés à chaque enregistrement (les résultats déjà lus désignent un autre test), ou un
    # id déjà pris redonné à un test nouveau.
    id_projet = deux_tables(racine)
    relations.definir_relations(racine, id_projet, [relation("confirmee")])

    tests = declarer(
        racine,
        id_projet,
        "ventes",
        bloquant(type="non_nul", colonne="ca"),
        bloquant(type="unique", colonnes=["ville_id", "ca"]),
        bloquant(type="plage", colonne="ca", min=0),
        bloquant(type="valeurs_admises", colonne="ville_id", valeurs=[1, 2, 3, 4]),
        bloquant(type="lignes_min", minimum=1),
        avertissement(type="reference", relation=RELATION),
    )

    assert [t["type"] for t in tests] == [
        "non_nul",
        "unique",
        "plage",
        "valeurs_admises",
        "lignes_min",
        "reference",
    ]
    ids = [t["id"] for t in tests]
    assert all(isinstance(i, int) and not isinstance(i, bool) for i in ids), ids
    assert len(set(ids)) == len(ids)
    apres = declarer(racine, id_projet, "ventes", tests[1], bloquant(type="lignes_min", minimum=2))
    assert apres[0]["id"] == tests[1]["id"]
    assert apres[1]["id"] not in ids


def test_le_plafond_de_tests_par_source_se_lit_a_l_appel_et_son_depassement_n_ecrit_rien(
    racine, monkeypatch
):
    # Bug attrapé : plafond non appliqué, décalé d'un cran, ou lu à l'import (non réglable) ; ou
    # refus après écriture partielle. Valeur par défaut : voir le test des réglages.
    monkeypatch.setattr(config, "MAX_TESTS_PAR_SOURCE", 2, raising=False)
    id_projet = creer(racine)
    deposer(racine, id_projet, "ventes", *DEPOT_REFUS)
    deux = declarer(
        racine,
        id_projet,
        "ventes",
        bloquant(type="lignes_min", minimum=1),
        bloquant(type="lignes_min", minimum=2),
    )
    assert len(deux) == 2
    contrat = contrats.lire_contrat(racine, id_projet, "ventes")
    contrat["tests"] = [*contrat["tests"], bloquant(type="lignes_min", minimum=3)]
    avant = instantane(dossier(racine, id_projet))

    with pytest.raises(ErreurProjet):
        contrats.definir_contrat(racine, id_projet, "ventes", contrat)

    assert instantane(dossier(racine, id_projet)) == avant
    assert len(contrats.lire_contrat(racine, id_projet, "ventes")["tests"]) == 2


def test_les_reglages_de_la_qualite_ont_leur_valeur_par_defaut():
    # Bug attrapé : plafond de tests décalé d'un cran (29 ou 31), journal borné à 19 ou 21, seuil
    # de dérive des lignes autre que 10 %, ou un réglage absent de `config`.
    assert getattr(config, "MAX_TESTS_PAR_SOURCE", None) == 30
    assert getattr(config, "MAX_DEPOTS_JOURNALISES", None) == 20
    assert getattr(config, "SEUIL_DERIVE_LIGNES", None) == 0.10


# --- Référence -----------------------------------------------------------------------------------


def test_une_reference_reussit_echoue_avec_le_compte_des_absentes_et_part_avec_sa_colonne(racine):
    # Bug attrapé : la jointure compare à la mauvaise table, ou une valeur vide compte comme
    # absente ; les orphelins non détectés, ou sans leur nombre ; seules les colonnes d'un test à
    # `colonne`/`colonnes` vérifiées au redépôt, pas celle de `relation.de`.
    id_projet = deux_tables(racine)
    relations.definir_relations(racine, id_projet, [relation("confirmee")])
    deposer(racine, id_projet, "ventes", ("ville_id", "ca"), [(1, 10), (2, 20), (None, 5), (4, 60)])
    reference, lignes_min = declarer(
        racine,
        id_projet,
        "ventes",
        avertissement(type="reference", relation=RELATION),
        bloquant(type="lignes_min", minimum=1),
    )
    assert resultats_par_id(racine, id_projet, "ventes")[reference["id"]]["etat"] == "ok"

    orphelins = deposer(
        racine, id_projet, "ventes", ("ville_id", "ca"), [(1, 10), (998, 5), (999, 5), (999, 6)]
    )
    resultat = resultats_du_depot(orphelins)[reference["id"]]
    assert resultat["etat"] == "echec", resultat
    assert re.search(mot(2), resultat["constate"]), resultat

    sans_colonne = deposer(racine, id_projet, "ventes", ("montant",), [(10,), (20,)])

    assert [r["id"] for r in compte(sans_colonne)["qualite"]["retires"]] == [reference["id"]]
    restants = contrats.lire_contrat(racine, id_projet, "ventes")["tests"]
    assert [t["id"] for t in restants] == [lignes_min["id"]]


# --- proposer ------------------------------------------------------------------------------------

STOCKS_ENTETE = ("date", "entrepot", "stock", "taux_rupture", "ca")
STOCKS = [
    ("2026-01-01", "Nord", 120, 0.05, 10),
    ("2026-01-01", "Sud", 80, 0.10, 10),
    ("2026-02-01", "Nord", 110, 0.04, 20),
    ("2026-02-01", "Sud", 90, 0.12, 20),
    ("2026-03-01", "Nord", 130, 0.03, 30),
    ("2026-03-01", "Sud", 70, 0.15, 30),
]
STOCKS_DOUBLON = [*STOCKS, ("2026-01-01", "Nord", 999, 0.5, 99)]
CLE_STOCKS = ["date", "entrepot"]


@pytest.fixture
def stocks(racine: Path) -> str:
    id_projet = creer(racine, "Stocks")
    deposer(racine, id_projet, "stocks", STOCKS_ENTETE, STOCKS)
    return id_projet


def de_type(tests: list[dict], type_: str) -> list[dict]:
    return [t for t in tests if t["type"] == type_]


def test_proposer_propose_la_cle_et_la_liste_fermee_d_une_dimension_sans_rien_ecrire(
    racine, stocks
):
    # Bug attrapé : clé non proposée, unicité non bloquante, `non_nul` en double sur `date`
    # (colonne de la clé ET de date) ; liste fermée sur une mesure, bloquante ou incomplète ;
    # `proposer` (ou l'action `proposer_tests` du graphe) qui enregistre les tests au lieu de
    # laisser l'utilisateur cocher.
    avant = instantane(dossier(racine, stocks))

    propositions = qualite.proposer(racine, stocks, "stocks")

    (unicite,) = de_type(propositions, "unique")
    assert unicite["colonnes"] == CLE_STOCKS
    assert unicite["severite"] == "bloquant"
    assert sorted(t["colonne"] for t in de_type(propositions, "non_nul")) == CLE_STOCKS
    (admises,) = de_type(propositions, "valeurs_admises")
    assert admises["colonne"] == "entrepot"
    assert set(admises["valeurs"]) == {"Nord", "Sud"}
    assert admises["severite"] == "avertissement"
    assert instantane(dossier(racine, stocks)) == avant
    graphe = build_graphe_projet(racine)
    sortie = reussite(
        graphe.invoke({"action": "proposer_tests", "projet": stocks, "table": "stocks"})
    )
    assert sortie == propositions
    assert instantane(dossier(racine, stocks)) == avant


def test_proposer_ne_repropose_pas_un_test_deja_declare(racine, stocks):
    # Bug attrapé : les tests déclarés sont proposés à nouveau à chaque clic, en doublon.
    declarer(
        racine,
        stocks,
        "stocks",
        bloquant(type="unique", colonnes=["date", "entrepot"]),
        bloquant(type="non_nul", colonne="date"),
    )

    propositions = qualite.proposer(racine, stocks, "stocks")

    assert de_type(propositions, "unique") == []
    assert [t["colonne"] for t in de_type(propositions, "non_nul")] == ["entrepot"]
    assert len(de_type(propositions, "valeurs_admises")) == 1


def test_une_dimension_de_douze_valeurs_est_proposee_une_de_treize_ne_l_est_pas(racine):
    # Bug attrapé : plafond décalé (11 ou 13 valeurs), ou une liste de 13 valeurs proposée.
    id_projet = creer(racine, "Dimensions")
    lignes = [(f"a{i % 12}", f"b{i % 13}", i) for i in range(26)]
    deposer(racine, id_projet, "dims", ("d12", "d13", "n"), lignes)

    propositions = qualite.proposer(racine, id_projet, "dims")

    admises = de_type(propositions, "valeurs_admises")
    assert [t["colonne"] for t in admises] == ["d12"]
    assert len(admises[0]["valeurs"]) == 12


def donnees_sensibles(racine: Path) -> str:
    """`ref` (identifiant), `email` (sensible par son nom), `grp` (dimension à deux valeurs)."""
    id_projet = creer(racine, "Sensible")
    lignes = [(f"r{i}", f"e{i % 2}@exemple.test", "AB"[i % 2]) for i in range(6)]
    deposer(racine, id_projet, "gens", ("ref", "email", "grp"), lignes)
    return id_projet


def test_proposer_ne_propose_les_valeurs_admises_ni_d_un_identifiant_ni_d_une_colonne_sensible(
    racine,
):
    # Bug attrapé : liste fermée sur une colonne `email` (ses valeurs partiraient dans le
    # contrat), ou sur un identifiant (ses 6 valeurs « admises » ne servent à rien).
    id_projet = donnees_sensibles(racine)

    propositions = qualite.proposer(racine, id_projet, "gens")

    assert [t["colonne"] for t in de_type(propositions, "valeurs_admises")] == ["grp"]


def test_une_colonne_devenue_sensible_apres_le_depot_n_a_plus_de_valeurs_admises_proposees(racine):
    # Bug attrapé : la sensibilité est lue au dépôt, pas dans le contrat du moment.
    id_projet = donnees_sensibles(racine)
    assert [
        t["colonne"]
        for t in de_type(qualite.proposer(racine, id_projet, "gens"), "valeurs_admises")
    ] == ["grp"]
    contrat = contrats.lire_contrat(racine, id_projet, "gens")
    next(c for c in contrat["colonnes"] if c["nom"] == "grp")["sensible"] = True
    contrats.definir_contrat(racine, id_projet, "gens", contrat)

    propositions = qualite.proposer(racine, id_projet, "gens")

    assert de_type(propositions, "valeurs_admises") == []


def test_proposer_n_a_pas_d_unicite_ni_de_non_nul_de_cle_pour_une_source_sans_cle(racine):
    # Bug attrapé : une unicité sur une clé vide (`colonnes: []`) proposée.
    id_projet = creer(racine)
    deposer(racine, id_projet, "ventes", ("ville", "ca"), [("P", 1), ("L", 2), ("P", 3), ("L", 4)])
    assert contrats.lire_contrat(racine, id_projet, "ventes")["cle"] == []

    propositions = qualite.proposer(racine, id_projet, "ventes")

    assert de_type(propositions, "unique") == []
    assert de_type(propositions, "non_nul") == []
    assert [t["colonne"] for t in de_type(propositions, "valeurs_admises")] == ["ville"]


def test_proposer_propose_une_reference_par_relation_confirmee_au_depart_de_la_table(racine):
    # Bug attrapé : une relation proposée seulement donne une référence, ou la référence est
    # proposée pour la table d'arrivée, ou en bloquant.
    id_projet = deux_tables(racine)
    relations.definir_relations(racine, id_projet, [relation("proposee")])
    assert de_type(qualite.proposer(racine, id_projet, "ventes"), "reference") == []
    relations.definir_relations(racine, id_projet, [relation("confirmee")])

    depart = de_type(qualite.proposer(racine, id_projet, "ventes"), "reference")
    arrivee = de_type(qualite.proposer(racine, id_projet, "villes"), "reference")

    assert [(t["relation"], t["severite"]) for t in depart] == [(RELATION, "avertissement")]
    assert arrivee == []


# --- Aucune valeur d'une colonne sensible --------------------------------------------------------

EMPLOYES_ENTETE = ("ref", "email", "salaire", "naissance", "ville")
EMPLOYES_AVANT = [
    ("r1", "zoe.martin@exemple.test", 7351982, "1987-05-17", "Paris"),
    ("r2", "luc.durand@exemple.test", 8244110, "1975-02-11", "Lyon"),
    ("r3", "eva.roux@exemple.test", 4000123, "1990-09-30", "Paris"),
]
EMPLOYES_APRES = [
    *EMPLOYES_AVANT,
    ("r4", "anais.petit@exemple.test", 9126473, "1961-03-02", "Brest"),
    ("r5", "hugo.blanc@exemple.test", 8000001, "1983-07-21", "Pau"),
]
EMPLOYES_APRES_SALAIRES_HORS_PLAGE = 4  # 7351982, 8244110, 9126473, 8000001 (plage 0 à 5 000 000)
CANARIS_TEXTE = [ligne[1] for ligne in EMPLOYES_APRES]
CANARIS_NOMBRE = [ligne[2] for ligne in EMPLOYES_APRES]
CANARIS_DATE = [ligne[3] for ligne in EMPLOYES_APRES]


def canaris_nombre(valeur: int) -> list[str]:
    """La valeur brute et ses écritures groupées : espace, espace fine insécable (U+202F),
    espace insécable (U+00A0) et virgule."""
    groupe = f"{valeur:,}"
    return [
        str(valeur),
        groupe.replace(",", " "),
        groupe.replace(",", " "),  # noqa: RUF001 (espace fine insécable, U+202F)
        groupe.replace(",", chr(0xA0)),
        groupe,
    ]


def tout_ce_qui_est_ecrit(racine: Path, id_projet: str, depot: dict) -> str:
    sources = sources_de(racine, id_projet)
    morceaux = [
        json.dumps(compte(depot), ensure_ascii=False),
        json.dumps(qualite.lire_depots(racine, id_projet, "employes"), ensure_ascii=False),
        json.dumps(controle(racine, id_projet, "employes"), ensure_ascii=False),
    ]
    for suffixe in (".qualite.json", ".depots.json"):
        morceaux.append((sources / f"employes{suffixe}").read_text(encoding="utf-8"))
    return "\n".join(morceaux)


@pytest.fixture
def employes(racine: Path) -> tuple[str, list[int], dict]:
    """Trois tests déclarés sur des colonnes sensibles ; rend (id_projet, ids, second dépôt)."""
    id_projet = creer(racine, "Employes")
    deposer(racine, id_projet, "employes", EMPLOYES_ENTETE, EMPLOYES_AVANT)
    colonnes = {
        c["nom"]: c for c in contrats.lire_contrat(racine, id_projet, "employes")["colonnes"]
    }
    assert {n for n, c in colonnes.items() if c["sensible"]} >= {"email", "salaire", "naissance"}
    declares = declarer(
        racine,
        id_projet,
        "employes",
        bloquant(type="valeurs_admises", colonne="email", valeurs=["personne@exemple.test"]),
        bloquant(type="plage", colonne="salaire", min=0, max=5_000_000),
        bloquant(type="fraicheur", colonne="naissance", jours=1),
    )
    depot = deposer(racine, id_projet, "employes", EMPLOYES_ENTETE, EMPLOYES_APRES)
    return id_projet, [t["id"] for t in declares], depot


def test_constate_ne_cite_aucune_valeur_d_une_colonne_sensible_seulement_le_compte(
    racine, employes
):
    # Bug attrapé : « 5 valeurs hors liste : zoe.martin@exemple.test, ... », « 4 valeurs hors
    # plage : 9126473 », « dernière date : 1961-03-02 » : une valeur sensible dans une phrase.
    id_projet, (id_email, id_salaire, id_naissance), depot = employes

    resultats = resultats_du_depot(depot)

    assert resultats[id_email]["etat"] == "echec"
    assert re.search(mot(5), resultats[id_email]["constate"]), resultats[id_email]
    assert resultats[id_salaire]["etat"] == "echec"
    assert re.search(mot(EMPLOYES_APRES_SALAIRES_HORS_PLAGE), resultats[id_salaire]["constate"])
    assert resultats[id_naissance]["etat"] == "echec"
    assert resultats[id_naissance]["constate"].strip()
    constates = "\n".join(r["constate"] for r in resultats.values())
    relu = resultats_par_id(racine, id_projet, "employes")
    constates += "\n" + "\n".join(r["constate"] for r in relu.values())
    for canari in (
        *CANARIS_TEXTE,
        *CANARIS_DATE,
        *(v for n in CANARIS_NOMBRE for v in canaris_nombre(n)),
    ):
        assert canari not in constates, canari


def test_ni_le_compte_rendu_ni_le_journal_ni_le_controle_ne_portent_une_valeur_sensible(
    racine, employes
):
    # Bug attrapé : `modalites_nouvelles` cite les nouveaux e-mails, `etendue` le salaire
    # minimal et maximal, `date_max_inchangee` la date de naissance maximale.
    id_projet, _, depot = employes
    assert constats(depot)  # la dérive est faite : le silence ne vient pas d'une étape sautée
    nouvelles = du_type(depot, "modalites_nouvelles")
    assert {c["colonne"] for c in nouvelles} >= {"email", "ville"}
    assert "Brest" in json.dumps(next(c for c in nouvelles if c["colonne"] == "ville"))
    email = next(c for c in nouvelles if c["colonne"] == "email")
    assert re.search(mot(2), json.dumps(email)), email  # remplacé par le nombre
    assert {c["colonne"] for c in du_type(depot, "etendue")} >= {"salaire"}
    assert "naissance" in {c["colonne"] for c in du_type(depot, "date_max_inchangee")}

    ecrit = tout_ce_qui_est_ecrit(racine, id_projet, depot)

    for canari in (
        *CANARIS_TEXTE,
        *CANARIS_DATE,
        *(v for n in CANARIS_NOMBRE for v in canaris_nombre(n)),
    ):
        assert canari not in ecrit, canari


# --- Rejeu ---------------------------------------------------------------------------------------

LIGNES_VENTES = [
    ("Paris", "2026-01", 150),
    ("Paris", "2026-02", 130),
    ("Lyon", "2026-01", 100),
    ("Lyon", "2026-02", 110),
]
AVEC_DOUBLON = [*LIGNES_VENTES, ("Paris", "2026-01", 7)]
PAR_VILLE = "SELECT ville, sum(ca) AS ca FROM ventes GROUP BY ville ORDER BY ca DESC"
DEMANDE: dict[str, Any] = {
    "titre": "Bilan mensuel",
    "sous_titre": "Premier trimestre 2026",
    "sections": [
        {
            "titre": "Ventes",
            "diapositives": [
                {
                    "analyse": "ventes-par-ville",
                    "titre": "Paris mène les ventes",
                    "sous_titre": "CA en k€",
                    "polarite": "HIGHER_IS_BETTER",
                    "commentaire": "Paris reste devant.",
                }
            ],
        }
    ],
    "conclusion": ["Renforcer Lyon"],
}
ENTETE_VENTES = ("ville", "mois", "ca")
UNICITE = {"type": "unique", "colonnes": ["ville", "mois"]}


class Automatise:
    """Projet `ventes` publié (v1) et automatisé sous `bilan-mensuel`."""

    def __init__(self, racine: Path) -> None:
        self.racine = racine
        self.id = creer(racine, "Ventes")
        deposer(racine, self.id, "ventes", ENTETE_VENTES, LIGNES_VENTES)
        resultat = requetes.interroger(
            racine, self.id, PAR_VILLE, "ventes-par-ville", "CA par ville"
        )
        assert resultat.ok, resultat.texte
        publie = supports.composer(racine, self.id, DEMANDE)
        assert publie.ok, publie.texte
        automatisations.creer(racine, self.id, "bilan-mensuel", version=1, titre="Bilan mensuel")

    def rejouer(self) -> dict:
        return automatisations.rejouer(self.racine, self.id, "bilan-mensuel")

    def lister(self) -> list[dict]:
        return automatisations.lister(self.racine, self.id)

    def redeposer(self, lignes: Sequence[Sequence[Any]]) -> dict:
        return deposer(self.racine, self.id, "ventes", ENTETE_VENTES, lignes)

    def declarer(self, *tests: dict) -> list[int]:
        return [t["id"] for t in declarer(self.racine, self.id, "ventes", *tests)]

    def versions(self) -> list[str]:
        dossier_support = dossier(self.racine, self.id) / "supports" / "bilan-mensuel"
        return sorted(p.name for p in dossier_support.glob("v*"))

    def analyses(self) -> dict[str, bytes]:
        return instantane(dossier(self.racine, self.id) / "analyses")


@pytest.fixture
def automatise(racine: Path) -> Automatise:
    return Automatise(racine)


def test_le_rejeu_s_arrete_sur_un_bloquant_en_echec_ne_cite_que_lui_et_reprend_apres_correction(
    automatise,
):
    # Bug attrapé : le rejeu publie un support sur un fichier qui a un test bloquant en échec,
    # l'état ne nomme ni la table ni le test, ou `tests` liste aussi l'avertissement en échec ;
    # l'arrêt est définitif (le dernier contrôle relu n'est pas celui du dépôt corrigé).
    bloquant_id, _ = automatise.declarer(
        bloquant(**UNICITE), avertissement(type="lignes_min", minimum=1000)
    )
    automatise.redeposer(AVEC_DOUBLON)
    analyses = automatise.analyses()

    resultat = automatise.rejouer()

    assert resultat["etat"] == "qualite_en_echec", resultat
    assert resultat["table"] == "ventes"
    assert [t["id"] for t in resultat["tests"]] == [bloquant_id]
    assert automatise.versions() == ["v1"]
    assert automatise.analyses() == analyses
    assert automatise.lister()[0]["derniere_execution"] is None
    automatise.redeposer(LIGNES_VENTES)
    assert automatise.rejouer()["etat"] == "publie"


def test_un_avertissement_en_echec_n_arrete_pas_le_rejeu(automatise):
    # Bug attrapé : tout échec arrête le rejeu (un avertissement bloque).
    automatise.declarer(avertissement(**UNICITE), avertissement(type="lignes_min", minimum=1000))
    depot = automatise.redeposer(AVEC_DOUBLON)
    assert {r["etat"] for r in resultats_du_depot(depot).values()} == {"echec"}

    resultat = automatise.rejouer()

    assert resultat["etat"] == "publie", resultat
    assert automatise.versions() == ["v1", "v2"]


def test_sans_controle_enregistre_le_rejeu_n_est_pas_arrete(automatise):
    # Bug attrapé : un contrôle absent (dépôt d'avant la spec, ou étape non faite) arrête le
    # rejeu : un contrôle qui ne sait pas se tait.
    automatise.declarer(bloquant(**UNICITE))
    automatise.redeposer(AVEC_DOUBLON)
    assert automatise.rejouer()["etat"] == "qualite_en_echec"
    (sources_de(automatise.racine, automatise.id) / "ventes.qualite.json").unlink()

    assert automatise.rejouer()["etat"] == "publie"


# --- Contexte (tête) -----------------------------------------------------------------------------


def section(bloc: str) -> list[str]:
    """Les lignes de la section « Contrat de données », de son intitulé à la dernière table."""
    lignes = bloc.splitlines()
    debut = next(i for i, ligne in enumerate(lignes) if ligne.startswith("Contrat de données"))
    fin = debut + 1
    while fin < len(lignes) and lignes[fin].startswith(("- ", "  ")):
        fin += 1
    return lignes[debut:fin]


def lignes_de_table(lignes: list[str], table: str) -> list[str]:
    """Les lignes de la table `table`, de sa ligne `- table ...` à la table suivante."""
    debut = next(i for i, ligne in enumerate(lignes) if ligne.startswith(f"- table {table}"))
    fin = debut + 1
    while fin < len(lignes) and not lignes[fin].startswith("- table "):
        fin += 1
    return lignes[debut:fin]


def qualite_de(lignes: list[str]) -> list[str]:
    return [ligne for ligne in lignes if "qualité :" in ligne]


@pytest.fixture
def projet_en_echec(racine: Path) -> str:
    """`ventes` (trois combinaisons d'`id` en double) et `villes` saine ; rend l'id du projet."""
    id_projet = creer(racine)
    deposer(racine, id_projet, "villes", ("code", "nom"), [("p", "Paris"), ("l", "Lyon")])
    ids = [1, 1, 2, 2, 3, 3, 4, 5, 6]
    deposer(racine, id_projet, "ventes", ("id", "ville"), [(i, f"v{n}") for n, i in enumerate(ids)])
    declarer(racine, id_projet, "ventes", bloquant(type="unique", colonnes=["id"]))
    declarer(racine, id_projet, "villes", bloquant(type="lignes_min", minimum=1))
    return id_projet


def test_la_tete_porte_la_ligne_de_qualite_sous_la_table_en_echec_et_rien_sous_la_table_saine(
    racine, projet_en_echec
):
    # Bug attrapé : ligne absente, au mauvais endroit (sous une autre table, ou sur une colonne),
    # ou sans le test cause ni la phrase de `constate` ; une ligne « qualité : tout passe »
    # (bruit permanent dans le contexte), ou la ligne d'une table recopiée sous l'autre.
    lignes = section(contexte_projet(racine, projet_en_echec))
    de_ventes = lignes_de_table(lignes, "ventes")
    constate = next(iter(resultats_par_id(racine, projet_en_echec, "ventes").values()))["constate"]

    (ligne,) = qualite_de(de_ventes)

    assert ligne.strip() == f"qualité : 1 test bloquant en échec (unique sur id : {constate})"
    rang_colonne = next(i for i, texte in enumerate(de_ventes) if texte.startswith("  - "))
    assert 0 < de_ventes.index(ligne) < rang_colonne
    assert qualite_de(lignes_de_table(lignes, "villes")) == []


def test_la_ligne_de_qualite_tient_en_deux_cents_caracteres_par_table(racine):
    # Bug attrapé : cinq tests en échec aux phrases longues donnent une ligne de plusieurs Ko.
    id_projet = creer(racine)
    longues = [(i, "x" * 60 + str(i)) for i in range(8)]
    deposer(racine, id_projet, "ventes", ("id", "ville"), [*longues, (1, "x" * 60 + "1")])
    declarer(
        racine,
        id_projet,
        "ventes",
        bloquant(type="unique", colonnes=["id"]),
        bloquant(type="valeurs_admises", colonne="ville", valeurs=["a"]),
        bloquant(type="plage", colonne="id", min=100),
        bloquant(type="lignes_min", minimum=500),
        bloquant(type="lignes_min", minimum=600),
    )

    (ligne,) = qualite_de(lignes_de_table(section(contexte_projet(racine, id_projet)), "ventes"))

    assert ligne.strip().startswith("qualité :")
    assert len(ligne.strip()) <= 200


def tailles_par_niveau(racine: Path, id_projet: str) -> tuple[int, ...]:
    """Spec 36 : taille de la section des sources (relations comprises) quand toutes les
    colonnes sont au même niveau (complet, sans exemples, nom et type)."""
    p = mw._projet(racine, id_projet)
    rel = mw._relations(p)
    return tuple(len(mw._joindre(rel, "\n".join(mw._sources(p, niveau)))) for niveau in mw.NIVEAUX)


def test_la_ligne_de_qualite_reste_sans_exemples_et_disparait_a_nom_et_type(
    racine, projet_en_echec, monkeypatch
):
    # Bug attrapé : la ligne est retirée dès le premier niveau de réduction, ou reste au niveau
    # « nom et type » (le plus court, qui doit tenir sous un budget serré).
    complet = "\n".join(section(contexte_projet(racine, projet_en_echec)))
    assert "qualité :" in complet
    _, taille_sans_exemples, taille_nom_et_type = tailles_par_niveau(racine, projet_en_echec)
    monkeypatch.setattr(config, "MAX_SOURCES_CARACTERES", taille_sans_exemples, raising=False)
    sans_exemples = "\n".join(section(contexte_projet(racine, projet_en_echec)))
    assert "qualité :" in sans_exemples
    monkeypatch.setattr(config, "MAX_SOURCES_CARACTERES", taille_nom_et_type, raising=False)

    nom_et_type = "\n".join(section(contexte_projet(racine, projet_en_echec)))

    assert "- table ventes" in nom_et_type
    assert "qualité :" not in nom_et_type


def test_interroger_n_est_pas_bloque_par_un_test_bloquant_en_echec(racine, projet_en_echec):
    # Bug attrapé : la conversation est bloquée sur un fichier fautif, alors que l'utilisateur
    # veut justement enquêter dessus.
    assert controle(racine, projet_en_echec, "ventes")["resultats"][0]["etat"] == "echec"

    resultat = requetes.interroger(
        racine,
        projet_en_echec,
        "SELECT id, count(*) AS n FROM ventes GROUP BY id HAVING n > 1",
        "doublons",
        "Doublons",
    )

    assert resultat.ok, resultat.texte


# --- Dérive au dépôt -----------------------------------------------------------------------------


def test_un_premier_depot_n_a_pas_de_derive_ouvre_le_journal_et_rien_n_est_note_aux_corrections(
    racine,
):
    # Bug attrapé : la dérive d'un premier dépôt est calculée contre un profil vide (toutes les
    # colonnes « ajoutées »), ou `derive` absent du compte rendu ; le contrat prérempli et la
    # polarité inférée au dépôt pris pour des corrections de l'utilisateur (`journal.jsonl`).
    id_projet = creer(racine)

    depot = deposer(racine, id_projet, "ventes", ENTETE_BASE, base())

    assert compte(depot)["derive"] == {"etat": "faite", "constats": []}
    (entree,) = qualite.lire_depots(racine, id_projet, "ventes")
    assert entree["derive"] == []
    assert entree["lignes"] == 20
    deposer(racine, id_projet, "ventes", ENTETE_BASE, base(ca=lambda i: 20 + i))
    assert not (dossier(racine, id_projet) / "journal.jsonl").exists()


def test_lignes_est_rendu_au_dela_de_dix_pour_cent_dans_les_deux_sens_et_se_tait_a_dix(racine):
    # Bug attrapé : seuil non appliqué, inclusif (>= 10 %) ou flottant (100 -> 110 donne
    # 0,10000000000000009) ; seule la hausse détectée ; comptes avant/après absents ; un constat
    # sans `detail` (l'interface n'a rien à afficher) ou sans `colonne`.
    _, a_dix, hausse, baisse = successifs(
        racine,
        (ENTETE_BASE, base(100)),
        (ENTETE_BASE, base(110)),
        (ENTETE_BASE, base(122)),
        (ENTETE_BASE, base(100)),
    )

    assert constats(a_dix)  # la dérive est faite : d'autres constats (étendue) existent
    assert du_type(a_dix, "lignes") == []
    (constat,) = du_type(hausse, "lignes")
    assert (constat["avant"], constat["apres"]) == (110, 122)
    assert set(constat) == {"type", "colonne", "avant", "apres", "detail"}
    assert isinstance(constat["detail"], str) and constat["detail"].strip()
    (constat,) = du_type(baisse, "lignes")
    assert (constat["avant"], constat["apres"]) == (122, 100)


def test_les_colonnes_ajoutees_et_retirees_sont_nommees_et_l_ordre_ne_compte_pas(racine):
    # Bug attrapé : colonne ajoutée ou disparue non vue, ou constat sans le nom ; comparaison par
    # position (réordonner = tout retirer et ajouter) ; une colonne sans équivalent dans l'ancien
    # profil comparée à zéro manquant (`colonne_ajoutee` suffit).
    avant = base(20)
    _, ajout, ordre, retrait = successifs(
        racine,
        (ENTETE_BASE, avant),
        ((*ENTETE_BASE, "canal"), [(*ligne, None) for ligne in avant]),
        (("jour", "ville", "ca", "canal"), [(j, v, c, None) for v, c, j in avant]),
        (("ville", "jour", "canal"), [(v, j, None) for v, _, j in avant]),
    )

    assert colonnes_du_type(ajout, "colonne_ajoutee") == ["canal"]
    assert du_type(ajout, "colonne_retiree") == []
    assert du_type(ajout, "manquants") == []
    assert "identique" not in types_de(ordre)
    assert du_type(ordre, "colonne_ajoutee") == []
    assert du_type(ordre, "colonne_retiree") == []
    assert colonnes_du_type(retrait, "colonne_retiree") == ["ca"]
    assert du_type(retrait, "colonne_ajoutee") == []


def test_type_change_nomme_les_deux_types_mais_un_entier_devenu_decimal_n_en_est_pas_un(racine):
    # Bug attrapé : changement nombre -> texte non vu (colonne polluée par un « n/a ») ;
    # comparaison du type SQL (BIGINT/DOUBLE) au lieu du type du profil.
    _, decimal, texte = successifs(
        racine,
        (ENTETE_BASE, base(10)),
        (ENTETE_BASE, base(10, ca=lambda i: 10.5 + i)),
        (ENTETE_BASE, base(10, ca=lambda i: "n/a")),
    )

    assert constats(decimal)
    assert du_type(decimal, "type_change") == []
    (constat,) = du_type(texte, "type_change")
    assert (constat["colonne"], constat["avant"], constat["apres"]) == ("ca", "nombre", "texte")


def test_manquants_est_rendu_au_dela_de_cinq_points_et_se_tait_a_cinq_ou_quand_la_part_baisse(
    racine,
):
    # Bug attrapé : la hausse de manquants non surveillée (une colonne se vide en silence) ;
    # seuil inclusif (>= 5 points) ; valeur absolue de l'écart (une colonne qui se remplit
    # déclenche l'alerte).
    _, a_cinq, hausse, baisse = successifs(
        racine,
        (ENTETE_BASE, base(100)),
        (ENTETE_BASE, base(100, ca=lambda i: None if i < 5 else 10 + i)),
        (ENTETE_BASE, base(100, ca=lambda i: None if i < 11 else 10 + i)),
        (ENTETE_BASE, base(100)),
    )

    assert constats(a_cinq)
    assert du_type(a_cinq, "manquants") == []
    assert colonnes_du_type(hausse, "manquants") == ["ca"]
    assert constats(baisse)
    assert du_type(baisse, "manquants") == []


def test_les_modalites_nouvelles_et_disparues_citent_cinq_valeurs_au_plus_et_le_total(racine):
    # Bug attrapé : une ville nouvelle (Brest, Pau) inaperçue ou citée sans la colonne ; seules
    # les valeurs nouvelles vues (une agence disparaît en silence) ; toutes les valeurs nouvelles
    # citées (phrase sans fin), ou le total perdu.
    noms = ["Alpha", "Bravo", "Cobalt", "Delta", "Eclair", "Fanal", "Gamma", "Hotel"]
    _, nouvelles, disparues, nombreuses = successifs(
        racine,
        (ENTETE_BASE, base()),
        (ENTETE_BASE, base(ville=lambda i: ("Paris", "Lyon", "Brest", "Pau")[i % 4])),
        (ENTETE_BASE, base()),
        (ENTETE_BASE, base(ville=lambda i: ("Paris", "Lyon", *noms)[i % 10])),
    )

    (constat,) = du_type(nouvelles, "modalites_nouvelles")
    assert constat["colonne"] == "ville"
    texte = json.dumps(constat, ensure_ascii=False)
    assert "Brest" in texte and "Pau" in texte
    assert du_type(nouvelles, "modalites_disparues") == []
    (constat,) = du_type(disparues, "modalites_disparues")
    assert constat["colonne"] == "ville"
    assert "Brest" in json.dumps(constat, ensure_ascii=False)
    assert du_type(disparues, "modalites_nouvelles") == []
    (constat,) = du_type(nombreuses, "modalites_nouvelles")
    texte = json.dumps(constat, ensure_ascii=False)
    assert len([nom for nom in noms if nom in texte]) == 5, texte
    assert re.search(mot(8), texte), texte


def test_aucune_modalite_quand_l_index_n_est_pas_complet(racine, monkeypatch):
    # Bug attrapé : sur un index tronqué (valeurs les plus fréquentes seulement), une valeur
    # « absente » est en fait juste hors de l'index : fausses disparitions.
    monkeypatch.setattr(config, "MAX_VALEURS_INDEXEES", 3)
    avant = base(ville=lambda i: f"avant{i % 5}")

    depot = premier_puis_second(racine, avant, base(ville=lambda i: f"apres{i % 5}"))

    assert constats(depot)
    assert [c for c in constats(depot) if c["type"].startswith("modalites")] == []


def test_etendue_est_rendue_quand_le_maximum_monte_ou_le_minimum_baisse_d_un_nombre(racine):
    # Bug attrapé : une valeur aberrante nouvelle (ca x100) non signalée ; seul le maximum
    # surveillé (un montant négatif apparaît en silence) ; toute modification signalée (une
    # étendue qui rétrécit n'est pas un risque) ; l'étendue d'une date rendue comme `etendue`.
    aberrant = [*base(), ("Paris", 5000, jour(30))]
    _, monte, baisse, resserre, dates = successifs(
        racine,
        (ENTETE_BASE, base()),  # ca de 10 à 29
        (ENTETE_BASE, aberrant),
        (ENTETE_BASE, [*aberrant, ("Paris", -40, jour(31))]),
        # `ca` de 12 à 21, même date maximale (seul `date_max_inchangee` est rendu)
        (
            ENTETE_BASE,
            [*base(ca=lambda i: 12 + i // 2), ("Paris", 15, jour(30)), ("Lyon", 15, jour(31))],
        ),
        # Témoin : `ca` sort aussi de son étendue ; des dates plus tardives seules ne donneraient
        # aucun constat et le test passerait à vide.
        (ENTETE_BASE, base(jours=lambda i: jour(i + 100), ca=lambda i: 100_000 + i)),
    )

    assert colonnes_du_type(monte, "etendue") == ["ca"]
    assert colonnes_du_type(baisse, "etendue") == ["ca"]
    assert constats(resserre)
    assert du_type(resserre, "etendue") == []
    assert colonnes_du_type(dates, "etendue") == ["ca"]


def test_un_contenu_change_sans_date_nouvelle_rend_date_max_inchangee_sans_identique_ni_modalite(
    racine,
):
    # Bug attrapé : un fichier « mis à jour » dont la dernière date n'a pas bougé passe pour une
    # mise à jour réussie ; `identique` rendu parce que le nombre de lignes et les colonnes sont
    # les mêmes ; les valeurs d'un nombre traitées comme des modalités ; le constat rendu même
    # quand la date avance.
    _, modifie, avance = successifs(
        racine,
        (ENTETE_BASE, base()),
        (ENTETE_BASE, base(ca=lambda i: 11 + i)),
        (ENTETE_BASE, base(30)),
    )

    assert "identique" not in types_de(modifie)
    assert colonnes_du_type(modifie, "date_max_inchangee") == ["jour"]
    assert [c for c in constats(modifie) if c["type"].startswith("modalites")] == []
    assert constats(avance)
    assert du_type(avance, "date_max_inchangee") == []


STOCKS_ENTETE_DERIVE = ("date", "entrepot", "stock")
STOCKS_DERIVE = [
    ("2026-01-01", "Nord", 120),
    ("2026-01-01", "Sud", 80),
    ("2026-02-01", "Nord", 110),
    ("2026-02-01", "Sud", 90),
]


def test_cle_non_unique_est_rendu_une_fois_quand_la_cle_cesse_d_etre_unique(racine):
    # Bug attrapé : le constat rendu dès que la clé existe ; un doublon introduit dans une clé
    # unique non signalé ; le constat répété à chaque dépôt tant que la clé reste en doublon (il
    # dit un changement, pas un état).
    unique = [*STOCKS_DERIVE, ("2026-03-01", "Nord", 130)]
    doublon = [*unique, ("2026-01-01", "Nord", 999)]
    _, reste, devient, demeure = successifs(
        racine,
        (STOCKS_ENTETE_DERIVE, STOCKS_DERIVE),
        (STOCKS_ENTETE_DERIVE, unique),
        (STOCKS_ENTETE_DERIVE, doublon),
        (STOCKS_ENTETE_DERIVE, [*doublon, ("2026-01-01", "Nord", 997)]),
    )

    assert reste["cle_unique"] is True
    assert constats(reste)
    assert du_type(reste, "cle_non_unique") == []
    assert devient["cle_unique"] is False
    assert len(du_type(devient, "cle_non_unique")) == 1
    assert demeure["cle_unique"] is False
    assert constats(demeure)
    assert du_type(demeure, "cle_non_unique") == []


def test_cle_non_unique_se_tait_sans_cle(racine):
    # Bug attrapé : `cle_unique` à `null` (pas de clé) lu comme « était unique ».
    avant = [("P", 1), ("L", 2), ("P", 3), ("L", 4)]

    depot = premier_puis_second(racine, avant, [*avant, ("P", 5)], entete=("ville", "ca"))

    assert depot["cle_unique"] is None
    assert constats(depot)
    assert du_type(depot, "cle_non_unique") == []


def test_un_ancien_profil_sans_les_champs_recents_ne_donne_ni_identique_ni_cle_non_unique(racine):
    # Bug attrapé : un profil d'avant les specs 22 et 25 (sans `empreinte` ni `cle_unique`) fait
    # échouer la dérive (KeyError) ou rend un faux `identique` / `cle_non_unique`.
    id_projet = creer(racine)
    deposer(racine, id_projet, "ventes", STOCKS_ENTETE_DERIVE, STOCKS_DERIVE)
    chemin = sources_de(racine, id_projet) / "ventes.profil.json"
    ancien = json.loads(chemin.read_text(encoding="utf-8"))
    for cle in ("empreinte", "depose_le", "cle_unique"):
        ancien.pop(cle, None)
    chemin.write_text(json.dumps(ancien, ensure_ascii=False), encoding="utf-8")
    doublon = [*STOCKS_DERIVE, ("2026-01-01", "Nord", 999)]

    depot = deposer(racine, id_projet, "ventes", STOCKS_ENTETE_DERIVE, doublon)

    assert depot["lignes"] == 5
    assert compte(depot)["derive"]["etat"] == "faite"
    assert "identique" not in types_de(depot)
    assert "cle_non_unique" not in types_de(depot)


# --- deriver : la fonction pure -------------------------------------------------------------------


def profil_a_la_main(*colonnes: dict, lignes: int = 10, empreinte: str = "aaa") -> dict:
    return {
        "table": "t",
        "fichier": "t.csv",
        "lignes": lignes,
        "empreinte": empreinte,
        "cle_unique": None,
        "colonnes": list(colonnes),
    }


def colonne_texte(nom: str) -> dict:
    return {"nom": nom, "type": "texte", "manquants": 0, "distincts": 2, "exemples": ["a", "b"]}


def index_a_la_main(nom: str, valeurs: Sequence[str], complet: bool = True) -> dict:
    return {"colonnes": {nom: {"complet": complet, "valeurs": [[v, 5] for v in valeurs]}}}


def test_deriver_rend_les_modalites_d_apres_les_deux_index_et_se_tait_sans_index_complet():
    # Bug attrapé : `deriver` compare les `exemples` du profil (cinq valeurs) au lieu des index ;
    # un index absent (source d'avant la spec 24) ou tronqué donne des modalités « nouvelles »
    # pour toutes les valeurs.
    ancien = profil_a_la_main(colonne_texte("ville"), empreinte="aaa")
    nouveau = profil_a_la_main(colonne_texte("ville"), empreinte="bbb")

    derive = qualite.deriver(
        ancien,
        nouveau,
        index_a_la_main("ville", ["Paris", "Lyon", "Brest"]),
        index_a_la_main("ville", ["Paris", "Lyon", "Pau", "Vannes"]),
    )

    par_type = {c["type"]: json.dumps(c, ensure_ascii=False) for c in derive}
    assert "Pau" in par_type["modalites_nouvelles"] and "Vannes" in par_type["modalites_nouvelles"]
    assert "Brest" in par_type["modalites_disparues"]
    assert "Paris" not in par_type["modalites_nouvelles"]
    complet = index_a_la_main("ville", ["Paris", "Pau"])
    for ancien_index, nouvel_index in [
        ({"colonnes": {}}, complet),
        (complet, {"colonnes": {}}),
        (index_a_la_main("ville", ["Paris"], complet=False), complet),
        (complet, index_a_la_main("ville", ["Paris", "Pau", "Nice"], complet=False)),
    ]:
        derive = qualite.deriver(ancien, nouveau, ancien_index, nouvel_index)
        assert [c for c in derive if c["type"].startswith("modalites")] == []


def test_deriver_rend_identique_seul_pour_deux_profils_de_meme_empreinte():
    # Bug attrapé : `identique` ne repose pas sur l'empreinte (comparaison de champs approximative).
    profil = profil_a_la_main(colonne_texte("ville"), empreinte="aaa")
    index = index_a_la_main("ville", ["Paris"])

    derive = qualite.deriver(profil, dict(profil), index, index)

    assert [c["type"] for c in derive] == ["identique"]


@given(avant=st.integers(1, 10**6), apres=st.integers(0, 10**6))
def test_deriver_rend_lignes_si_et_seulement_si_l_ecart_depasse_dix_pour_cent(avant, apres):
    # Bug attrapé : seuil inclusif, calcul flottant (110 contre 100 vaut 0,10000000000000009),
    # seule la hausse vue, ou comptes absents du constat.
    ancien = profil_a_la_main(lignes=avant, empreinte="aaa")
    nouveau = profil_a_la_main(lignes=apres, empreinte="bbb")

    lignes = [c for c in qualite.deriver(ancien, nouveau, {}, {}) if c["type"] == "lignes"]

    assert bool(lignes) is (abs(apres - avant) * 10 > avant)
    for constat in lignes:
        assert (constat["avant"], constat["apres"]) == (avant, apres)


@given(
    st.integers(1, 1000).flatmap(
        lambda n: st.tuples(st.just(n), st.integers(0, n), st.integers(0, n))
    )
)
def test_deriver_rend_manquants_si_et_seulement_si_la_part_monte_de_plus_de_cinq_points(cas):
    # Bug attrapé : seuil inclusif, valeur absolue de l'écart (une colonne qui se remplit), ou
    # parts arrondies avant la comparaison.
    lignes, avant, apres = cas

    def profil(manquants: int, empreinte: str) -> dict:
        colonne = {"nom": "ca", "type": "nombre", "manquants": manquants}
        return profil_a_la_main(colonne, lignes=lignes, empreinte=empreinte)

    derive = qualite.deriver(profil(avant, "aaa"), profil(apres, "bbb"), {}, {})

    manquants = [c for c in derive if c["type"] == "manquants"]
    assert bool(manquants) is ((apres - avant) * 100 > 5 * lignes)
    for constat in manquants:
        assert constat["colonne"] == "ca"
        assert constat["apres"] == round(apres * 100 / lignes, 1)


# --- Journal des dépôts --------------------------------------------------------------------------


def lignes_de_n(n: int) -> list[tuple[Any, ...]]:
    return [("Paris", i) for i in range(n + 2)]


def test_le_journal_garde_les_derniers_depots_du_plus_recent_au_plus_ancien_selon_le_reglage(
    racine, monkeypatch
):
    # Bug attrapé : journal non borné, borné en dur (le réglage ne sert à rien), ou du plus ancien
    # au plus récent ; la tête du journal qui n'est pas le dernier dépôt.
    monkeypatch.setattr(config, "MAX_DEPOTS_JOURNALISES", 3, raising=False)
    id_projet = creer(racine)
    depots = [
        deposer(racine, id_projet, "ventes", ("ville", "ca"), lignes_de_n(n)) for n in range(5)
    ]

    journal = qualite.lire_depots(racine, id_projet, "ventes")

    assert [e["lignes"] for e in journal] == [6, 5, 4]
    assert journal[0]["empreinte"] == depots[-1]["empreinte"]
    assert journal[0]["depose_le"] == profil_ecrit(racine, id_projet, "ventes")["depose_le"]


def test_une_entree_du_journal_porte_les_quatre_champs_et_la_derive_et_l_action_la_rend(racine):
    # Bug attrapé : entrée sans `derive` (l'historique ne dit pas ce qui avait changé), `derive`
    # qui diffère du compte rendu ; action `lire_depots` absente du graphe ou qui ne rend pas la
    # liste du journal.
    id_projet = creer(racine)
    deposer(racine, id_projet, "ventes", ("ville", "ca"), lignes_de_n(100))
    depot = deposer(racine, id_projet, "ventes", ("ville", "ca"), lignes_de_n(130))

    recent, ancien = qualite.lire_depots(racine, id_projet, "ventes")

    assert set(recent) == {"depose_le", "empreinte", "lignes", "derive"}
    assert recent["derive"] == constats(depot)
    assert "lignes" in [c["type"] for c in recent["derive"]]
    assert ancien["derive"] == []
    graphe = build_graphe_projet(racine)
    sortie = reussite(
        graphe.invoke({"action": "lire_depots", "projet": id_projet, "table": "ventes"})
    )
    assert sortie == [recent, ancien]
    assert [e["lignes"] for e in sortie] == [132, 102]


# --- Test retiré avec sa colonne -----------------------------------------------------------------


def test_un_test_dont_la_colonne_disparait_est_retire_et_le_compte_rendu_le_dit(racine):
    # Bug attrapé : un test sur une colonne disparue reste dans le contrat (erreur à chaque dépôt),
    # est retiré en silence, ou emporte les tests des autres colonnes.
    id_projet = creer(racine)
    deposer(racine, id_projet, "ventes", ("id", "ville", "ca"), [(1, "Paris", 10), (2, "Lyon", 20)])
    declares = declarer(
        racine,
        id_projet,
        "ventes",
        bloquant(type="non_nul", colonne="ville"),
        bloquant(type="unique", colonnes=["id", "ville"]),
        bloquant(type="plage", colonne="ca", min=0),
        bloquant(type="lignes_min", minimum=1),
    )
    ids = [t["id"] for t in declares]

    depot = deposer(racine, id_projet, "ventes", ("id", "ca"), [(1, 10), (2, 20)])

    restants = contrats.lire_contrat(racine, id_projet, "ventes")["tests"]
    assert [t["id"] for t in restants] == [ids[2], ids[3]]
    retires = compte(depot)["qualite"]["retires"]
    assert [r["id"] for r in retires] == [ids[0], ids[1]]
    assert all("ville" in r["raison"] for r in retires)
    assert sorted(resultats_du_depot(depot)) == [ids[2], ids[3]]


# --- Graphe projet -------------------------------------------------------------------------------


def test_l_action_controler_qualite_rend_le_controle_et_ouvrir_projet_le_porte_par_source(
    racine, stocks
):
    # Bug attrapé : action absente, ou qui rend autre chose que le fichier `qualite.json` ;
    # l'interface sans l'état des tests sauf un appel par source ; ou `sources` (figé par la
    # spec 08 : les profils) qui gagne le contrôle.
    declarer(racine, stocks, "stocks", bloquant(type="lignes_min", minimum=100))
    graphe = build_graphe_projet(racine)

    sortie = reussite(
        graphe.invoke({"action": "controler_qualite", "projet": stocks, "table": "stocks"})
    )

    assert sortie["empreinte"] == profil_ecrit(racine, stocks, "stocks")["empreinte"]
    assert [r["etat"] for r in sortie["resultats"]] == ["echec"]
    assert sortie["resultats"] == controle(racine, stocks, "stocks")["resultats"]
    projet = projets.ouvrir_projet(racine, stocks)
    assert projet["qualite"] == {"stocks": controle(racine, stocks, "stocks")}
    assert projet["sources"] == [profil_ecrit(racine, stocks, "stocks")]


def test_les_trois_actions_refusent_une_source_inconnue(racine, stocks):
    # Bug attrapé : une table inconnue lève au lieu d'un refus lisible (`ok: false`).
    graphe = build_graphe_projet(racine)

    for action in ("proposer_tests", "controler_qualite", "lire_depots"):
        sortie = graphe.invoke({"action": action, "projet": stocks, "table": "fantome"})
        assert sortie["ok"] is False, action
        assert isinstance(sortie["erreur"], str) and sortie["erreur"].strip()
        assert "Action inconnue" not in sortie["erreur"]  # l'action existe, la source manque
        assert "fantome" in sortie["erreur"]


# --- Redépôt d'une source et contrat (specs 08, 22, 25, 39) --------------------------------------

CHAMPS_SUIVIS = ("role", "agregation", "sensible")
CHAMPS_SUIVIS_MESURE = ("role", "agregation", "additivite", "sensible")


def origines_de(colonne: dict) -> dict[str, str]:
    champs = CHAMPS_SUIVIS_MESURE if colonne["role"] == "mesure" else CHAMPS_SUIVIS
    return {k: colonne["origines"][k] for k in champs}


@pytest.mark.parametrize("confirmee", [False, True], ids=["proposee", "confirmee"])
def test_au_redepot_a_doublons_la_cle_est_gardee_et_cle_unique_suit_le_dernier_depot(
    racine, stocks, confirmee
):
    # Bug attrapé : la clé reproposée (donc vidée, aucune paire n'est plus unique) ou effacée
    # parce qu'elle n'est plus unique ; `cle_unique` qui reste vrai, n'est calculé qu'au premier
    # dépôt, ou absent de la tête (le modèle croit la clé sûre) ; une empreinte aveugle aux
    # valeurs (spec 22).
    premiere = profil_ecrit(racine, stocks, "stocks")["empreinte"]
    if confirmee:
        contrats.confirmer(racine, stocks, "stocks")

    redepose = deposer(racine, stocks, "stocks", STOCKS_ENTETE, STOCKS_DOUBLON)

    assert redepose["empreinte"] != premiere
    assert redepose["cle_unique"] is False
    assert profil_ecrit(racine, stocks, "stocks")["cle_unique"] is False
    assert contrats.lire_contrat(racine, stocks, "stocks")["cle"] == CLE_STOCKS
    tete = "\n".join(section(contexte_projet(racine, stocks)))
    assert "clé : date, entrepot (non unique dans le dernier dépôt)" in tete
    corrige = deposer(racine, stocks, "stocks", STOCKS_ENTETE, STOCKS)
    assert corrige["cle_unique"] is True


def test_une_colonne_de_la_cle_qui_disparait_au_redepot_vide_la_cle(racine, stocks):
    # Bug attrapé : la clé cite une colonne retirée, ou une autre clé est reproposée à la place
    # (ici `date` serait unique dans le nouveau fichier).
    lignes = [
        ("2026-01-01", 120, 0.05, 10),
        ("2026-02-01", 110, 0.04, 20),
        ("2026-03-01", 130, 0, 30),
    ]

    redepose = deposer(racine, stocks, "stocks", ("date", "stock", "taux_rupture", "ca"), lignes)

    assert contrats.lire_contrat(racine, stocks, "stocks")["cle"] == []
    assert redepose["cle_unique"] is None


def test_une_cle_vide_d_origine_regle_est_proposee_au_depot_suivant(racine):
    # Bug attrapé : une source sans clé au premier dépôt (doublon complet) n'en reçoit jamais,
    # même quand le fichier corrigé en a une.
    id_projet = creer(racine, "Stocks")
    deposer(racine, id_projet, "stocks", STOCKS_ENTETE, [*STOCKS, STOCKS[0]])
    assert contrats.lire_contrat(racine, id_projet, "stocks")["cle"] == []

    deposer(racine, id_projet, "stocks", STOCKS_ENTETE, STOCKS)

    relu = contrats.lire_contrat(racine, id_projet, "stocks")
    assert relu["cle"] == CLE_STOCKS
    assert relu["origine_cle"] == "regle"


def test_au_redepot_une_colonne_de_meme_nom_garde_ses_champs_et_ses_origines(racine, stocks):
    # Bug attrapé : le redépôt reprérempli par règle les colonnes connues (le rôle d'`entrepot`
    # deviendrait `identifiant`, six valeurs toutes distinctes) ou remet les origines à `regle`.
    contrat = contrats.lire_contrat(racine, stocks, "stocks")
    col(contrat, "stock").update(additivite="additive", non_additive_sur="")
    contrats.definir_contrat(racine, stocks, "stocks", contrat)
    entrepots = ["E1", "E2", "E3", "E4", "E5", "E6"]
    lignes = [(d, e, *reste, 5) for (d, _, *reste), e in zip(STOCKS, entrepots, strict=True)]

    deposer(racine, stocks, "stocks", (*STOCKS_ENTETE, "marge"), lignes)

    relu = contrats.lire_contrat(racine, stocks, "stocks")
    stock = col(relu, "stock")
    assert (stock["additivite"], stock["origines"]["additivite"]) == ("additive", "utilisateur")
    assert stock["non_additive_sur"] in ("", None)
    assert stock["origines"]["agregation"] == "regle"
    entrepot = col(relu, "entrepot")
    assert (entrepot["role"], entrepot["origines"]["role"]) == ("dimension", "regle")
    assert relu["cle"] == CLE_STOCKS


def test_au_redepot_une_colonne_nouvelle_est_preremplie_avec_l_origine_regle(racine, stocks):
    # Bug attrapé : la colonne nouvelle n'a ni additivité ni origines, ou `utilisateur` hérité
    # d'une colonne voisine.
    contrats.confirmer(racine, stocks, "stocks")
    lignes = [(*ligne, 5) for ligne in STOCKS]

    deposer(racine, stocks, "stocks", (*STOCKS_ENTETE, "marge"), lignes)

    relu = contrats.lire_contrat(racine, stocks, "stocks")
    marge = col(relu, "marge")
    assert (marge["role"], marge["agregation"], marge["additivite"]) == (
        "mesure",
        "somme",
        "additive",
    )
    assert set(origines_de(marge).values()) == {"regle"}
    assert set(origines_de(col(relu, "ca")).values()) == {"utilisateur"}


CSV_VENTES_08 = (
    b"ville,mois,ca,cout_livraison\n"
    b"Paris,2026-01,150,12\n"
    b"Paris,2026-02,150,14\n"
    b"Lyon,2026-01,100,12\n"
    b"Lyon,2026-02,110,9\n"
    b"Lille,2026-01,60,9\n"
    b"Lille,2026-02,60,14\n"
)


def test_un_nouveau_depot_garde_le_contrat_saisi_et_signale_la_colonne_disparue(racine):
    # Bug attrapé (spec 08) : le redépôt reprérempli le titre, le libellé ou l'unité saisis ;
    # une colonne nouvelle sans rôle ; une colonne disparue gardée ou retirée en silence.
    id_projet = creer(racine, "Ventes")
    projets.ajouter_source(racine, id_projet, "ventes.csv", CSV_VENTES_08)
    contrat = contrats.lire_contrat(racine, id_projet, "ventes")
    contrat["titre"] = "Ventes mensuelles"
    col(contrat, "ca").update(libelle="Chiffre d'affaires", unite="k€")
    contrats.definir_contrat(racine, id_projet, "ventes", contrat)

    projets.ajouter_source(
        racine,
        id_projet,
        "ventes.csv",
        b"ville,mois,ca,marge\nLyon,2026-01,10,1\nLyon,2026-02,10,1\n",
    )

    relu = contrats.lire_contrat(racine, id_projet, "ventes")
    assert relu["titre"] == "Ventes mensuelles"
    assert col(relu, "ca")["libelle"] == "Chiffre d'affaires"
    assert col(relu, "ca")["unite"] == "k€"
    assert col(relu, "marge")["role"] == "mesure"
    assert "cout_livraison" not in [c["nom"] for c in relu["colonnes"]]
    assert relu["colonnes_retirees"] == ["cout_livraison"]


def test_une_relation_dont_une_colonne_a_disparu_est_retiree(racine, monkeypatch):
    # Bug attrapé : une relation confirmée survit au redépôt qui retire sa colonne de départ.
    monkeypatch.setattr(config, "SEUIL_INCLUSION_RELATION", 0.9, raising=False)
    id_projet = creer(racine, "Ventes")
    projets.ajouter_source(
        racine, id_projet, "villes.csv", b"id,nom_ville\n1,Paris\n2,Lyon\n3,Lille\n4,Nantes\n"
    )
    projets.ajouter_source(
        racine,
        id_projet,
        "ventes.csv",
        b"ville_id,mois,ca\n"
        b"1,2026-01,10\n1,2026-02,10\n2,2026-01,20\n2,2026-02,20\n3,2026-01,30\n4,2026-01,30\n",
    )
    relations.definir_relations(racine, id_projet, [relation("confirmee")])

    projets.ajouter_source(racine, id_projet, "ventes.csv", b"ville,ca\nParis,10\nParis,20\n")

    trouvees = [
        r
        for r in relations.lire_relations(racine, id_projet)
        if (r.get("de"), r.get("vers")) == (RELATION["de"], RELATION["vers"])
    ]
    assert trouvees == []


def test_deposer_deux_fois_la_meme_table_la_remplace(racine):
    # Bug attrapé : le second dépôt (« Ventes.csv » donne la même table) crée une seconde source
    # ou garde l'ancien fichier.
    id_projet = creer(racine, "Ventes")
    projets.ajouter_source(racine, id_projet, "ventes.csv", b"ville,ca\nLyon,10\nParis,20\n")

    profil = projets.ajouter_source(racine, id_projet, "Ventes.csv", b"ville,ca\nNice,1\n")

    sources = projets.ouvrir_projet(racine, id_projet)["sources"]
    assert profil["lignes"] == 1
    assert [s["table"] for s in sources] == ["ventes"]
    assert sources[0]["lignes"] == 1
    ecrit = (sources_de(racine, id_projet) / "ventes.csv").read_text("utf-8")
    assert "Nice" in ecrit
    assert "Lyon" not in ecrit


# Spec 39 : projet `inference`, table `donnees`.
PROJET_39 = "inference"
TABLE_39 = "donnees"
CODES_POSTAUX = [75001, 69001, 13001, 33000, 59000, 31000, 44000, 67000, 35000, 34000]
COURRIELS = [f"personne{i}@exemple.fr" for i in range(10)]


def a_longueur(valeurs: Sequence[Any], n: int = 20) -> list[Any]:
    """`valeurs` répétées en rond jusqu'à `n` lignes."""
    return [valeurs[i % len(valeurs)] for i in range(n)]


def deposer_39(racine: Path, colonnes: Mapping[str, Sequence[Any]]) -> dict:
    lignes = list(zip(*colonnes.values(), strict=True))
    return deposer(racine, PROJET_39, TABLE_39, list(colonnes), lignes)


@pytest.fixture
def racine_39(tmp_path: Path) -> Path:
    """Dossier des données, avec le projet `inference` créé."""
    racine = tmp_path / "donnees"
    assert projets.creer_projet(racine, "Inference")["id"] == PROJET_39
    return racine


def test_au_redepot_une_colonne_dont_l_utilisateur_a_change_le_role_garde_son_role(racine_39):
    # Bug attrapé : l'inférence réécrit au redépôt le rôle (ou le libellé) choisi par l'utilisateur,
    # ou n'écrit pas l'origine `utilisateur`. Une colonne nouvelle, elle, est inférée (origine
    # `regle`), et le fait `type_semantique` reste recalculé.
    colonnes = {"cp": a_longueur(CODES_POSTAUX), "ville": a_longueur(["Paris", "Lyon"])}
    deposer_39(racine_39, colonnes)
    contrat = contrats.lire_contrat(racine_39, PROJET_39, TABLE_39)
    assert col(contrat, "cp")["role"] == "dimension"
    assert col(contrat, "cp")["origines"]["role"] == "regle"
    col(contrat, "cp").update(role="identifiant", libelle="Mon code")
    contrats.definir_contrat(racine_39, PROJET_39, TABLE_39, contrat)

    profil = deposer_39(racine_39, {**colonnes, "valeur_x": a_longueur(COURRIELS)})

    relu = contrats.lire_contrat(racine_39, PROJET_39, TABLE_39)
    assert col(relu, "cp")["role"] == "identifiant"
    assert col(relu, "cp")["origines"]["role"] == "utilisateur"
    assert col(relu, "cp")["libelle"] == "Mon code"
    assert col(profil, "cp")["type_semantique"] == "code_postal"
    assert col(relu, "valeur_x")["sensible"] is True
    assert col(relu, "valeur_x")["origines"]["sensible"] == "regle"


def test_les_lignes_en_double_sont_comptees_et_une_ligne_proche_ne_l_est_pas(racine_39):
    # Bug attrapé : doublon compté sur une seule colonne, ou aucun doublon relevé. Lecture de la
    # spec : « le nombre de lignes identiques à une autre » : une paire compte pour 2.
    avec_doublon = deposer_39(
        racine_39, {"ville": ["Paris", "Lyon", "Paris", "Lille"], "ca": [1, 2, 1, 3]}
    )
    assert avec_doublon["lignes_en_double"] == 2

    sans_doublon = deposer_39(
        racine_39, {"ville": ["Paris", "Lyon", "Paris", "Lille"], "ca": [1, 2, 4, 3]}
    )

    assert sans_doublon["lignes_en_double"] == 0


def test_le_redepot_sur_un_profil_d_avant_la_spec_pose_les_champs_nouveaux(projet):
    # Bug attrapé : l'ancien profil (sans les champs de la spec 39) est relu tel quel au redépôt
    # et recopié, donc le nouveau profil n'a ni types ni alertes.
    contenu = csv_de(("ville", "ca"), [("Paris", 1), ("Lyon", 2), ("Paris", 3), ("Lyon", 4)])

    profil = projets.ajouter_source(projet.racine, projet.id, "ventes.csv", contenu)

    assert col(profil, "ville")["alertes"] == []
    assert col(profil, "ville")["type_semantique"] is None
    assert profil["lignes_en_double"] == 0
