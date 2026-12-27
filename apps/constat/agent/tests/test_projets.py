"""Projets, sources, profils, glossaire, mémoire, polarités, aperçu et exemple (`constat.projets`).

Specs 01, 04, 05, 08, 22, 24, 25, 27, 32, 34, 39, 45, 46 et 48, par l'interface publique de
`constat.projets` (et la façade du graphe `projet` quand la spec la vise). Sans modèle ni réseau ;
tout se passe sous `tmp_path`.

Plusieurs tests portent sur des modules voisins (contrat, relations, qualité, inférence, journal)
parce que la couverture les rattache au dépôt d'une source : ils restent ici, regroupés par spec.
"""

import base64
import csv
import hashlib
import io
import itertools
import json
import re
import shutil
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from types import ModuleType
from typing import Any

import openpyxl
import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from constat import (
    automatisations,
    config,
    contrats,
    evenements,
    journal,
    metriques,
    projets,
    relations,
    requetes,
    traces,
    valeurs,
)
from constat.graphe_projet import build_graphe_projet
from constat.projets import ErreurProjet
from constat.requetes import MASQUE

RE_PROJET = re.compile(r"[a-z0-9][a-z0-9-]{0,59}")
RE_TABLE = re.compile(r"[a-z_][a-z0-9_]{0,59}")
CSV_SIMPLE = b"ville,ca\nLyon,10\nParis,20\n"
JOUR = date(2026, 11, 13)


# --- Outils communs -----------------------------------------------------------------------------


@pytest.fixture
def racine(tmp_path: Path) -> Path:
    # Un sous-dossier de `tmp_path`, pour voir toute écriture qui s'en échapperait.
    return tmp_path / "donnees"


def dossier_projet(racine: Path, id_projet: str) -> Path:
    return racine / "projets" / id_projet


def creer(racine: Path, nom: str = "Ventes") -> str:
    return projets.creer_projet(racine, nom)["id"]


def creer_avec_sources(
    racine: Path, nom: str = "Ventes", sources: dict[str, bytes] | None = None
) -> str:
    """Projet neuf (id dérivé du nom) et ses sources, déposées par `ajouter_source`."""
    id_projet = creer(racine, nom)
    for table, contenu in (sources or {}).items():
        projets.ajouter_source(racine, id_projet, f"{table}.csv", contenu)
    return id_projet


def instantane(dossier: Path) -> dict[str, bytes | None]:
    """Chemins (dossiers compris) et octets de tout ce qui est sous `dossier`."""
    return {
        str(p.relative_to(dossier)): (p.read_bytes() if p.is_file() else None)
        for p in sorted(dossier.rglob("*"))
    }


def octets_des_fichiers(dossier: Path) -> dict[str, bytes]:
    """Chemins et octets des seuls fichiers sous `dossier`."""
    return {
        str(p.relative_to(dossier)): p.read_bytes()
        for p in sorted(dossier.rglob("*"))
        if p.is_file()
    }


def fichiers_de(dossier: Path) -> list[Path]:
    return sorted(p for p in dossier.rglob("*") if p.is_file()) if dossier.exists() else []


def colonne(profil: dict, nom: str) -> dict:
    return next(c for c in profil["colonnes"] if c["nom"] == nom)


def csv_lignes(entete: Sequence[str], lignes: Sequence[Sequence[Any]], fin: str = "\r\n") -> bytes:
    f = io.StringIO()
    ecrivain = csv.writer(f, lineterminator=fin)
    ecrivain.writerow(entete)
    ecrivain.writerows(lignes)
    return f.getvalue().encode("utf-8")


def deposer(
    racine: Path,
    id_projet: str,
    table: str,
    entete: Sequence[str],
    lignes: Sequence[Sequence[Any]],
    fin: str = "\r\n",
) -> dict:
    return projets.ajouter_source(
        racine, id_projet, f"{table}.csv", csv_lignes(entete, lignes, fin)
    )


def profil_ecrit(racine: Path, id_projet: str, table: str) -> dict:
    chemin = dossier_projet(racine, id_projet) / "sources" / f"{table}.profil.json"
    return json.loads(chemin.read_text(encoding="utf-8"))


def planter_source(
    dossier: Path, table: str, entete: Sequence[str], lignes: Sequence[Sequence[str]]
):
    """Une source écrite à la main (disposition de la spec 01) : CSV et profil de colonnes texte,
    sans passer par le dépôt (ni inférence ni relations)."""
    sources = dossier / "sources"
    sources.mkdir(parents=True, exist_ok=True)
    (sources / f"{table}.csv").write_bytes(csv_lignes(entete, lignes, "\n"))
    colonnes = [
        {
            "nom": nom,
            "type": "texte",
            "manquants": 0,
            "distincts": len({ligne[i] for ligne in lignes}),
            "exemples": sorted({ligne[i] for ligne in lignes})[:5],
        }
        for i, nom in enumerate(entete)
    ]
    profil = {
        "table": table,
        "fichier": f"{table}.csv",
        "lignes": len(lignes),
        "colonnes": colonnes,
    }
    (sources / f"{table}.profil.json").write_text(json.dumps(profil), encoding="utf-8")


def reussite(sortie: dict[str, Any]) -> Any:
    assert sortie["ok"] is True, sortie
    assert sortie["erreur"] is None
    return sortie["resultat"]


def echec(sortie: dict[str, Any]) -> str:
    assert sortie["ok"] is False, sortie
    assert isinstance(sortie["erreur"], str)
    assert sortie["erreur"].strip()
    return sortie["erreur"]


# --- Création et liste des projets (spec 01) ----------------------------------------------------


def test_creer_projet_derive_un_id_propre_du_nom_et_ecrit_la_fiche(racine):
    fiche = projets.creer_projet(racine, "Ventes Région 2026")

    assert fiche["id"] == "ventes-region-2026"
    assert fiche["nom"] == "Ventes Région 2026"
    sur_disque = json.loads(
        (dossier_projet(racine, "ventes-region-2026") / "projet.json").read_text(encoding="utf-8")
    )
    assert sur_disque == fiche
    assert set(fiche) == {"id", "nom", "cree_le"}
    datetime.fromisoformat(fiche["cree_le"])  # lève si ce n'est pas de l'ISO 8601

    assert projets.creer_projet(racine, "  --Été  &  Hiver !! ")["id"] == "ete-hiver"
    assert projets.creer_projet(racine, "a" * 80)["id"] == "a" * 60

    ids = [creer(racine, "Ventes") for _ in range(3)]
    assert ids == ["ventes", "ventes-2", "ventes-3"]
    assert all((dossier_projet(racine, i) / "projet.json").is_file() for i in ids)

    premier, second = creer(racine, "b" * 80), creer(racine, "b" * 80)
    assert second != premier
    assert RE_PROJET.fullmatch(second), second


@given(nom=st.text(max_size=90))
def test_l_id_derive_d_un_nom_est_vide_ou_un_id_valide_sans_tiret_de_bord(racine, nom):
    id_projet = projets.id_depuis_nom(nom)

    assert re.fullmatch(r"(?:[a-z0-9]+(?:-[a-z0-9]+)*)?", id_projet), id_projet
    assert len(id_projet) <= 60
    if not id_projet:
        with pytest.raises(ErreurProjet):
            projets.creer_projet(racine, nom)
    else:
        fiche = projets.creer_projet(racine, nom)
        assert RE_PROJET.fullmatch(fiche["id"]), fiche["id"]
        assert fiche["nom"] == nom.strip()


def test_creer_projet_refuse_un_nom_sans_lettre_ni_chiffre_sans_rien_ecrire(racine):
    for nom in ["", "   ", "!!!", "--- ---", "\n\t"]:
        with pytest.raises(ErreurProjet) as erreur:
            projets.creer_projet(racine, nom)

        assert str(erreur.value).strip()
        assert fichiers_de(racine) == []


def test_lister_projets_rend_une_liste_vide_sans_dossier_et_trie_par_date_decroissante(racine):
    assert projets.lister_projets(racine) == []

    # Ordre attendu différent de l'ordre de création et de l'ordre alphabétique.
    dates = {
        "Beta": "2026-01-01T09:00:00+00:00",
        "Alpha": "2026-03-01T09:00:00+00:00",
        "Gamma": "2026-02-01T09:00:00+00:00",
    }
    for nom, quand in dates.items():
        chemin = dossier_projet(racine, creer(racine, nom)) / "projet.json"
        fiche = json.loads(chemin.read_text(encoding="utf-8"))
        chemin.write_text(json.dumps({**fiche, "cree_le": quand}), encoding="utf-8")

    fiches = projets.lister_projets(racine)

    assert [f["id"] for f in fiches] == ["alpha", "gamma", "beta"]
    # Spec 69 : la fiche listée porte aussi `nb_supports` et `derniere_activite`.
    attendu = {"id": "alpha", "nom": "Alpha", "cree_le": dates["Alpha"]}
    assert {cle: fiches[0][cle] for cle in attendu} == attendu


# --- Identifiants invalides ou inconnus ---------------------------------------------------------


def planter_faux_projet(dossier: Path) -> None:
    """Un projet complet hors de l'emplacement légitime : un code sans validation le lirait."""
    (dossier / "sources").mkdir(parents=True)
    (dossier / "projet.json").write_text(
        json.dumps({"id": "x", "nom": "X", "cree_le": "2026-01-01T00:00:00+00:00"}),
        encoding="utf-8",
    )
    (dossier / "glossaire.md").write_text("secret", encoding="utf-8")
    (dossier / "memoire.md").write_text("- 2026-01-01 : secret\n", encoding="utf-8")
    (dossier / "sources" / "ventes.csv").write_bytes(CSV_SIMPLE)
    (dossier / "sources" / "ventes.profil.json").write_text("{}", encoding="utf-8")
    (dossier / "marque").mkdir()
    (dossier / "marque" / "marque.json").write_text("{}", encoding="utf-8")


APPELS_PAR_PROJET: dict[str, Callable[[Path, str], object]] = {
    "ouvrir_projet": lambda r, i: projets.ouvrir_projet(r, i),
    "ajouter_source": lambda r, i: projets.ajouter_source(r, i, "ventes.csv", CSV_SIMPLE),
    "supprimer_source": lambda r, i: projets.supprimer_source(r, i, "ventes"),
    "definir_glossaire": lambda r, i: projets.definir_glossaire(r, i, "nouveau"),
    "renommer": lambda r, i: projets.renommer(r, i, "Nouveau nom"),
    "supprimer_projet": lambda r, i: projets.supprimer_projet(r, i, "X"),
    "supprimer_marque": lambda r, i: projets.supprimer_marque(r, i),
    "ajouter_note": lambda r, i: projets.ajouter_note(r, i, "Montants en k€.", jour=JOUR),
    "definir_memoire": lambda r, i: projets.definir_memoire(r, i, "texte"),
    "apercu_source": lambda r, i: projets.apercu_source(r, i, "ventes"),
}
IDS_INVALIDES = ["../x", "../../ailleurs", "ABSOLU", "/etc", "Ventes", "", "a/b", "-x", "a" * 61]


@pytest.mark.parametrize("fonction", list(APPELS_PAR_PROJET))
def test_un_id_de_projet_invalide_ou_inconnu_est_refuse_sans_rien_lire_ni_ecrire(
    racine, tmp_path, fonction
):
    # Des cibles réelles là où mènerait chaque id invalide : sans validation, l'appel réussirait.
    planter_faux_projet(racine / "x")
    planter_faux_projet(tmp_path / "ailleurs")
    for faux in ["Ventes", "-x", "a" * 61, "a/b"]:
        planter_faux_projet(dossier_projet(racine, faux))
    avant = instantane(tmp_path)

    for id_projet in [*IDS_INVALIDES, "inconnu"]:
        if id_projet == "ABSOLU":
            id_projet = str(tmp_path / "ailleurs")
        with pytest.raises(ErreurProjet) as erreur:
            APPELS_PAR_PROJET[fonction](racine, id_projet)

        assert str(erreur.value).strip(), id_projet
        assert str(racine) not in str(erreur.value), id_projet
        assert instantane(tmp_path) == avant, id_projet


@given(id_projet=st.text(max_size=70))
def test_tout_id_hors_de_la_regle_est_refuse_comme_invalide_et_sinon_comme_inconnu(
    racine, id_projet
):
    attendu = "inconnu" if RE_PROJET.fullmatch(id_projet) else "invalide"

    with pytest.raises(ErreurProjet, match=attendu):
        projets.ouvrir_projet(racine, id_projet)

    assert not racine.exists()


# --- Profil d'une source (spec 01, 22, 27) ------------------------------------------------------

# Source de référence du profil : 27 lignes, fréquences de `ville` toutes distinctes.
VILLE_LONGUE = "Communaute-de-communes-du-Grand-Ouest-Atlantique"  # 48 caractères
VILLES_REFERENCE = (
    ["Paris"] * 7 + ["Lyon"] * 6 + ["Lille"] * 5 + [VILLE_LONGUE] * 4 + ["Brest"] * 3 + ["Nice"] * 2
)
CA_REFERENCE = [12.5, 98000, *(100 * i + 0.25 for i in range(1, 21)), 12.5, 98000]
LIGNES_SANS_CA = {2, 9, 19}


def csv_reference() -> bytes:
    lignes = ["ville,ca,date,actif"]
    valeurs_ca = iter(CA_REFERENCE)
    for i, ville in enumerate(VILLES_REFERENCE):
        ca = "" if i in LIGNES_SANS_CA else repr(next(valeurs_ca))
        actif = "true" if i % 2 == 0 else "false"
        lignes.append(f"{ville},{ca},2026-01-{i + 1:02d},{actif}")
    return ("\n".join(lignes) + "\n").encode("utf-8")


def test_le_profil_d_une_source_donne_ses_faits_par_colonne_et_s_ecrit_tel_que_rendu(racine):
    id_projet = creer(racine)

    profil = projets.ajouter_source(racine, id_projet, "Ventes 2026.csv", csv_reference())

    assert profil["table"] == "ventes_2026"
    assert profil["fichier"] == "Ventes 2026.csv"
    assert profil["lignes"] == 27
    assert [c["nom"] for c in profil["colonnes"]] == ["ville", "ca", "date", "actif"]
    types = {c["nom"]: c["type"] for c in profil["colonnes"]}
    assert types == {"ville": "texte", "ca": "nombre", "date": "date", "actif": "booleen"}
    ca = colonne(profil, "ca")
    assert (ca["manquants"], ca["distincts"], ca["min"], ca["max"]) == (3, 22, 12.5, 98000)
    assert ca["moyenne"] == 9043  # 217030 / 24 = 9042.9166..., à 4 chiffres significatifs
    ville = colonne(profil, "ville")
    assert (ville["manquants"], ville["distincts"]) == (0, 6)
    assert sorted(ville["exemples"]) == sorted(
        ["Paris", "Lyon", "Lille", VILLE_LONGUE[:40], "Brest"]
    )
    jour = colonne(profil, "date")
    assert (jour["distincts"], jour["min"], jour["max"]) == (27, "2026-01-01", "2026-01-27")
    for c in profil["colonnes"]:
        assert ("exemples" in c) == (c["type"] == "texte"), c
        assert ("moyenne" in c) == (c["type"] == "nombre"), c

    # Spec 27 : le compte rendu du dépôt est rendu avec le profil, jamais écrit ni rouvert.
    assert "compte_rendu" in profil
    sans_compte_rendu = {k: v for k, v in profil.items() if k != "compte_rendu"}
    sources = dossier_projet(racine, id_projet) / "sources"
    assert profil_ecrit(racine, id_projet, "ventes_2026") == sans_compte_rendu
    assert (sources / "ventes_2026.csv").is_file()
    assert projets.ouvrir_projet(racine, id_projet)["sources"] == [sans_compte_rendu]


def test_le_depot_ecrit_l_empreinte_sha256_du_csv_normalise_et_la_date_en_iso_8601_utc(racine):
    id_projet = creer(racine)
    avant = datetime.now(UTC).replace(microsecond=0)

    profil = projets.ajouter_source(racine, id_projet, "ventes.csv", CSV_SIMPLE)

    csv_range = dossier_projet(racine, id_projet) / "sources" / "ventes.csv"
    assert re.fullmatch(r"[0-9a-f]{64}", profil["empreinte"]), profil.get("empreinte")
    assert profil["empreinte"] == hashlib.sha256(csv_range.read_bytes()).hexdigest()
    depose_le = datetime.fromisoformat(profil["depose_le"])
    assert depose_le.utcoffset() is not None
    assert depose_le.utcoffset().total_seconds() == 0  # type: ignore[union-attr]
    assert avant <= depose_le <= datetime.now(UTC)
    ecrit = profil_ecrit(racine, id_projet, "ventes")
    assert (ecrit["empreinte"], ecrit["depose_le"]) == (profil["empreinte"], profil["depose_le"])


def test_un_profil_sans_empreinte_en_recoit_une_a_l_ouverture_du_projet(racine):
    id_projet = creer(racine)
    projets.ajouter_source(racine, id_projet, "ventes.csv", CSV_SIMPLE)
    chemin = dossier_projet(racine, id_projet) / "sources" / "ventes.profil.json"
    ancien = json.loads(chemin.read_text(encoding="utf-8"))
    for cle in ("empreinte", "depose_le"):
        ancien.pop(cle)
    chemin.write_text(json.dumps(ancien, ensure_ascii=False), encoding="utf-8")

    (profil,) = projets.ouvrir_projet(racine, id_projet)["sources"]

    csv_range = dossier_projet(racine, id_projet) / "sources" / "ventes.csv"
    assert profil["empreinte"] == hashlib.sha256(csv_range.read_bytes()).hexdigest()


# --- Formats, séparateurs, encodages (spec 01, 21) ----------------------------------------------

CSV_FRANCAIS = (
    "ville;jour;ca;actif;note\n"
    "Paris;2026-01-15;1 234,5;true;Très bien\n"
    "Lyon;2026-02-01;310;false;\n"
    "Lille;2026-03-10;180,25;true;Bien\n"
).encode()

PROFIL_CSV_AVANT = {
    "table": "ventes",
    "fichier": "ventes.csv",
    "lignes": 3,
    "cle_unique": True,
    "colonnes": [
        {
            "nom": "ville",
            "type": "texte",
            "manquants": 0,
            "distincts": 3,
            "exemples": ["Lille", "Lyon", "Paris"],
        },
        {
            "nom": "jour",
            "type": "date",
            "manquants": 0,
            "distincts": 3,
            "min": "2026-01-15",
            "max": "2026-03-10",
            "grain_temps": "jour",
        },
        {
            "nom": "ca",
            "type": "nombre",
            "manquants": 0,
            "distincts": 3,
            "min": 180.25,
            "max": 1234.5,
            "moyenne": 574.9,
            "polarite": None,
            "polarite_a_confirmer": False,
        },
        {"nom": "actif", "type": "booleen", "manquants": 0, "distincts": 2},
        {
            "nom": "note",
            "type": "texte",
            "manquants": 1,
            "distincts": 2,
            "exemples": ["Bien", "Très bien"],
        },
    ],
}

PROFIL_TSV_AVANT = {
    "table": "stocks",
    "fichier": "stocks.tsv",
    "lignes": 2,
    "cle_unique": True,
    "colonnes": [
        {
            "nom": "ville",
            "type": "texte",
            "manquants": 0,
            "distincts": 2,
            "exemples": ["Lyon", "Paris"],
        },
        {
            "nom": "ca",
            "type": "nombre",
            "manquants": 0,
            "distincts": 2,
            "min": 310,
            "max": 420,
            "moyenne": 365,
            "polarite": None,
            "polarite_a_confirmer": False,
        },
    ],
}

CLES_DU_DEPOT = {"empreinte", "depose_le"}
INFERENCE_SOURCE = {"lignes_en_double", "dependances", "derivees"}
INFERENCE_COLONNE = {"type_semantique", "alertes"}


def hors_depot(profil: dict) -> dict:
    """Le profil sans les clés du dépôt (spec 22), le compte rendu (spec 27) ni les champs de
    l'inférence (spec 39), qui doivent y figurer : il reste les champs d'avant."""
    assert set(profil) >= CLES_DU_DEPOT | INFERENCE_SOURCE, profil
    for c in profil["colonnes"]:
        assert set(c) >= INFERENCE_COLONNE, c
    ecartes = CLES_DU_DEPOT | INFERENCE_SOURCE | {"compte_rendu"}
    reste = {k: v for k, v in profil.items() if k not in ecartes}
    reste["colonnes"] = [
        {k: v for k, v in c.items() if k not in INFERENCE_COLONNE} for c in profil["colonnes"]
    ]
    return reste


def test_le_depot_d_un_csv_a_point_virgule_rend_exactement_le_profil_d_avant(racine):
    # Bug attrapé : les CSV passent eux aussi par le connecteur (clé `origine` ajoutée, nombres
    # français ou dates lus autrement).
    id_projet = creer(racine)

    profil = projets.ajouter_source(racine, id_projet, "ventes.csv", CSV_FRANCAIS)

    assert hors_depot(profil) == PROFIL_CSV_AVANT
    assert "origine" not in profil
    assert hors_depot(profil_ecrit(racine, id_projet, "ventes")) == PROFIL_CSV_AVANT


def test_le_depot_d_un_tsv_rend_exactement_le_profil_d_avant_et_le_range_en_csv(racine):
    # Bug attrapé : le `.tsv` est confondu avec un format converti et gagne `origine`.
    id_projet = creer(racine)

    profil = projets.ajouter_source(
        racine, id_projet, "stocks.tsv", b"ville\tca\nParis\t420\nLyon\t310\n"
    )

    assert hors_depot(profil) == PROFIL_TSV_AVANT
    assert (dossier_projet(racine, id_projet) / "sources" / "stocks.csv").is_file()


def test_un_fichier_est_lu_en_utf8_avec_ou_sans_bom_sinon_en_windows_1252_et_range_en_utf8(racine):
    id_projet = creer(racine)
    texte = "ville,ca\nMontréal,10\nQuébec,20\n"

    cp1252 = projets.ajouter_source(racine, id_projet, "villes.csv", texte.encode("cp1252"))
    ecrit = (dossier_projet(racine, id_projet) / "sources" / "villes.csv").read_bytes()
    utf8 = projets.ajouter_source(racine, id_projet, "utf8.csv", texte.encode())
    bom = projets.ajouter_source(racine, id_projet, "bom.csv", b"\xef\xbb\xbfville,ca\nLyon,1\n")

    assert sorted(colonne(cp1252, "ville")["exemples"]) == ["Montréal", "Québec"]
    assert "Montréal" in ecrit.decode("utf-8")
    assert sorted(colonne(utf8, "ville")["exemples"]) == ["Montréal", "Québec"]
    assert [c["nom"] for c in bom["colonnes"]] == ["ville", "ca"]


def test_le_nom_de_table_est_derive_et_assaini_du_nom_de_fichier(racine):
    id_projet = creer(racine)
    sources = dossier_projet(racine, id_projet) / "sources"

    for nom_fichier, table in [
        ("2026.csv", "t_2026"),
        ("  Été -- Région Nord !.csv", "ete_region_nord"),
        ("VENTES.TSV", "ventes"),
    ]:
        contenu = CSV_SIMPLE.replace(b",", b"\t") if nom_fichier.endswith("TSV") else CSV_SIMPLE

        profil = projets.ajouter_source(racine, id_projet, nom_fichier, contenu)

        assert profil["table"] == table
        assert (sources / f"{table}.csv").is_file()
        assert (sources / f"{table}.profil.json").is_file()


def test_un_nom_de_fichier_avec_chemin_n_ecrit_rien_hors_de_sources(racine, tmp_path):
    id_projet = creer(racine)
    sources = dossier_projet(racine, id_projet) / "sources"

    def hors_sources() -> dict[str, bytes | None]:
        return {
            k: v
            for k, v in instantane(tmp_path).items()
            if not k.startswith("donnees/projets/ventes/sources")
        }

    for nom_fichier in ["../../evil.csv", "../evil.csv", "sous/../../evil.csv", "ABSOLU"]:
        if nom_fichier == "ABSOLU":
            nom_fichier = str(tmp_path / "evil.csv")
        avant = hors_sources()
        try:
            profil = projets.ajouter_source(racine, id_projet, nom_fichier, CSV_SIMPLE)
        except ErreurProjet:
            profil = None

        assert hors_sources() == avant, nom_fichier
        if profil is not None:  # assaini plutôt que refusé : la table reste un nom propre
            assert RE_TABLE.fullmatch(profil["table"])
            assert (sources / f"{profil['table']}.csv").is_file()


def classeur_xlsx() -> bytes:
    """Un vrai classeur : un contenu lisible ne doit pas faire accepter une extension refusée."""
    wb = openpyxl.Workbook()
    ws = wb.active
    assert ws is not None
    for ligne in [["ville", "ca"], ["Paris", 150], ["Lyon", 110]]:
        ws.append(ligne)
    sortie = io.BytesIO()
    wb.save(sortie)
    return sortie.getvalue()


def test_une_extension_non_prise_en_charge_est_refusee_sans_rien_ecrire(racine):
    id_projet = creer(racine)
    dossier = dossier_projet(racine, id_projet)
    avant = octets_des_fichiers(dossier)

    # Bug attrapé : `.xlsm` (macros) ou `.xls` accepté parce que son contenu se lit comme un
    # `.xlsx`, ou refus sans dire quoi faire.
    for extension in [".xls", ".xlsm", ".xlsb", ".ods"]:
        with pytest.raises(ErreurProjet) as erreur:
            projets.ajouter_source(racine, id_projet, f"ventes{extension}", classeur_xlsx())
        assert "enregistre en .xlsx ou .csv" in str(erreur.value).lower(), extension
    for nom_fichier in ["ventes.json", "ventes", "ventes.csv.exe"]:
        with pytest.raises(ErreurProjet, match="Format non pris en charge"):
            projets.ajouter_source(racine, id_projet, nom_fichier, CSV_SIMPLE)

    assert octets_des_fichiers(dossier) == avant
    assert fichiers_de(dossier / "sources") == []


def test_un_fichier_vide_ou_sans_ligne_de_donnees_est_refuse_sans_rien_ecrire(racine):
    id_projet = creer(racine)

    for contenu in [b"", b"ville,ca\n", b"ville,ca"]:
        with pytest.raises(ErreurProjet) as erreur:
            projets.ajouter_source(racine, id_projet, "ventes.csv", contenu)

        assert str(erreur.value).strip()
        assert fichiers_de(dossier_projet(racine, id_projet) / "sources") == []


def gros_csv() -> bytes:
    """Environ 1,6 Mo : au-delà de 1 Mo, qu'on compte 10^6 ou 2^20 octets."""
    return b"code,libelle\n" + b"123456,abcdefgh\n" * 100_000


def test_la_taille_d_une_source_est_bornee_par_max_source_mo_lu_a_l_appel(racine, monkeypatch):
    accepte = creer(racine, "Accepte")
    assert projets.ajouter_source(racine, accepte, "gros.csv", gros_csv())["lignes"] == 100_000

    # Limite réduite plutôt qu'un fichier de 20 Mo : elle doit être lue au moment de l'appel.
    monkeypatch.setattr(config, "MAX_SOURCE_MO", 1)
    refuse = creer(racine, "Refuse")
    with pytest.raises(ErreurProjet) as erreur:
        projets.ajouter_source(racine, refuse, "gros.csv", gros_csv())

    assert str(erreur.value).strip()
    assert fichiers_de(dossier_projet(racine, refuse) / "sources") == []


def test_le_nombre_de_colonnes_est_borne_par_max_colonnes(racine, monkeypatch):
    monkeypatch.setattr(config, "MAX_COLONNES", 3)
    accepte, refuse = creer(racine, "Accepte"), creer(racine, "Refuse")

    profil = projets.ajouter_source(racine, accepte, "large.csv", b"a,b,c\n1,2,3\n")
    with pytest.raises(ErreurProjet) as erreur:
        projets.ajouter_source(racine, refuse, "large.csv", b"a,b,c,d\n1,2,3,4\n")

    assert len(profil["colonnes"]) == 3
    assert str(erreur.value).strip()
    assert fichiers_de(dossier_projet(racine, refuse) / "sources") == []


def test_un_projet_accepte_vingt_sources_refuse_la_vingt_et_unieme_et_permet_un_remplacement(
    racine,
):
    # Les 19 premières sources sont écrites à la main, chacune avec une colonne de nom unique :
    # le plafond compte les profils, et aucune relation n'est à calculer entre elles (un dépôt
    # réel de chacune coûterait des secondes). La vingtième, la refusée et le remplacement
    # passent par le dépôt, au plafond par défaut.
    assert config.MAX_SOURCES_PAR_PROJET == 20
    id_projet = creer(racine)
    dossier = dossier_projet(racine, id_projet)
    for i in range(1, 20):
        planter_source(dossier, f"source_{i}", [f"c_{i}"], [["x"]])

    projets.ajouter_source(racine, id_projet, "source_0.csv", CSV_SIMPLE)
    assert len(projets.ouvrir_projet(racine, id_projet)["sources"]) == 20

    with pytest.raises(ErreurProjet) as erreur:
        projets.ajouter_source(racine, id_projet, "source_20.csv", CSV_SIMPLE)

    assert str(erreur.value).strip()
    assert len(projets.ouvrir_projet(racine, id_projet)["sources"]) == 20
    assert not (dossier / "sources" / "source_20.csv").exists()

    profil = projets.ajouter_source(racine, id_projet, "source_0.csv", b"ville,ca\nNice,1\n")

    assert profil["lignes"] == 1
    assert len(projets.ouvrir_projet(racine, id_projet)["sources"]) == 20


# --- Suppression d'une source -------------------------------------------------------------------


def test_supprimer_source_retire_la_source_et_son_profil_et_refuse_une_source_inconnue(racine):
    id_projet = creer(racine)
    projets.ajouter_source(racine, id_projet, "ventes.csv", CSV_SIMPLE)
    projets.ajouter_source(racine, id_projet, "clients.csv", CSV_SIMPLE)

    with pytest.raises(ErreurProjet) as erreur:
        projets.supprimer_source(racine, id_projet, "stocks")
    assert str(erreur.value).strip()
    assert len(projets.ouvrir_projet(racine, id_projet)["sources"]) == 2

    assert projets.supprimer_source(racine, id_projet, "ventes") is None

    sources = dossier_projet(racine, id_projet) / "sources"
    assert not (sources / "ventes.csv").exists()
    assert not (sources / "ventes.profil.json").exists()
    assert [s["table"] for s in projets.ouvrir_projet(racine, id_projet)["sources"]] == ["clients"]


def test_supprimer_source_refuse_un_nom_de_table_invalide_sans_rien_effacer(racine, tmp_path):
    id_projet = creer(racine)
    dossier = dossier_projet(racine, id_projet)
    (dossier / "victime.csv").write_bytes(CSV_SIMPLE)
    (dossier / "victime.profil.json").write_text("{}", encoding="utf-8")
    (dossier / "sources").mkdir(exist_ok=True)
    (dossier / "sources" / "Ventes.csv").write_bytes(CSV_SIMPLE)
    (dossier / "sources" / "Ventes.profil.json").write_text("{}", encoding="utf-8")
    avant = instantane(tmp_path)

    for table in ["../victime", "Ventes", "/etc/passwd", "", "ventes/../x"]:
        with pytest.raises(ErreurProjet):
            projets.supprimer_source(racine, id_projet, table)

        assert instantane(tmp_path) == avant, table


# --- Glossaire et termes (spec 01, 08, 26) ------------------------------------------------------


def test_definir_glossaire_remplace_le_texte_rendu_a_l_ouverture(racine):
    id_projet = creer(racine)
    projets.definir_glossaire(racine, id_projet, "ancien")
    texte = "# Termes\n\n- **CA net** : chiffre d'affaires hors taxes, après remises.\n"

    assert projets.definir_glossaire(racine, id_projet, texte) is None

    assert projets.ouvrir_projet(racine, id_projet)["glossaire"] == texte
    assert (dossier_projet(racine, id_projet) / "glossaire.md").read_text("utf-8") == texte


def test_la_limite_du_glossaire_compte_des_caracteres_et_garde_l_ancien_texte(racine, monkeypatch):
    monkeypatch.setattr(config, "MAX_GLOSSAIRE_CARACTERES", 10)
    id_projet = creer(racine)
    projets.definir_glossaire(racine, id_projet, "é" * 10)  # 20 octets, 10 caractères

    with pytest.raises(ErreurProjet) as erreur:
        projets.definir_glossaire(racine, id_projet, "é" * 11)

    assert str(erreur.value).strip()
    assert projets.ouvrir_projet(racine, id_projet)["glossaire"] == "é" * 10


def test_les_plafonds_par_defaut_du_glossaire_de_la_memoire_et_d_une_note(projet):
    projets.definir_glossaire(projet.racine, projet.id, "a" * 8000)
    with pytest.raises(ErreurProjet):
        projets.definir_glossaire(projet.racine, projet.id, "a" * 8001)

    projets.definir_memoire(projet.racine, projet.id, "a" * 4000)
    with pytest.raises(ErreurProjet):
        projets.definir_memoire(projet.racine, projet.id, "a" * 4001)
    assert projets.lire_memoire(projet.racine, projet.id) == "a" * 4000

    projets.definir_memoire(projet.racine, projet.id, "")
    note = "é" * 300  # 600 octets : la limite compte des caractères
    assert projets.ajouter_note(projet.racine, projet.id, note, jour=JOUR).strip() == (
        f"- 2026-11-13 : {note}"
    )
    avant = (projet.dossier / "memoire.md").read_bytes()
    with pytest.raises(ErreurProjet):
        projets.ajouter_note(projet.racine, projet.id, "é" * 301, jour=JOUR)
    assert (projet.dossier / "memoire.md").read_bytes() == avant


CSV_VENTES_08 = (
    b"ville,mois,ca,cout_livraison\n"
    b"Paris,2026-01,150,12\n"
    b"Paris,2026-02,150,14\n"
    b"Lyon,2026-01,100,12\n"
    b"Lyon,2026-02,110,9\n"
    b"Lille,2026-01,60,9\n"
    b"Lille,2026-02,60,14\n"
)
TERME_08 = {
    "terme": "Panier moyen marqueur-terme-pqw",
    "definition": "CA divisé par le nombre de commandes",
    "synonymes": ["ticket moyen"],
    "formule": "sum(ca) / count(*)",
    "colonnes": ["ventes.ca"],
}


def test_definir_termes_rend_les_termes_garde_les_notes_et_refuse_une_colonne_liee_inconnue(
    racine,
):
    id_projet = creer_avec_sources(racine, sources={"ventes": CSV_VENTES_08})
    projets.definir_glossaire(racine, id_projet, "Montants en milliers d'euros.")

    projets.definir_termes(racine, id_projet, [TERME_08])

    ouvert = projets.ouvrir_projet(racine, id_projet)
    assert ouvert["termes"] == [TERME_08]
    assert ouvert["glossaire"] == "Montants en milliers d'euros."

    dossier = dossier_projet(racine, id_projet)
    avant = octets_des_fichiers(dossier)
    for inconnue in ["ventes.marge", "clients.ca", "ca"]:
        with pytest.raises(ErreurProjet):
            projets.definir_termes(racine, id_projet, [{**TERME_08, "colonnes": [inconnue]}])

        assert octets_des_fichiers(dossier) == avant, inconnue


def test_un_terme_sans_definition_est_accepte_par_l_action_definir_termes(projet):
    # Bug attrapé : un synonyme importé (terme neuf, définition vide) refusé par le serveur.
    graphe = build_graphe_projet(projet.racine)
    termes = [
        {"terme": "CA", "definition": "", "synonymes": ["chiffre d'affaires"], "colonnes": []},
        {"terme": "Marge", "synonymes": [], "colonnes": []},
    ]

    enregistres = reussite(
        graphe.invoke({"action": "definir_termes", "projet": projet.id, "termes": termes})
    )

    assert [t["definition"] for t in enregistres] == ["", ""]
    assert enregistres[0]["synonymes"] == ["chiffre d'affaires"]


@pytest.mark.parametrize("double", ["Canal", "canal", "  CANAL ", "Canal\u00a0"])
def test_definir_termes_refuse_deux_fois_le_meme_terme_et_le_nomme(projet, double):
    # Bug attrapé : « Canal » et « canal » enregistrés sans message, avec deux définitions.
    projets.definir_termes(projet.racine, projet.id, [{"terme": "Canal"}])
    avant = projets.ouvrir_projet(projet.racine, projet.id)["termes"]

    with pytest.raises(ErreurProjet, match=f"« {double.strip()} »"):
        projets.definir_termes(projet.racine, projet.id, [*avant, {"terme": double}])

    assert projets.ouvrir_projet(projet.racine, projet.id)["termes"] == avant


@pytest.mark.parametrize(
    ("enregistres", "recus"),
    [
        pytest.param("CA,ca,Marge", "CA,ca,Marge,Panier", id="ajouter un autre terme"),
        pytest.param("CA,ca,Marge", "CA,ca", id="supprimer un autre terme"),
        pytest.param("CA,ca,Marge,marge", "CA,Marge,marge", id="deux paires, supprimer"),
        pytest.param("CA,ca,Marge,marge", "CA,Autre,Marge,marge", id="deux paires, renommer"),
        pytest.param("CA,ca,Ca", "CA,Ca", id="triple, supprimer"),
    ],
)
def test_un_ancien_glossaire_a_doublons_se_corrige_un_terme_a_la_fois(projet, enregistres, recus):
    # Bug attrapé : avec deux paires ou un triple, aucun geste ne passe, pas même celui qui corrige.
    fichier = projet.racine / "projets" / projet.id / "glossaire.json"
    fichier.write_text(json.dumps([{"terme": t} for t in enregistres.split(",")]), encoding="utf-8")

    projets.definir_termes(projet.racine, projet.id, [{"terme": t} for t in recus.split(",")])

    ecrits = projets.ouvrir_projet(projet.racine, projet.id)["termes"]
    assert [t["terme"] for t in ecrits] == recus.split(",")


@pytest.mark.parametrize("recus", ["CA,ca,CA ", "CA,ca,Marge,marge"])
def test_un_ancien_glossaire_a_doublons_n_en_accepte_pas_un_de_plus(projet, recus):
    # Bug attrapé : un glossaire déjà en faute laisse entrer tous les doublons suivants.
    fichier = projet.racine / "projets" / projet.id / "glossaire.json"
    fichier.write_text(json.dumps([{"terme": t} for t in ("CA", "ca", "Marge")]), encoding="utf-8")

    with pytest.raises(ErreurProjet, match="déjà au glossaire"):
        projets.definir_termes(projet.racine, projet.id, [{"terme": t} for t in recus.split(",")])


VENTES_26_ENTETE = (
    "ville",
    "statut",
    "montant_ht",
    "montant_ttc",
    "marge",
    "client_id",
    "remise_max",
    "salaire",
    "mois",
)
VENTES_26: list[tuple[Any, ...]] = [
    ("Paris", "livree", 100, 120, 30, 1, 5, 2000, "2026-01"),
    ("Paris", "annulee", 50, 60, 10, 2, 5, 2100, "2026-01"),
    ("Lyon", "livree", 80, 96, 20, 3, 2, 2200, "2026-02"),
    ("Lyon", "livree", 70, 84, 25, 3, 2, 2300, "2026-02"),
    ("Lille", "annulee", 40, 48, 5, 4, 1, 2400, "2026-03"),
    ("Lille", "livree", 60, 72, 15, 5, 1, 2500, "2026-03"),
]
STOCKS_26_ENTETE = ("date", "entrepot", "stock", "taux_rupture", "ca")
STOCKS_26: list[tuple[Any, ...]] = [
    ("2026-01-01", "Nord", 120, 0.05, 10),
    ("2026-01-01", "Sud", 80, 0.10, 10),
    ("2026-02-01", "Nord", 110, 0.04, 20),
    ("2026-02-01", "Sud", 90, 0.12, 20),
    ("2026-03-01", "Nord", 130, 0.03, 30),
    ("2026-03-01", "Sud", 70, 0.15, 30),
]
COMMANDES_26: list[tuple[Any, ...]] = [("Paris", 10), ("Lyon", 20), ("Lille", 30), ("Nantes", 40)]
METRIQUE_26 = {
    "id": "ca_net",
    "libelle": "CA net",
    "description": "Description marqueur-description-26.",
    "table": "ventes",
    "expression": "sum(montant_ht)",
    "filtre": "statut = 'livree'",
    "unite": "k€",
    "polarite": "HIGHER_IS_BETTER",
    "synonymes": ["CA livré"],
}
TERME_26 = {
    "terme": "Chiffre net",
    "definition": "Ventes livrées hors taxes",
    "synonymes": [],
    "formule": "",
    "colonnes": ["ventes.montant_ht"],
}


def test_definir_termes_refuse_un_terme_lie_a_une_metrique_inconnue_et_n_ecrit_rien(racine):
    # Bug attrapé : `metrique` copié sans contrôle (un lien mort), ou terme valide écrit avant le
    # refus du suivant.
    id_projet = creer(racine, "Ventes métriques")
    deposer(racine, id_projet, "ventes", VENTES_26_ENTETE, VENTES_26, "\n")
    deposer(racine, id_projet, "stocks", STOCKS_26_ENTETE, STOCKS_26, "\n")
    deposer(racine, id_projet, "commandes", ("ville", "montant_ht"), COMMANDES_26, "\n")
    metriques.definir(racine, id_projet, [METRIQUE_26])
    projets.definir_termes(racine, id_projet, [TERME_26])
    avant = projets.ouvrir_projet(racine, id_projet)["termes"]

    with pytest.raises(ErreurProjet) as erreur:
        projets.definir_termes(
            racine,
            id_projet,
            [{**TERME_26, "terme": "Autre"}, {**TERME_26, "metrique": "inconnue_26"}],
        )

    assert "inconnue_26" in str(erreur.value)
    assert projets.ouvrir_projet(racine, id_projet)["termes"] == avant


# --- Ouverture d'un projet ----------------------------------------------------------------------


def test_ouvrir_un_projet_neuf_rend_sa_fiche_sans_source_terme_relation_glossaire_ni_support(
    racine,
):
    fiche = projets.creer_projet(racine, "Ventes")

    ouvert = projets.ouvrir_projet(racine, fiche["id"])

    # Les specs suivantes ajoutent des clés : seul le socle de la spec 01 est figé.
    attendu = {**fiche, "sources": [], "glossaire": "", "supports": []}
    assert {cle: ouvert[cle] for cle in attendu} == attendu
    assert ouvert["termes"] == []
    assert ouvert["relations"] == []


def test_ouvrir_un_projet_d_avant_les_specs_rend_des_valeurs_vides_et_son_contrat_prerempli(
    projet,
):
    # Projet écrit à la main : ni contrat, ni journal, ni marque, ni mémoire, ni automatisation.
    # Bug attrapé : clé absente ou `None` pour un projet ancien, l'interface plante.
    assert evenements.lire(projet.racine, projet.id) == []
    assert automatisations.lister(projet.racine, projet.id) == []
    assert projets.lire_memoire(projet.racine, projet.id) == ""

    ouvert = projets.ouvrir_projet(projet.racine, projet.id)

    assert [s["table"] for s in ouvert["sources"]] == ["ventes"]
    assert ouvert["termes"] == []
    assert ouvert["relations"] == []
    assert ouvert["evenements"] == []
    assert "marque" in ouvert
    assert ouvert["marque"] is None
    assert ouvert["memoire"] == ""
    assert set(ouvert["contrats"]) == {"ventes"}
    assert ouvert["contrats"]["ventes"]["contrat"] == contrats.lire_contrat(
        projet.racine, projet.id, "ventes"
    )
    assert ouvert["contrats"]["ventes"]["completude"] == 0

    (projet.dossier / "memoire.md").write_text("- 2026-11-13 : Montants en k€.\n", "utf-8")
    assert projets.ouvrir_projet(projet.racine, projet.id)["memoire"].strip() == (
        "- 2026-11-13 : Montants en k€."
    )


# --- Contrat, polarités et relations au dépôt (spec 05, 08) -------------------------------------


def test_le_profil_renvoye_par_le_depot_ne_change_pas_de_forme(racine):
    id_projet = creer_avec_sources(racine)

    profil_depose = projets.ajouter_source(racine, id_projet, "ventes.csv", CSV_VENTES_08)

    # Spec 22 : `empreinte` et `depose_le` s'ajoutent ; spec 25 : `cle_unique` s'ajoute (le fait
    # que la clé proposée est unique). Le contrat n'entre toujours pas. Spec 27 : le dépôt rend
    # en plus `compte_rendu` (dérive et tests), que le profil écrit ne porte pas. Spec 39 : les
    # faits de l'inférence s'ajoutent (`lignes_en_double`, `dependances`, `derivees` pour la source ;
    # `type_semantique` et `alertes` par colonne) ; le contrat n'entre toujours pas.
    assert set(profil_depose) == {
        "table",
        "fichier",
        "lignes",
        "colonnes",
        "empreinte",
        "depose_le",
        "cle_unique",
        "compte_rendu",
        "lignes_en_double",
        "dependances",
        "derivees",
    }
    for c in profil_depose["colonnes"]:
        assert not {"libelle", "role", "agregation", "sensible", "unite"} & set(c), c
        assert {"type_semantique", "alertes"} <= set(c), c


def test_le_depot_ecrit_le_contrat_prerempli_a_cote_du_profil_avec_une_completude_nulle(racine):
    id_projet = creer_avec_sources(racine, sources={"ventes": CSV_VENTES_08})

    assert (dossier_projet(racine, id_projet) / "sources" / "ventes.contrat.json").is_file()
    contrat = contrats.lire_contrat(racine, id_projet, "ventes")
    assert [c["nom"] for c in contrat["colonnes"]] == ["ville", "mois", "ca", "cout_livraison"]
    assert contrat["colonnes_retirees"] == []
    assert projets.ouvrir_projet(racine, id_projet)["contrats"]["ventes"]["completude"] == 0


def test_au_depot_un_nombre_entier_tout_distinct_au_nom_ordinaire_reste_une_mesure(racine):
    id_projet = creer_avec_sources(
        racine, sources={"ventes": b"ville,ca\nLyon,10\nLyon,20\nNice,30\n"}
    )

    contrat = contrats.lire_contrat(racine, id_projet, "ventes")

    assert colonne(contrat, "ca")["role"] == "mesure"


def test_une_polarite_decidee_passe_au_nouveau_depot_et_une_polarite_a_confirmer_non(racine):
    id_projet = creer_avec_sources(racine, sources={"ventes": CSV_VENTES_08})
    projets.definir_polarite(racine, id_projet, "ventes", "ca", "LOWER_IS_BETTER")
    projets.enregistrer_polarites(
        racine, id_projet, "ventes", {"cout_livraison": ("NEUTRAL_CATEGORICAL", True)}
    )

    depose = projets.ajouter_source(racine, id_projet, "ventes.csv", CSV_VENTES_08)

    assert colonne(depose, "ca")["polarite"] == "LOWER_IS_BETTER"
    assert colonne(depose, "ca")["polarite_a_confirmer"] is False
    assert colonne(depose, "cout_livraison")["polarite"] is None
    assert colonne(profil_ecrit(racine, id_projet, "ventes"), "ca")["polarite"] == "LOWER_IS_BETTER"


CSV_VILLES_08 = b"id,nom_ville\n1,Paris\n2,Lyon\n3,Lille\n4,Nantes\n"
CSV_VENTES_VILLES_08 = (
    b"ville_id,mois,ca\n"
    b"1,2026-01,10\n1,2026-02,10\n2,2026-01,20\n2,2026-02,20\n3,2026-01,30\n4,2026-01,30\n"
)
RELATION_08 = {"de": "ventes.ville_id", "vers": "villes.id"}


def test_la_relation_proposee_au_depot_est_enregistree_et_retiree_avec_sa_source(
    racine, monkeypatch
):
    # Bug visé : la relation confirmée reste dans le contexte et invite à joindre une table absente.
    monkeypatch.setattr(config, "SEUIL_INCLUSION_RELATION", 0.9, raising=False)
    id_projet = creer_avec_sources(
        racine, sources={"villes": CSV_VILLES_08, "ventes": CSV_VENTES_VILLES_08}
    )

    enregistrees = relations.lire_relations(racine, id_projet)
    assert [
        r for r in enregistrees if r["de"] == "ventes.ville_id" and r["vers"] == "villes.id"
    ] == [{**RELATION_08, "cardinalite": "n-1", "statut": "proposee"}]

    relations.definir_relations(
        racine, id_projet, [{**RELATION_08, "cardinalite": "n-1", "statut": "confirmee"}]
    )
    projets.supprimer_source(racine, id_projet, "villes")

    assert relations.lire_relations(racine, id_projet) == []


@pytest.fixture
def graphe_a_confirmer(faux_classifieur, racine, monkeypatch):
    """Projet `ventes` déposé par le graphe avec `ca` à confirmer (confiance 0,4)."""
    monkeypatch.setattr(config, "SEUIL_HORS_SUJET", 0.15, raising=False)
    monkeypatch.setattr(config, "MIN_CARACTERES_GARDE", 12, raising=False)
    monkeypatch.setattr(config, "SEUIL_CONFIANCE_POLARITE", 0.6, raising=False)
    monkeypatch.setattr(config, "DECISIONS_ACTIVES", True, raising=False)
    classifieur = faux_classifieur(
        polarites={"ca": "HIGHER_IS_BETTER", "cout_transport": "LOWER_IS_BETTER"},
        confiances={"ca": 0.4},
    )
    graphe = build_graphe_projet(racine, classifieur=classifieur)
    contenu = (
        "ville,jour,ca,cout_transport\n"
        "Zanzibarville,2031-07-19,918273,564738\n"
        "Quimperville,2031-07-20,918279,564731\n"
    )
    reussite(graphe.invoke({"action": "creer", "nom": "Ventes"}))
    profil = reussite(
        graphe.invoke(
            {
                "action": "ajouter_source",
                "projet": "ventes",
                "nom_fichier": "ventes.csv",
                "contenu_b64": base64.b64encode(contenu.encode("utf-8")).decode("ascii"),
            }
        )
    )
    assert colonne(profil, "ca")["polarite_a_confirmer"] is True
    return graphe


def test_definir_polarite_refuse_une_colonne_ou_une_table_inconnue_sans_toucher_au_profil(
    graphe_a_confirmer,
):
    def profil_enregistre() -> dict:
        ouvert = reussite(graphe_a_confirmer.invoke({"action": "ouvrir", "projet": "ventes"}))
        return next(s for s in ouvert["sources"] if s["table"] == "ventes")

    def definir(colonne_: str, table: str = "ventes") -> dict:
        return graphe_a_confirmer.invoke(
            {
                "action": "definir_polarite",
                "projet": "ventes",
                "table": table,
                "colonne": colonne_,
                "polarite": "HIGHER_IS_BETTER",
            }
        )

    avant = profil_enregistre()

    echec(definir("marge"))
    echec(definir("ca", table="inconnue"))

    assert profil_enregistre() == avant


# --- Clé et grain de temps (spec 25) ------------------------------------------------------------


def test_une_colonne_seule_unique_l_emporte_sur_une_paire_plus_tot_dans_le_fichier(racine):
    # Bug attrapé : la première combinaison unique est prise au lieu de la plus petite (ici la
    # paire `ville`, `mois` précède `id` dans le fichier).
    id_projet = creer(racine, "Cle seule")
    lignes = [
        ("Paris", "2026-01-01", 1),
        ("Paris", "2026-02-01", 2),
        ("Lyon", "2026-01-01", 3),
        ("Lyon", "2026-02-01", 4),
    ]

    deposer(racine, id_projet, "ventes", ("ville", "mois", "id"), lignes)

    assert contrats.lire_contrat(racine, id_projet, "ventes")["cle"] == ["id"]


def test_a_taille_egale_la_premiere_combinaison_dans_l_ordre_du_fichier_gagne(racine):
    # (`region`, `magasin`) n'est pas unique ; (`region`, `mois`) et (`magasin`, `mois`) le sont :
    # la première dans l'ordre du fichier est (`region`, `mois`).
    id_projet = creer(racine, "Ordre")
    lignes = [
        ("N", "a", "2026-01-01", 5),
        ("N", "a", "2026-02-01", 5),
        ("S", "b", "2026-01-01", 5),
        ("S", "b", "2026-02-01", 5),
    ]

    deposer(racine, id_projet, "ventes", ("region", "magasin", "mois", "ca"), lignes)

    assert contrats.lire_contrat(racine, id_projet, "ventes")["cle"] == ["region", "mois"]


def test_une_colonne_avec_une_valeur_manquante_n_est_jamais_dans_la_cle(racine):
    # Bug attrapé : le manquant compte comme une valeur distincte, donc `ref` passe pour une clé.
    id_projet = creer(racine, "Manquant")
    lignes = [
        ("r1", "Paris", "2026-01-01"),
        ("r2", "Paris", "2026-02-01"),
        ("", "Lyon", "2026-01-01"),
        ("r4", "Lyon", "2026-02-01"),
    ]

    deposer(racine, id_projet, "ventes", ("ref", "ville", "mois"), lignes)

    assert contrats.lire_contrat(racine, id_projet, "ventes")["cle"] == ["ville", "mois"]


def test_une_mesure_n_est_jamais_candidate_a_la_cle(racine):
    # Bug attrapé : `ca`, aux valeurs toutes distinctes, devient la clé de la source.
    id_projet = creer(racine, "Mesure")
    lignes = [("Paris", 10), ("Lyon", 11), ("Paris", 12), ("Lyon", 13)]

    profil_depose = deposer(racine, id_projet, "ventes", ("ville", "ca"), lignes)

    assert contrats.lire_contrat(racine, id_projet, "ventes")["cle"] == []
    assert profil_depose["cle_unique"] is None


def test_seules_les_douze_premieres_colonnes_sont_candidates_a_la_cle(racine):
    # Bug attrapé : toutes les colonnes sont essayées (la 13e, seule unique, devient la clé).
    id_projet = creer(racine, "Large")
    entete = [f"c{i:02d}" for i in range(1, 14)]
    lignes = [(*["x"] * 12, f"v{n}") for n in range(4)]

    deposer(racine, id_projet, "large", entete, lignes)

    assert contrats.lire_contrat(racine, id_projet, "large")["cle"] == []


# Une colonne par cas : les valeurs, puis le grain attendu. Les colonnes plus courtes que la plus
# longue sont complétées par des manquants (le grain ne compte que les valeurs renseignées).
GRAINS: dict[str, tuple[list[str], str | None]] = {
    "premiers_janvier": (["2024-01-01", "2025-01-01", "2026-01-01"], "annee"),
    "trimestres": (["2026-01-01", "2026-04-01", "2026-07-01"], "trimestre"),
    "premiers_du_mois": (["2026-01-01", "2026-02-01", "2026-03-01"], "mois"),
    "mois_avec_un_manquant": (["2026-01-01", "", "2026-02-01"], "mois"),
    "lundis": (["2026-01-05", "2026-01-12", "2026-01-19"], "semaine"),
    "une_date_hors_du_1er": (["2026-01-01", "2026-02-02"], "jour"),
    "jeudi_et_lundi": (["2026-01-01", "2026-01-05"], "jour"),
    # Horodatages : une heure hors de minuit dans une seule valeur, et aucune période ne l'ouvre.
    "une_seule_heure": (["2026-01-15 00:00:00", "2026-01-16 14:30:00"], None),
    "minuit_jour": (["2026-01-15 00:00:00", "2026-01-16 00:00:00"], "jour"),
    "minuit_mois": (["2026-01-01 00:00:00", "2026-02-01 00:00:00"], "mois"),
}


def test_le_grain_de_temps_est_le_plus_gros_grain_dont_chaque_date_ouvre_la_periode(racine):
    # Bug attrapé : grain fixé au plus petit écart entre dates, au jour par défaut, au mois dès
    # que tout est au 1er (`2026-01-01`, `2026-04-01` sont aussi des débuts de trimestre), heure
    # ignorée (`jour` pour des horodatages à 14 h 30), ou calcul cassé par un manquant.
    id_projet = creer(racine, "Grain")
    entete = [*GRAINS, "ville", "ca"]
    lignes = [
        [*(dates[i] if i < len(dates) else "" for dates, _ in GRAINS.values()), "Paris", 1]
        for i in range(3)
    ]

    depose = deposer(racine, id_projet, "ventes", entete, lignes)

    ecrit = profil_ecrit(racine, id_projet, "ventes")
    for nom, (_, grain) in GRAINS.items():
        assert colonne(depose, nom)["type"] == "date", nom
        assert colonne(depose, nom).get("grain_temps") == grain, nom
        assert colonne(ecrit, nom).get("grain_temps") == grain, nom
    assert "grain_temps" not in colonne(depose, "ville")
    assert "grain_temps" not in colonne(depose, "ca")


# --- Index des valeurs au dépôt (spec 24) -------------------------------------------------------

VILLES_24 = [
    ("Lyon", 6),
    ("Paris", 5),
    ("Marseille", 4),
    ("Saint-Étienne", 3),
    ("Lille", 2),
    ("Montpellier", 1),
]
CANAUX_24 = [("magasin", 11), ("web", 7), ("telephone", 3)]
AGENCES_24 = [
    ("Gare Nord", "Grenoble", "Bretagne"),
    ("Gare Nord", "Grenoble", "Bretagne"),
    ("Gare Nord", "Grenoble", "Bretagne"),
    ("Vieux Port", "Grenoble", "Bretagne"),
    ("Vieux Port", "Grenoble", "Bretagne"),
    ("Lyon Part-Dieu", "Lyon", "Occitanie"),
    ("Centre", "Lyon", "Occitanie"),
    ("Promo 2026", "Grenoble", "Occitanie"),
]
ENTETE_VENTES_24 = ("ville", "canal", "pays", "mois", "commentaire", "ca")


def lignes_ventes_24() -> list[list[Any]]:
    suite_villes = [ville for ville, n in VILLES_24 for _ in range(n)]
    suite_canaux = [canal for canal, n in CANAUX_24 for _ in range(n)]
    return [
        [
            ville,
            suite_canaux[i % len(suite_canaux)],
            "DE" if i == 20 else "FR",
            f"2026-0{i % 3 + 1}",
            "à revoir" if i in (3, 9) else "",
            10 + i,
        ]
        for i, ville in enumerate(suite_villes)
    ]


def test_un_redepot_refuse_garde_l_index_et_supprimer_la_source_le_retire_puis_le_redepot_le_reecrit(
    racine, monkeypatch
):
    # Bug attrapé : l'index écrit (ou effacé) avant que le dépôt ne soit refusé (étape 4 requise),
    # un index orphelin qui survit à sa source, ou un redépôt qui garde l'ancien index.
    for nom, valeur in {
        "MAX_VALEURS_INDEXEES": 1000,
        "MAX_VALEURS_FERMEES": 12,
        "MAX_VALEURS_RECONNUES": 8,
        "MAX_RECONNUS_CARACTERES": 1500,
        "MAX_SOURCES_CARACTERES": 12_000,
        "MAX_QUEUE_CARACTERES": 6000,
        "MAX_ANALYSES_LISTEES": 50,
        "MAX_GLOSSAIRE_CARACTERES": 8000,
    }.items():
        monkeypatch.setattr(config, nom, valeur, raising=False)
    id_projet = creer(racine, "Ventes 24")
    deposer(racine, id_projet, "ventes", ENTETE_VENTES_24, lignes_ventes_24(), "\n")
    deposer(racine, id_projet, "agences", ("nom", "ville", "region"), AGENCES_24, "\n")
    contrat = contrats.lire_contrat(racine, id_projet, "ventes")
    colonne(contrat, "ville")["role"] = "dimension"
    contrats.definir_contrat(racine, id_projet, "ventes", contrat)
    sources = dossier_projet(racine, id_projet) / "sources"
    avant = (sources / "ventes.valeurs.json").read_bytes()

    with pytest.raises(ErreurProjet):
        projets.ajouter_source(racine, id_projet, "ventes.csv", b"")
    assert (sources / "ventes.valeurs.json").read_bytes() == avant

    projets.supprimer_source(racine, id_projet, "ventes")
    assert not (sources / "ventes.valeurs.json").exists()
    assert (sources / "agences.valeurs.json").is_file()  # l'autre source garde le sien

    avec_nice = [*lignes_ventes_24(), ["Nice", "web", "FR", "2026-01", "", 1]]
    deposer(racine, id_projet, "ventes", ENTETE_VENTES_24, avec_nice, "\n")

    index = json.loads((sources / "ventes.valeurs.json").read_text(encoding="utf-8"))
    villes = index["colonnes"]["ville"]["valeurs"]
    assert ["Nice", 1] in villes
    assert villes[0] == ["Lyon", 6]


# --- Étapes de qualité au dépôt (spec 27) -------------------------------------------------------


@pytest.fixture
def qualite(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    """Le module `constat.qualite`, dont l'horloge est le 2026-11-14."""
    from constat import qualite as module

    monkeypatch.setattr(module, "aujourd_hui", lambda: date(2026, 11, 14))
    return module


def controle_relu(qualite: ModuleType, racine: Path, id_projet: str, table: str) -> dict:
    relu = qualite.lire_controle(dossier_projet(racine, id_projet), table)
    assert isinstance(relu, dict), relu
    return relu


class Chrono:
    """Horloge de durée : `avant_saut` lectures à 0, puis `saut` secondes (le temps réel ne compte
    pas, donc le test ne dépend pas de la vitesse de la machine)."""

    def __init__(self, saut: float, avant_saut: int = 1) -> None:
        self.saut, self.avant_saut, self.lectures = saut, avant_saut, 0

    def __call__(self) -> float:
        self.lectures += 1
        return 0.0 if self.lectures <= self.avant_saut else self.saut


def test_un_depot_sans_test_ecrit_un_controle_vide_et_un_contrat_sans_tests_se_controle(
    qualite, racine
):
    # Bug attrapé : `controler` n'est pas appelé à chaque dépôt (l'empreinte du contrôle reste
    # celle d'un dépôt ancien), ou KeyError sur `tests` absent d'un contrat d'avant la spec 27.
    id_projet = creer(racine, "Qualite")

    depot = deposer(racine, id_projet, "ventes", ("id", "ville"), [(1, "Paris")])

    relu = controle_relu(qualite, racine, id_projet, "ventes")
    assert relu["resultats"] == []
    assert relu["empreinte"] == depot["empreinte"]
    assert depot["compte_rendu"]["qualite"] == {"etat": "faite", "resultats": [], "retires": []}

    chemin = dossier_projet(racine, id_projet) / "sources" / "ventes.contrat.json"
    ecrit = json.loads(chemin.read_text(encoding="utf-8"))
    ecrit.pop("tests", None)
    chemin.write_text(json.dumps(ecrit, ensure_ascii=False), encoding="utf-8")

    contrat = contrats.lire_contrat(racine, id_projet, "ventes")
    qualite.controler(racine, id_projet, "ventes")

    assert contrat["tests"] == []
    assert controle_relu(qualite, racine, id_projet, "ventes")["resultats"] == []


def test_un_dossier_a_la_place_du_journal_ou_du_controle_ne_fait_pas_echouer_le_depot(racine):
    # Bug attrapé : une erreur d'écriture des étapes 8 et 9 remonte et refuse un dépôt dont les
    # étapes 1 à 5 ont réussi.
    id_projet = creer(racine, "Qualite")
    deposer(racine, id_projet, "ventes", ("id", "ville"), [(1, "Paris")])
    sources = dossier_projet(racine, id_projet) / "sources"
    for nom in ("ventes.depots.json", "ventes.qualite.json"):
        (sources / nom).unlink()
        (sources / nom).mkdir()

    depot = deposer(racine, id_projet, "ventes", ("id", "ville"), [(1, "Paris"), (2, "Lyon")])

    assert depot["lignes"] == 2
    assert profil_ecrit(racine, id_projet, "ventes")["empreinte"] == depot["empreinte"]
    assert depot["compte_rendu"]["derive"]["etat"] != "faite"
    assert depot["compte_rendu"]["qualite"]["etat"] != "faite"


def test_un_depot_refuse_aux_etapes_requises_laisse_journal_et_controle_intacts(
    qualite, racine, monkeypatch
):
    id_projet = creer(racine, "Qualite")
    deposer(racine, id_projet, "ventes", ("a", "b"), [(1, 2), (3, 4)])
    deposer(racine, id_projet, "ventes", ("a", "b"), [(1, 2), (3, 4), (5, 6)])
    assert len(qualite.lire_depots(racine, id_projet, "ventes")) == 2
    avant = octets_des_fichiers(dossier_projet(racine, id_projet))
    monkeypatch.setattr(config, "MAX_COLONNES", 2)

    with pytest.raises(ErreurProjet):
        deposer(racine, id_projet, "ventes", ("a", "b", "c"), [(1, 2, 3)])

    assert octets_des_fichiers(dossier_projet(racine, id_projet)) == avant
    assert len(qualite.lire_depots(racine, id_projet, "ventes")) == 2


def test_au_dela_du_delai_derive_et_tests_sont_non_faits_et_la_source_est_enregistree(
    qualite, racine, monkeypatch
):
    id_projet = creer(racine, "Qualite")
    ancien = deposer(racine, id_projet, "ventes", ("id", "ville"), [(1, "Paris")])
    monkeypatch.setattr(projets, "chrono", Chrono(saut=1000.0))

    depot = deposer(racine, id_projet, "ventes", ("id", "ville"), [(1, "Paris"), (2, "Lyon")])

    assert depot["compte_rendu"]["derive"]["etat"] == "non_faite"
    assert depot["compte_rendu"]["qualite"]["etat"] == "non_faite"
    assert profil_ecrit(racine, id_projet, "ventes")["empreinte"] == depot["empreinte"]
    assert depot["empreinte"] != ancien["empreinte"]
    assert controle_relu(qualite, racine, id_projet, "ventes")["empreinte"] == ancien["empreinte"]


def test_le_delai_par_defaut_est_de_soixante_secondes(qualite, racine, monkeypatch):
    # Bug attrapé : défaut de 6 ou 600 s : 59 s passent, 61 s non.
    id_projet = creer(racine, "Qualite")
    deposer(racine, id_projet, "ventes", ("id",), [(1,)])
    monkeypatch.setattr(projets, "chrono", Chrono(saut=59.0))
    dans_le_delai = deposer(racine, id_projet, "ventes", ("id",), [(1,), (2,)])
    monkeypatch.setattr(projets, "chrono", Chrono(saut=61.0))

    au_dela = deposer(racine, id_projet, "ventes", ("id",), [(1,), (2,), (3,)])

    assert dans_le_delai["compte_rendu"]["qualite"]["etat"] == "faite"
    assert au_dela["compte_rendu"]["qualite"]["etat"] == "non_faite"


def test_la_derive_est_faite_avant_les_tests_quand_le_delai_tombe_entre_les_deux(
    qualite, racine, monkeypatch
):
    id_projet = creer(racine, "Qualite")
    deposer(racine, id_projet, "ventes", ("id",), [(1,)])
    journal_depots = dossier_projet(racine, id_projet) / "sources" / "ventes.depots.json"

    def chrono() -> float:
        ecrit = journal_depots.read_text(encoding="utf-8") if journal_depots.is_file() else ""
        return 1000.0 if ecrit.count('"derive"') >= 2 else 0.0

    monkeypatch.setattr(projets, "chrono", chrono)

    depot = deposer(racine, id_projet, "ventes", ("id",), [(1,), (2,)])

    assert depot["compte_rendu"]["derive"]["etat"] == "faite"
    assert depot["compte_rendu"]["qualite"]["etat"] == "non_faite"


def test_apres_une_suppression_le_depot_suivant_est_un_premier_depot(qualite, racine):
    # Bug attrapé : l'ancien profil d'une source supprimée sert encore de point de comparaison.
    def base(n: int) -> list[tuple[Any, ...]]:
        jours = [(date(2026, 1, 1) + timedelta(days=i)).isoformat() for i in range(n)]
        return [(("Paris", "Lyon")[i % 2], 10 + i, jours[i]) for i in range(n)]

    id_projet = creer(racine, "Qualite")
    deposer(racine, id_projet, "ventes", ("ville", "ca", "jour"), base(20))
    projets.supprimer_source(racine, id_projet, "ventes")

    depot = deposer(racine, id_projet, "ventes", ("ville", "ca", "jour"), base(30))

    assert depot["compte_rendu"]["derive"]["etat"] == "faite"
    assert depot["compte_rendu"]["derive"]["constats"] == []


# --- Inférence au dépôt (spec 39) ---------------------------------------------------------------

PROJET_39 = "inference"
TABLE_39 = "donnees"
LIGNES_39 = 20  # assez pour que 1 valeur sur 20 pèse 5 %
NOM_NEUTRE = "valeur_x"
NOMS_39 = {
    "code_postal": "cp",
    "code_insee": "commune_insee",
    "departement": "departement",
    "pays_iso": "pays",
    "courriel": "courriel",
    "telephone": "telephone",
    "url": "url",
    "annee": "annee",
    "mois": "mois",
    "identifiant": "matricule",
    "booleen_texte": "actif",
    "latitude": "latitude",
    "longitude": "longitude",
}
VALEURS_39: dict[str, list[Any]] = {
    "code_postal": [75001, 69001, 13001, 33000, 59000, 31000, 44000, 67000, 35000, 34000],
    "code_insee": ["2A004", "2B033", "2A247", "2B049", "2A001", "75056", "69123", "13055", "33063", "59350"],
    "departement": ["75", "13", "69", "2A", "974", "33", "59", "2B", "31", "06"],
    "pays_iso": ["FR", "DE", "ES", "IT", "BE", "NL", "PT", "CH", "GB", "US"],
    "courriel": [f"personne{i}@exemple.fr" for i in range(10)],
    "telephone": [
        "06 12 34 56 70", "06 12 34 56 71", "01 23 45 67 89", "04 72 00 11 22", "07 98 76 54 32",
        "+33 6 12 34 56 78", "+33 1 23 45 67 89", "+44 20 7946 0958", "+49 30 1234567",
        "09 87 65 43 21",
    ],
    "url": [f"https://exemple.fr/page{i}" for i in range(10)],
    "annee": list(range(2016, 2026)),
    "mois": list(range(1, 13)),
    "identifiant": [f"M{i:04d}" for i in range(LIGNES_39)],
    "booleen_texte": ["oui", "non", "vrai", "faux", "o", "n", "oui", "non", "vrai", "faux"],
    "latitude": [48.8566, 45.7640, 43.2965, 47.2184, 50.6292, 43.6047, 48.5734, 44.8378, 48.3904, 45.4397],
    "longitude": [150.1234, 120.5678, 100.4321, 110.9876, 130.2468, 2.3522, 4.8357, 5.3698, -1.5536, 3.0573],
}  # fmt: skip
# La colonne voisine de chaque type : presque le même format, qui ne doit pas être reconnu
# (`None` : les mêmes valeurs sous un nom neutre).
VOISINS_39: dict[str, tuple[str, list[Any] | None]] = {
    "code_postal": ("cp_ko", [99001 + i for i in range(10)]),  # 5 chiffres hors de 01000 à 98999
    "code_insee": ("commune_insee_ko", [f"Paris-Centre {i}" for i in range(10)]),
    "departement": ("departement_ko", [f"Departement {i}" for i in range(10)]),
    "pays_iso": ("pays_ko", [f"Pays numero {i}" for i in range(10)]),
    "courriel": ("courriel_ko", [f"personne{i}.exemple.fr" for i in range(10)]),
    "telephone": ("telephone_ko", [f"{i}{i} {i}" for i in range(10)]),
    "url": ("url_ko", [f"pas une adresse {i}" for i in range(10)]),
    "annee": (NOM_NEUTRE, None),
    "mois": ("mois_ko", list(range(20, 32))),
    "identifiant": ("matricule_ko", [f"M{i % 5:04d}" for i in range(LIGNES_39)]),
    "booleen_texte": ("actif_ko", [f"peut etre {i}" for i in range(10)]),
    "latitude": ("latitude_ko", [120.5, 150.25, 130.75, 140.125, 160.5, 170.25, 125.5, 135.5, 145.5, 155.5]),
    "longitude": ("longitude_ko", [200.5, 250.25, 230.75, 240.125, 260.5, 270.25, 225.5, 235.5, 245.5, 255.5]),
}  # fmt: skip
# Types qu'un format suffit à reconnaître sous un nom neutre (la spec exige le nom pour annee,
# mois et identifiant ; code postal et latitude sont à égalité avec code INSEE et longitude).
TYPES_PAR_LES_VALEURS = (
    "code_insee",
    "departement",
    "pays_iso",
    "courriel",
    "telephone",
    "url",
    "booleen_texte",
    "longitude",
)
TYPES_SENSIBLES = ("courriel", "telephone", "iban")


def a_longueur(valeurs: Sequence[Any], n: int = LIGNES_39) -> list[Any]:
    """`valeurs` répétées en rond jusqu'à `n` lignes."""
    return list(itertools.islice(itertools.cycle(valeurs), n))


def deposer_colonnes(
    racine_39: Path, colonnes: Mapping[str, Sequence[Any]], table: str = TABLE_39
) -> dict:
    f = io.StringIO()
    ecrivain = csv.writer(f)
    ecrivain.writerow(list(colonnes))
    ecrivain.writerows(zip(*colonnes.values(), strict=True))
    return projets.ajouter_source(
        racine_39, PROJET_39, f"{table}.csv", f.getvalue().encode("utf-8")
    )


def liens(profil: dict) -> set[tuple[str, str]]:
    return {(d["de"], d["vers"]) for d in profil["dependances"]}


@pytest.fixture
def racine_39(tmp_path: Path) -> Path:
    """Dossier des données, avec le projet `inference` créé."""
    racine = tmp_path / "donnees"
    assert projets.creer_projet(racine, "Inference")["id"] == PROJET_39
    return racine


def test_le_profil_porte_les_champs_nouveaux_et_l_ecrit_a_l_identique(racine_39):
    # `quantite` et non `ca` : la spec range `ca` parmi les noms du type `montant`.
    profil = deposer_colonnes(
        racine_39,
        {"ville": a_longueur(["Paris", "Lyon", "Lille"]), "quantite": a_longueur([10, 20, 30])},
    )

    for c in profil["colonnes"]:
        assert c["type_semantique"] is None, c["nom"]
        assert c["alertes"] == [], c["nom"]
    assert profil["lignes_en_double"] == LIGNES_39  # 3 lignes distinctes, chacune répétée
    assert profil["dependances"] == []
    assert profil["derivees"] == []
    assert not profil.get("inference_partielle")
    ecrit = profil_ecrit(racine_39, PROJET_39, TABLE_39)
    for cle in ("lignes_en_double", "dependances", "derivees"):
        assert ecrit[cle] == profil[cle], cle
    for c in profil["colonnes"]:
        assert colonne(ecrit, c["nom"])["type_semantique"] == c["type_semantique"]
        assert colonne(ecrit, c["nom"])["alertes"] == c["alertes"]


@pytest.mark.parametrize("type_", list(NOMS_39))
def test_chaque_type_est_reconnu_sous_son_nom_muet_sur_sa_voisine_et_seul_s_il_a_un_format(
    racine_39, type_
):
    # Bug attrapé : un type de la liste fermée jamais détecté (motif faux, nom manquant), motif
    # trop large (un nombre à 5 chiffres hors plage pris pour un code postal), nom exigé pour un
    # type à format fixe ou au contraire valeurs seules suffisantes pour annee, mois, identifiant,
    # ou égalité (code postal et code INSEE, latitude et longitude) tranchée au hasard.
    nom_voisin, valeurs_voisines = VOISINS_39[type_]
    bonnes = a_longueur(VALEURS_39[type_])
    colonnes = {
        NOMS_39[type_]: bonnes,
        nom_voisin: bonnes if valeurs_voisines is None else a_longueur(valeurs_voisines),
    }
    colonnes.setdefault(NOM_NEUTRE, bonnes)

    profil = deposer_colonnes(racine_39, colonnes)

    assert colonne(profil, NOMS_39[type_])["type_semantique"] == type_
    assert colonne(profil, nom_voisin)["type_semantique"] != type_
    attendu_neutre = type_ if type_ in TYPES_PAR_LES_VALEURS else None
    assert colonne(profil, NOM_NEUTRE)["type_semantique"] == attendu_neutre


ROLE_ET_AGREGATION_DIMENSION = {"role": "dimension", "agregation": "aucune"}
ATTENDU_AU_CONTRAT: dict[str, dict[str, Any]] = {
    "code_postal": ROLE_ET_AGREGATION_DIMENSION,
    "code_insee": ROLE_ET_AGREGATION_DIMENSION,
    "departement": ROLE_ET_AGREGATION_DIMENSION,
    "pays_iso": ROLE_ET_AGREGATION_DIMENSION,
    "identifiant": {"role": "identifiant"},
    "annee": ROLE_ET_AGREGATION_DIMENSION,
    "mois": ROLE_ET_AGREGATION_DIMENSION,
    "courriel": {},
    "telephone": {},
    "latitude": ROLE_ET_AGREGATION_DIMENSION,
    "longitude": ROLE_ET_AGREGATION_DIMENSION,
    "url": {},
    "booleen_texte": {},
}


@pytest.mark.parametrize("type_", list(ATTENDU_AU_CONTRAT))
def test_le_contrat_est_prerempli_selon_le_type_retenu_avec_l_origine_regle(racine_39, type_):
    # Bug attrapé : le type est détecté mais le préremplissage l'ignore (un code postal numérique
    # reste `mesure`, une année reste `identifiant`, un taux n'est pas `non_additive`), ou une
    # colonne sensible par ses valeurs n'est pas proposée sensible. Les types sensibles sont posés
    # sous un nom neutre : leur nom ne doit pas faire le travail.
    nom = NOM_NEUTRE if type_ in TYPES_SENSIBLES else NOMS_39[type_]
    profil = deposer_colonnes(racine_39, {nom: a_longueur(VALEURS_39[type_])})
    assert colonne(profil, nom)["type_semantique"] == type_

    contrat = contrats.lire_contrat(racine_39, PROJET_39, TABLE_39)

    c = colonne(contrat, nom)
    for champ, valeur in ATTENDU_AU_CONTRAT[type_].items():
        assert c[champ] == valeur, champ
    assert c["sensible"] is (type_ in TYPES_SENSIBLES)
    assert c["libelle"] != ""
    for champ in ("role", "agregation", "sensible"):
        assert c["origines"][champ] == "regle", champ
    if c["role"] == "mesure":
        assert c["origines"]["additivite"] == "regle"


def test_un_identifiant_exige_des_valeurs_toutes_distinctes_et_sans_manquant(racine_39):
    colonnes = {
        "matricule": a_longueur([f"M{i:04d}" for i in range(LIGNES_39)]),
        "matricule_dup": [f"M{i:04d}" for i in range(LIGNES_39 - 1)] + ["M0000"],
        "matricule_vide": [f"M{i:04d}" for i in range(LIGNES_39 - 1)] + [None],
    }

    profil = deposer_colonnes(racine_39, colonnes)

    assert colonne(profil, "matricule")["type_semantique"] == "identifiant"
    assert colonne(profil, "matricule_dup")["type_semantique"] != "identifiant"
    assert colonne(profil, "matricule_vide")["type_semantique"] != "identifiant"


def urls_dont(valides: int) -> list[str]:
    """20 valeurs dont `valides` sont des adresses."""
    bonnes = [f"https://exemple.fr/page{i}" for i in range(LIGNES_39)]
    return bonnes[:valides] + [f"pas une adresse {i}" for i in range(LIGNES_39 - valides)]


@pytest.mark.parametrize(
    ("nom", "valides", "attendu"),
    [
        pytest.param(NOM_NEUTRE, 19, "url", id="sans-nom-95pct-retenu"),
        pytest.param(NOM_NEUTRE, 18, None, id="sans-nom-90pct-refuse"),
        pytest.param("url", 16, "url", id="avec-nom-80pct-retenu"),
        pytest.param("url", 15, None, id="avec-nom-75pct-refuse"),
    ],
)
def test_le_seuil_est_95_pour_cent_sans_nom_et_80_avec_un_nom(racine_39, nom, valides, attendu):
    profil = deposer_colonnes(racine_39, {nom: urls_dont(valides)})

    assert colonne(profil, nom)["type_semantique"] == attendu


def test_le_seuil_sans_nom_est_le_reglage_seuil_type_semantique(racine_39, monkeypatch):
    monkeypatch.setattr(config, "SEUIL_TYPE_SEMANTIQUE", 0.5, raising=False)

    profil = deposer_colonnes(racine_39, {"valeur_a": urls_dont(12), "valeur_b": urls_dont(8)})

    assert colonne(profil, "valeur_a")["type_semantique"] == "url"
    assert colonne(profil, "valeur_b")["type_semantique"] is None


def test_les_valeurs_sont_testees_sur_la_source_entiere(racine_39):
    # 940 adresses valides puis 60 invalides : 94 % sur la source entière, 100 % sur tout début.
    valeurs_ = [f"https://exemple.fr/p{i}" for i in range(940)] + [f"texte {i}" for i in range(60)]
    toutes_valides = [f"https://exemple.fr/q{i}" for i in range(1000)]

    profil = deposer_colonnes(racine_39, {NOM_NEUTRE: valeurs_, "site": toutes_valides})

    assert colonne(profil, "site")["type_semantique"] == "url"
    assert colonne(profil, NOM_NEUTRE)["type_semantique"] is None


def test_un_code_postal_numerique_est_une_dimension_libellee_et_une_vraie_mesure_le_reste(
    racine_39,
):
    # Bug attrapé : un code postal lu comme un nombre préremplit en `mesure` (donc sommé), libellé
    # absent, ou libellé inventé sur une colonne sans type.
    profil = deposer_colonnes(
        racine_39,
        {
            "cp": a_longueur(VALEURS_39["code_postal"]),
            "ca": a_longueur([10, 20]),
            "ville": a_longueur(["Paris", "Lyon", "Lille"]),
        },
    )
    assert colonne(profil, "cp")["type"] == "nombre"
    assert colonne(profil, "cp")["type_semantique"] == "code_postal"

    contrat = contrats.lire_contrat(racine_39, PROJET_39, TABLE_39)

    assert colonne(contrat, "cp")["role"] == "dimension"
    assert colonne(contrat, "cp")["agregation"] == "aucune"
    assert "additivite" not in colonne(contrat, "cp")
    assert colonne(contrat, "cp")["libelle"] == "Code postal"
    assert colonne(contrat, "ca")["role"] == "mesure"
    assert colonne(contrat, "ville")["libelle"] == ""


def test_une_mesure_a_cinq_chiffres_n_est_ni_un_code_insee_ni_un_code_postal(racine_39):
    # Bug attrapé : `consommation_mw`, presque toute à cinq chiffres, prise pour un code INSEE
    # et privée de somme ; ou, une fois l'INSEE écarté seul, `nucleaire_mw` prise pour un code postal
    # (ses valeurs sont toutes dans la plage 01000 à 98999). Un nom qui le dit suffit toujours.
    profil = deposer_colonnes(
        racine_39,
        {
            "consommation_mw": [102_098, *(29_124 + 3_700 * i for i in range(LIGNES_39))],
            "nucleaire_mw": [21_000 + 1_500 * i for i in range(LIGNES_39 + 1)],
            "commune_insee": a_longueur([75056, 69123, 13055, 33063, 59350], LIGNES_39 + 1),
            "codepostal": a_longueur(VALEURS_39["code_postal"], LIGNES_39 + 1),
        },
    )

    assert {c["type"] for c in profil["colonnes"]} == {"nombre"}
    assert {c["nom"]: c["type_semantique"] for c in profil["colonnes"]} == {
        "consommation_mw": None,
        "nucleaire_mw": None,
        "commune_insee": "code_insee",
        "codepostal": "code_postal",
    }
    contrat = contrats.lire_contrat(racine_39, PROJET_39, TABLE_39)
    for nom in ("consommation_mw", "nucleaire_mw"):
        c = colonne(contrat, nom)
        assert (c["role"], c["agregation"], c["libelle"]) == ("mesure", "somme", ""), nom
    for nom in ("commune_insee", "codepostal"):
        assert colonne(contrat, nom)["role"] == "dimension", nom


def test_une_colonne_de_courriels_au_nom_neutre_est_proposee_sensible(racine_39):
    # Bug attrapé : seul le nom décide de « sensible » (règle de la spec 08), les valeurs sont
    # ignorées. Adossé à une colonne de texte voisine qui reste non sensible.
    deposer_colonnes(
        racine_39,
        {NOM_NEUTRE: a_longueur(VALEURS_39["courriel"]), "ville": a_longueur(["Paris", "Lyon"])},
    )

    contrat = contrats.lire_contrat(racine_39, PROJET_39, TABLE_39)

    assert colonne(contrat, NOM_NEUTRE)["sensible"] is True
    assert colonne(contrat, "ville")["sensible"] is False


def test_la_detection_par_les_valeurs_s_ajoute_a_la_liste_de_mots_sans_la_remplacer(racine_39):
    # Bug attrapé : la détection par les valeurs remplace la liste de mots : une colonne `email`
    # dont les valeurs ne sont pas des courriels cesse d'être proposée sensible.
    deposer_colonnes(
        racine_39, {"email": a_longueur(["a", "b", "c"]), "ville": a_longueur(["Paris", "Lyon"])}
    )

    contrat = contrats.lire_contrat(racine_39, PROJET_39, TABLE_39)

    assert colonne(contrat, "email")["sensible"] is True


def test_une_colonne_de_courriels_au_nom_neutre_n_entre_pas_dans_l_index_des_valeurs(racine_39):
    # Bug attrapé : l'index (étape 4) est écrit avant le contrat (étape 5) : sans tenir compte des
    # types, les courriels y entrent, alors que les colonnes sensibles en sont exclues (spec 24).
    deposer_colonnes(
        racine_39,
        {NOM_NEUTRE: a_longueur(VALEURS_39["courriel"]), "ville": a_longueur(["Paris", "Lyon"])},
    )

    index = valeurs.lire_index(dossier_projet(racine_39, PROJET_39), TABLE_39)

    assert "ville" in index["colonnes"]
    assert NOM_NEUTRE not in index["colonnes"]
    assert "personne3@exemple.fr" not in json.dumps(index)


def test_quasi_unique_s_applique_au_dela_de_95_pour_cent_et_jamais_a_un_identifiant_ou_un_nombre(
    racine_39,
):
    # Bug attrapé : seuil `>=` au lieu de `>`, `quasi_unique` posée sur un identifiant ou sur un
    # nombre (la spec ne vise que les colonnes de texte).
    profil = deposer_colonnes(
        racine_39,
        {
            "matricule": [f"M{i:04d}" for i in range(100)],
            "valeur_n": [i % 97 for i in range(100)],
            "libre_x": [f"libre {i % 96}" for i in range(100)],
            "libre_y": [f"libre {i % 95}" for i in range(100)],
        },
    )

    assert colonne(profil, "matricule")["type_semantique"] == "identifiant"
    assert colonne(profil, "matricule")["alertes"] == []
    assert colonne(profil, "valeur_n")["alertes"] == []
    assert colonne(profil, "libre_x")["alertes"] == ["quasi_unique"]  # 96 sur 100
    assert colonne(profil, "libre_y")["alertes"] == []  # 95 sur 100 : pas plus de 95 %


VILLES_39 = ["Paris", "Lyon", "Grenoble", "Lille", "Amiens", "Nantes"]
REGIONS_39 = {
    "Paris": "IDF", "Lyon": "ARA", "Grenoble": "ARA", "Lille": "HDF", "Amiens": "HDF", "Nantes": "PDL"
}  # fmt: skip


def test_ville_determine_region_est_trouve_et_pas_l_inverse(racine_39):
    villes = VILLES_39 * 2

    profil = deposer_colonnes(
        racine_39, {"ville": villes, "region": [REGIONS_39[v] for v in villes], "ca": range(12)}
    )

    assert liens(profil) == {("ville", "region")}
    assert profil["dependances"] == [{"de": "ville", "vers": "region"}]


def test_une_ville_a_deux_regions_ne_determine_pas_region(racine_39):
    villes = VILLES_39 * 2
    regions = [REGIONS_39[v] for v in villes]
    regions[6] = "PDL"  # la seconde ligne de Paris change de région

    profil = deposer_colonnes(racine_39, {"ville": villes, "region": regions})

    assert profil["dependances"] == []


def test_une_cle_ne_determine_rien(racine_39):
    clients = [f"client{i:02d}" for i in range(12)]
    regions = [REGIONS_39[v] for v in VILLES_39 * 2]

    profil = deposer_colonnes(racine_39, {"client": clients, "region": regions})

    assert profil["dependances"] == []


def test_deux_colonnes_de_meme_nombre_de_valeurs_ne_se_determinent_pas(racine_39):
    villes = VILLES_39 * 2

    profil = deposer_colonnes(
        racine_39, {"ville": villes, "libelle_ville": [v.upper() for v in villes]}
    )

    assert profil["dependances"] == []


def test_une_colonne_constante_n_est_determinee_par_aucune(racine_39):
    profil = deposer_colonnes(racine_39, {"ville": VILLES_39 * 2, "pays": ["France"] * 12})

    assert colonne(profil, "pays")["alertes"] == ["constante"]
    assert profil["dependances"] == []


def test_une_chaine_est_rendue_par_ses_maillons_directs(racine_39):
    # 6 communes, 4 cantons, 2 zones : ni lien indirect commune -> zone, ni maillon manquant.
    communes = [f"commune{i}" for i in range(6)] * 2
    canton = {0: "k0", 1: "k0", 2: "k1", 3: "k2", 4: "k3", 5: "k3"}
    zone = {"k0": "z0", "k1": "z0", "k2": "z1", "k3": "z1"}
    cantons = [canton[i % 6] for i in range(12)]

    profil = deposer_colonnes(
        racine_39, {"commune": communes, "canton": cantons, "zone": [zone[k] for k in cantons]}
    )

    assert liens(profil) == {("commune", "canton"), ("canton", "zone")}
    assert len(profil["dependances"]) == 2


def test_la_borne_haute_est_1000_valeurs_distinctes(racine_39):
    # Chaque vendeur n'a qu'une équipe : le lien existe jusqu'à 1000 valeurs distinctes.
    vendeurs = [f"v{i % 1000}" for i in range(1200)]
    equipes = [f"e{(i % 1000) % 3}" for i in range(1200)]

    profil = deposer_colonnes(racine_39, {"vendeur": vendeurs, "equipe": equipes})

    assert ("vendeur", "equipe") in liens(profil)


def colonnes_de_dependance(nb_remplissage: int) -> dict[str, list[str]]:
    """`nb_remplissage` colonnes à 2 valeurs (jamais liées), plus `canton` (3 valeurs) et
    `commune` (6 valeurs), où `commune` détermine `canton`."""
    colonnes = {
        f"f{i:02d}": [f"x{(i_ligne // 6) % 2}" for i_ligne in range(12)]
        for i in range(nb_remplissage)
    }
    colonnes["canton"] = [f"k{(i % 6) % 3}" for i in range(12)]
    colonnes["commune"] = [f"c{i % 6}" for i in range(12)]
    return colonnes


def test_les_dependances_ne_portent_que_sur_les_quinze_colonnes_aux_moins_de_valeurs(racine_39):
    # Avec 15 colonnes, `commune` (la plus riche) est retenue ; avec 16, elle est écartée.
    a_15 = deposer_colonnes(racine_39, colonnes_de_dependance(13), table="quinze")
    a_16 = deposer_colonnes(racine_39, colonnes_de_dependance(14), table="seize")

    assert liens(a_15) == {("commune", "canton")}
    assert a_16["dependances"] == []


def test_aucune_valeur_d_une_colonne_sensible_ne_figure_dans_les_champs_nouveaux(racine_39):
    # Bug attrapé : une alerte porte la valeur constante (« constante : zoe@... »), ou une formule,
    # une dépendance ou un type embarque une cellule d'une colonne sensible. Seuls les champs
    # nouveaux sont examinés : `exemples` existe déjà dans le profil (le contexte le masque).
    secret = "zoe.marchal@exemple.fr"
    profil = deposer_colonnes(
        racine_39,
        {
            "email": [secret] * 12,
            "ville": a_longueur(["Paris", "Lyon", "Lille"], 12),
            "ca": range(12),
        },
    )
    assert colonne(profil, "email")["alertes"] == ["constante"]

    nouveaux = {
        "colonnes": [
            {"nom": c["nom"], "type_semantique": c["type_semantique"], "alertes": c["alertes"]}
            for c in profil["colonnes"]
        ],
        "lignes_en_double": profil["lignes_en_double"],
        "dependances": profil["dependances"],
        "derivees": profil["derivees"],
    }
    assert secret not in json.dumps(nouveaux, ensure_ascii=False)
    assert "marchal" not in json.dumps(nouveaux, ensure_ascii=False)


# --- Mémoire du projet (spec 04) ----------------------------------------------------------------


def test_ajouter_note_ajoute_des_lignes_datees_ramenees_sur_une_ligne_dans_l_ordre(projet):
    ligne = projets.ajouter_note(projet.racine, projet.id, "Montants en k€.", jour=JOUR)
    projets.ajouter_note(
        projet.racine,
        projet.id,
        "  Exclure l'agence\nTest   du\r\n\tnord.  ",
        jour=date(2026, 11, 14),
    )

    assert ligne.strip() == "- 2026-11-13 : Montants en k€."
    attendu = ["- 2026-11-13 : Montants en k€.", "- 2026-11-14 : Exclure l'agence Test du nord."]
    assert projets.lire_memoire(projet.racine, projet.id).splitlines() == attendu
    assert (projet.dossier / "memoire.md").read_text(encoding="utf-8").splitlines() == attendu


BLANCS = st.sampled_from(
    [chr(c) for c in (0x20, 0x09, 0x0A, 0x0D, 0x0B, 0x0C, 0x1C, 0x85, 0xA0, 0x2028, 0x3000)]
)


@given(note=st.text(st.one_of(BLANCS, st.characters(codec="utf-8")), max_size=40))
@example(note="")
@example(note="   ")
@example(note="\n\t \n")
def test_toute_note_est_ramenee_a_une_ligne_et_une_note_vide_n_ecrit_rien(projet, note):
    memoire = projet.dossier / "memoire.md"
    memoire.unlink(missing_ok=True)
    texte = " ".join(note.split())

    if not texte:
        with pytest.raises(ErreurProjet):
            projets.ajouter_note(projet.racine, projet.id, note, jour=JOUR)
        assert not memoire.exists()
    else:
        ligne = projets.ajouter_note(projet.racine, projet.id, note, jour=JOUR)
        assert ligne == f"- 2026-11-13 : {texte}\n"
        assert memoire.read_bytes().decode("utf-8") == ligne


def test_ajouter_note_sans_jour_date_la_ligne(projet):
    ligne = projets.ajouter_note(projet.racine, projet.id, "Montants en k€.")

    correspondance = re.match(r"^- \d{4}-\d{2}-\d{2} : (?P<texte>.+)$", ligne.strip())
    assert correspondance is not None, ligne
    assert correspondance["texte"] == "Montants en k€."


def test_le_plafond_d_une_note_se_lit_dans_config_et_se_mesure_apres_mise_sur_une_ligne(
    projet, monkeypatch
):
    monkeypatch.setattr(config, "MAX_NOTE_CARACTERES", 10, raising=False)

    ligne = projets.ajouter_note(projet.racine, projet.id, "  abc\n\n\n   def   ", jour=JOUR)
    projets.ajouter_note(projet.racine, projet.id, "a" * 10, jour=JOUR)
    avant = (projet.dossier / "memoire.md").read_bytes()
    with pytest.raises(ErreurProjet):
        projets.ajouter_note(projet.racine, projet.id, "a" * 11, jour=JOUR)

    assert ligne.strip() == "- 2026-11-13 : abc def"
    assert (projet.dossier / "memoire.md").read_bytes() == avant


def test_la_memoire_pleine_refuse_l_ajout_et_le_remplacement_sans_toucher_au_fichier(
    projet, monkeypatch
):
    memoire = projet.dossier / "memoire.md"
    monkeypatch.setattr(config, "MAX_MEMOIRE_CARACTERES", 100, raising=False)
    projets.ajouter_note(projet.racine, projet.id, "Montants en k€.", jour=JOUR)
    assert (
        projets.lire_memoire(projet.racine, projet.id).strip() == "- 2026-11-13 : Montants en k€."
    )

    memoire.write_text("- 2026-11-01 : " + "a" * 80 + "\n", encoding="utf-8")
    avant = memoire.read_bytes()
    with pytest.raises(ErreurProjet, match=r"(?i)\btri"):
        projets.ajouter_note(projet.racine, projet.id, "Montants en k€ partout.", jour=JOUR)
    assert memoire.read_bytes() == avant

    monkeypatch.setattr(config, "MAX_MEMOIRE_CARACTERES", 50, raising=False)
    projets.definir_memoire(projet.racine, projet.id, "é" * 50)
    assert projets.lire_memoire(projet.racine, projet.id) == "é" * 50
    avant = memoire.read_bytes()
    with pytest.raises(ErreurProjet, match=r"(?i)\btri"):
        projets.definir_memoire(projet.racine, projet.id, "é" * 51)
    assert memoire.read_bytes() == avant


def test_definir_memoire_remplace_tout_le_texte_ou_vide_la_memoire(projet):
    (projet.dossier / "memoire.md").write_text(
        "- 2026-11-01 : Ancienne note.\n- 2026-11-02 : Autre note.\n", encoding="utf-8"
    )
    nouveau = "- 2026-11-13 : Montants en k€.\n- 2026-11-13 : Exclure l'agence Test."

    assert projets.definir_memoire(projet.racine, projet.id, nouveau) is None
    assert projets.lire_memoire(projet.racine, projet.id) == nouveau

    projets.definir_memoire(projet.racine, projet.id, "")
    assert projets.lire_memoire(projet.racine, projet.id) == ""


# --- Polarité corrigée et journal (spec 05, 32) -------------------------------------------------

VILLES_32 = ["Quimperlé-7391", "Morlaix-4482", "Vannes-5527"]
CA_32 = {
    "Quimperlé-7391": [1867530, 1901234],
    "Morlaix-4482": [2750913, 2688001],
    "Vannes-5527": [3319457, 3250666],
}
LIGNES_VENTES_32 = [(v, f"2026-0{m + 1}", CA_32[v][m]) for v in VILLES_32 for m in range(2)]
RE_QUAND = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z")


class ProjetJournal:
    """Le projet `journal` : une source `ventes` aux données reconnaissables, aucun journal."""

    def __init__(self, racine: Path) -> None:
        self.racine = racine
        self.id = projets.creer_projet(racine, "Journal")["id"]
        assert self.id == "journal"
        deposer(racine, self.id, "ventes", ("ville", "mois", "ca"), LIGNES_VENTES_32, "\n")

    @property
    def dossier(self) -> Path:
        return self.racine / "projets" / self.id

    @property
    def fichier(self) -> Path:
        return self.dossier / "journal.jsonl"

    def evenements(self) -> list[dict[str, Any]]:
        if not self.fichier.exists():
            return []
        lignes = self.fichier.read_text(encoding="utf-8").splitlines()
        return [json.loads(ligne) for ligne in lignes if ligne.strip()]


@pytest.fixture
def projet_journal(racine: Path) -> ProjetJournal:
    p = ProjetJournal(racine)
    assert not p.fichier.exists()
    return p


def test_definir_polarite_corrige_le_profil_le_note_au_journal_et_un_refus_n_ecrit_rien(
    projet_journal,
):
    # Bug attrapé : correction non journalisée, polarité (valeur) écrite à la place du nom, ou
    # le journal note une correction que le code a refusée.
    p = projet_journal
    projets.definir_polarite(p.racine, p.id, "ventes", "ca", "LOWER_IS_BETTER")

    (evenement,) = p.evenements()
    assert evenement["type"] == "polarite_corrigee"
    assert evenement["details"] == {"table": "ventes", "colonne": "ca"}
    ca = colonne(profil_ecrit(p.racine, p.id, "ventes"), "ca")
    assert (ca["polarite"], ca["polarite_a_confirmer"]) == ("LOWER_IS_BETTER", False)

    with pytest.raises(ErreurProjet):
        projets.definir_polarite(p.racine, p.id, "ventes", "ca", "UP")

    assert len(p.evenements()) == 1


def test_un_journal_inecrivable_ne_fait_pas_echouer_la_correction_d_une_polarite(projet_journal):
    projet_journal.fichier.mkdir()

    projets.definir_polarite(
        projet_journal.racine, projet_journal.id, "ventes", "ca", "LOWER_IS_BETTER"
    )

    profil = projets.profils_des_sources(projet_journal.dossier)["ventes"]
    assert [c["polarite"] for c in profil["colonnes"] if c["nom"] == "ca"] == ["LOWER_IS_BETTER"]


def test_noter_ajoute_une_ligne_json_avec_quand_type_fil_et_details(projet_journal):
    # Bug attrapé : champ manquant ou renommé, date sans fuseau, ou `fil` absent au lieu de null.
    journal.noter(projet_journal.dossier, "note", {"decision": "approuvee"})

    (evenement,) = projet_journal.evenements()
    assert set(evenement) == {"quand", "type", "fil", "details"}
    assert RE_QUAND.fullmatch(evenement["quand"]), evenement["quand"]
    assert evenement["type"] == "note"
    assert evenement["fil"] is None
    assert evenement["details"] == {"decision": "approuvee"}


def test_noter_ajoute_en_fin_de_fichier_sans_toucher_aux_lignes_precedentes(projet_journal):
    # Bug attrapé : le fichier est réécrit (perte de lignes si deux écritures se suivent).
    journal.noter(projet_journal.dossier, "note", {"decision": "approuvee"})
    premiere = projet_journal.fichier.read_bytes()

    journal.noter(projet_journal.dossier, "note", {"decision": "refusee"})

    assert projet_journal.fichier.read_bytes().startswith(premiere)
    assert [e["details"]["decision"] for e in projet_journal.evenements()] == [
        "approuvee",
        "refusee",
    ]


def test_noter_garde_le_fil_donne_et_un_texte_a_retours_a_la_ligne_reste_sur_une_ligne(
    projet_journal,
):
    # Bug attrapé : `fil` ignoré à l'écriture, ou JSON indenté ou saut de ligne brut (le fichier
    # n'est plus du JSON Lines).
    motif = "Trop long\nà lire, voilà : é"
    journal.noter(projet_journal.dossier, "avis", {"avis": "bas", "motif": motif}, fil="fil-12")

    assert len(projet_journal.fichier.read_text(encoding="utf-8").splitlines()) == 1
    (evenement,) = projet_journal.evenements()
    assert evenement["fil"] == "fil-12"
    assert evenement["details"]["motif"] == motif


def test_sous_la_taille_maximale_le_journal_ne_tourne_pas(projet_journal, monkeypatch):
    # Bug attrapé : rotation à chaque écriture, ou seuil lu en octets au lieu de Mo.
    monkeypatch.setattr(config, "MAX_JOURNAL_MO", 1, raising=False)
    ligne = json.dumps(
        {
            "quand": "2026-01-01T00:00:00Z",
            "type": "note",
            "fil": None,
            "details": {"decision": "approuvee", "marque": "recent", "remplissage": "x" * 900},
        }
    )
    projet_journal.fichier.write_text((ligne + "\n") * (300_000 // len(ligne) + 1), "utf-8")

    journal.noter(projet_journal.dossier, "note", {"decision": "refusee"})

    assert not (projet_journal.dossier / "journal.1.jsonl").exists()
    assert projet_journal.evenements()[-1]["details"] == {"decision": "refusee"}
    assert projet_journal.evenements()[0]["details"]["marque"] == "recent"


# --- Sensibilité, état, renommage et suppression d'un projet (spec 34, 46) ----------------------


def test_definir_sensibilite_ecrit_sensible_dans_projet_json_et_refuse_une_valeur_non_booleenne(
    projet,
):
    # Bug attrapé : `sensible` absent de `ouvrir_projet`, perdu à la réécriture de `projet.json`,
    # ou une chaîne `"false"` acceptée comme vraie en Python.
    graphe = build_graphe_projet(projet.racine)

    def marquer_sensible(sensible: bool) -> None:
        reussite(
            graphe.invoke(
                {"action": "definir_sensibilite", "projet": projet.id, "sensible": sensible}
            )
        )

    assert projets.ouvrir_projet(projet.racine, projet.id).get("sensible", False) is False

    marquer_sensible(True)
    assert (
        json.loads((projet.dossier / "projet.json").read_text(encoding="utf-8"))["sensible"] is True
    )
    assert projets.ouvrir_projet(projet.racine, projet.id)["sensible"] is True

    marquer_sensible(False)
    assert projets.ouvrir_projet(projet.racine, projet.id)["sensible"] is False

    erreur = echec(
        graphe.invoke({"action": "definir_sensibilite", "projet": projet.id, "sensible": "oui"})
    )
    assert "Action inconnue" not in erreur
    assert projets.ouvrir_projet(projet.racine, projet.id)["sensible"] is False


@pytest.fixture
def projet_rempli(racine: Path) -> dict[str, Any]:
    """Un projet avec une source, un glossaire, une analyse et un support sur disque."""
    fiche = projets.creer_projet(racine, "Ventes Région 2026")
    id_projet = fiche["id"]
    projets.ajouter_source(racine, id_projet, "ventes.csv", b"ville,ca\nParis,420\nLyon,310\n")
    projets.definir_glossaire(racine, id_projet, "Le CA net exclut les avoirs.")
    dossier = dossier_projet(racine, id_projet)
    (dossier / "analyses").mkdir(exist_ok=True)
    (dossier / "analyses" / "ca-par-ville.csv").write_text("ville,ca\nParis,420\n", "utf-8")
    (dossier / "analyses" / "ca-par-ville.json").write_text(
        json.dumps({"sql": "SELECT ville, ca FROM ventes", "description": "CA"}), "utf-8"
    )
    v1 = dossier / "supports" / "bilan" / "v1"
    v1.mkdir(parents=True)
    fiche_support = {
        "support": "bilan",
        "version": 1,
        "titre": "Bilan T3",
        "diapositives": 2,
        "avertissements": [],
    }
    (v1 / "fiche.json").write_text(json.dumps(fiche_support), encoding="utf-8")
    (v1 / "index.html").write_text("<html><body>Bilan T3</body></html>", encoding="utf-8")
    return fiche


def test_renommer_change_le_nom_sans_changer_l_identifiant_ni_le_dossier(racine, projet_rempli):
    id_projet = projet_rempli["id"]
    dossier = dossier_projet(racine, id_projet)

    fiche = projets.renommer(racine, id_projet, "Marge par canal T3")

    assert fiche["id"] == id_projet
    assert fiche["nom"] == "Marge par canal T3"
    assert fiche["cree_le"] == projet_rempli["cree_le"]
    assert dossier.is_dir()
    assert [p.name for p in (racine / "projets").iterdir()] == [id_projet]
    sur_disque = json.loads((dossier / "projet.json").read_text(encoding="utf-8"))
    assert sur_disque["id"] == id_projet
    assert sur_disque["nom"] == "Marge par canal T3"
    assert projets.ouvrir_projet(racine, id_projet)["nom"] == "Marge par canal T3"
    assert projets.lister_projets(racine)[0]["nom"] == "Marge par canal T3"
    assert (dossier / "sources" / "ventes.csv").is_file()
    assert (dossier / "glossaire.md").read_text(encoding="utf-8") == "Le CA net exclut les avoirs."


def test_renommer_conserve_les_autres_champs_de_projet_json(racine):
    fiche = projets.creer_projet(racine, "Ventes")
    projets.definir_etat(racine, fiche["id"], epingle=True)

    renomme = projets.renommer(racine, fiche["id"], "Ventes consolidées")

    assert renomme["nom"] == "Ventes consolidées"
    assert renomme.get("epingle") is True
    sur_disque = json.loads(
        (dossier_projet(racine, fiche["id"]) / "projet.json").read_text(encoding="utf-8")
    )
    assert sur_disque.get("epingle") is True


def test_renommer_accepte_un_nom_de_1_a_80_caracteres_et_refuse_un_nom_vide_ou_trop_long(racine):
    fiche = projets.creer_projet(racine, "Ventes")
    chemin = dossier_projet(racine, fiche["id"]) / "projet.json"

    for nom in ["A", "x" * 80]:
        assert projets.renommer(racine, fiche["id"], nom)["nom"] == nom

    avant = chemin.read_bytes()
    for nom in ["", "   ", "\t\n ", "a" * 81]:
        with pytest.raises(ErreurProjet) as erreur:
            projets.renommer(racine, fiche["id"], nom)

        assert str(erreur.value).strip()
        assert str(racine) not in str(erreur.value)
        assert chemin.read_bytes() == avant, nom


@given(invisible=st.characters(categories=["Cc", "Cf", "Zl", "Zp"]))
@example(invisible=chr(0x2028))
@example(invisible=chr(0x2029))
@example(invisible=chr(0x202E))
@example(invisible=chr(0x2066))
@example(invisible=chr(0xFEFF))
@example(invisible=chr(0x200D))
def test_renommer_refuse_tout_caractere_invisible_ou_de_coupure_de_ligne(racine, invisible):
    # Bug attrapé : seuls les caractères `Cc` sont refusés ; U+2028 ou un caractère de sens
    # d'écriture (U+202E) passe dans le nom affiché.
    if not (racine / "projets" / "ventes").exists():
        projets.creer_projet(racine, "Ventes")
    chemin = dossier_projet(racine, "ventes") / "projet.json"
    avant = chemin.read_bytes()

    with pytest.raises(ErreurProjet):
        projets.renommer(racine, "ventes", f"Ventes{invisible}2026")

    assert chemin.read_bytes() == avant
    assert projets.renommer(racine, "ventes", "Ventes 2026")["nom"] == "Ventes 2026"
    chemin.write_bytes(avant)


def test_projet_archive_quitte_la_liste_par_defaut_et_s_ouvre_encore(racine, projet_rempli):
    autre = projets.creer_projet(racine, "Stocks")
    id_archive = projet_rempli["id"]

    etat = projets.definir_etat(racine, id_archive, archive=True)

    assert etat.get("archive") is True
    assert [f["id"] for f in projets.lister_projets(racine)] == [autre["id"]]
    par_id = {f["id"]: f for f in projets.lister_projets(racine, inclure_archives=True)}
    assert set(par_id) == {id_archive, autre["id"]}
    assert par_id[id_archive].get("archive") is True
    ouvert = projets.ouvrir_projet(racine, id_archive)
    assert ouvert["id"] == id_archive
    assert ouvert.get("archive") is True
    assert [s["table"] for s in ouvert["sources"]] == ["ventes"]
    assert ouvert["glossaire"] == "Le CA net exclut les avoirs."


def test_definir_etat_pose_et_retire_epingle_et_archive_sans_toucher_au_champ_non_passe(racine):
    fiche = projets.creer_projet(racine, "Ventes")
    id_projet = fiche["id"]

    epingle = projets.definir_etat(racine, id_projet, epingle=True)
    assert epingle.get("epingle") is True
    assert projets.lister_projets(racine)[0].get("epingle") is True
    assert projets.ouvrir_projet(racine, id_projet).get("epingle") is True

    archive = projets.definir_etat(racine, id_projet, archive=True)
    assert archive.get("epingle") is True
    assert archive.get("archive") is True
    assert projets.lister_projets(racine) == []

    desepingle = projets.definir_etat(racine, id_projet, epingle=False)
    assert not desepingle.get("epingle")
    assert desepingle.get("archive") is True

    desarchive = projets.definir_etat(racine, id_projet, archive=False)
    assert not desarchive.get("archive")
    assert [f["id"] for f in projets.lister_projets(racine)] == [id_projet]
    assert not projets.lister_projets(racine)[0].get("epingle")


def test_definir_etat_refuse_une_valeur_non_booleenne_ou_projet_inconnu(racine):
    fiche = projets.creer_projet(racine, "Ventes")

    with pytest.raises(ErreurProjet):
        projets.definir_etat(racine, fiche["id"], archive="non")  # type: ignore[arg-type]
    with pytest.raises(ErreurProjet):
        projets.definir_etat(racine, "inconnu", archive=True)
    assert [f["id"] for f in projets.lister_projets(racine)] == [fiche["id"]]


def test_supprimer_projet_refuse_une_confirmation_qui_n_est_pas_le_nom(racine, projet_rempli):
    dossier = dossier_projet(racine, projet_rempli["id"])
    avant = instantane(dossier)

    for confirmation in [
        "",
        "   ",
        "Autre projet",
        "ventes région 2026",
        "ventes-region-2026",
        "Ventes Région",
    ]:
        with pytest.raises(ErreurProjet) as erreur:
            projets.supprimer_projet(racine, projet_rempli["id"], confirmation)

        assert str(erreur.value).strip()
        assert str(racine) not in str(erreur.value)
        assert instantane(dossier) == avant, confirmation
        assert not (racine / "corbeille").exists() or list((racine / "corbeille").iterdir()) == []


def test_supprimer_projet_deplace_le_dossier_entier_dans_la_corbeille_avec_la_date(
    racine, projet_rempli
):
    id_projet = projet_rempli["id"]
    dossier = dossier_projet(racine, id_projet)
    avant = instantane(dossier)
    aujourd_hui = datetime.now(UTC).strftime("%Y-%m-%d")

    projets.supprimer_projet(racine, id_projet, projet_rempli["nom"])

    assert not dossier.exists()
    assert projets.lister_projets(racine) == []
    assert projets.lister_projets(racine, inclure_archives=True) == []
    with pytest.raises(ErreurProjet):
        projets.ouvrir_projet(racine, id_projet)
    (deplace,) = [p for p in (racine / "corbeille").iterdir() if p.is_dir()]
    assert re.search(r"\d{4}-\d{2}-\d{2}", deplace.name), deplace.name
    assert aujourd_hui in deplace.name or re.search(r"\d{4}-\d{2}-\d{2}", deplace.name)
    assert id_projet in deplace.name
    assert instantane(deplace) == avant


def test_supprimer_projet_apres_renommage_exige_le_nouveau_nom(racine):
    fiche = projets.creer_projet(racine, "Ancien nom")
    projets.renommer(racine, fiche["id"], "Nouveau nom")

    with pytest.raises(ErreurProjet):
        projets.supprimer_projet(racine, fiche["id"], "Ancien nom")
    assert dossier_projet(racine, fiche["id"]).is_dir()

    projets.supprimer_projet(racine, fiche["id"], "Nouveau nom")
    assert not dossier_projet(racine, fiche["id"]).exists()


def test_supprimer_deux_projets_de_meme_id_le_meme_jour_garde_les_deux_dans_la_corbeille(racine):
    premier = projets.creer_projet(racine, "Ventes")
    projets.definir_glossaire(racine, premier["id"], "Premier glossaire")
    projets.supprimer_projet(racine, premier["id"], "Ventes")

    second = projets.creer_projet(racine, "Ventes")
    projets.definir_glossaire(racine, second["id"], "Second glossaire")
    projets.supprimer_projet(racine, second["id"], "Ventes")

    entrees = sorted(p for p in (racine / "corbeille").iterdir() if p.is_dir())
    assert len(entrees) == 2
    glossaires = {(p / "glossaire.md").read_text(encoding="utf-8") for p in entrees}
    assert glossaires == {"Premier glossaire", "Second glossaire"}


def test_un_projet_recree_ne_reprend_pas_l_identifiant_de_celui_de_la_corbeille(racine):
    # Bug réel : l'identifiant redevenait libre à la suppression, et les conversations de l'ancien
    # projet, rattachées par lui, apparaissaient dans le nouveau.
    for attendu in ("ventes", "ventes-2", "ventes-3"):
        fiche = projets.creer_projet(racine, "Ventes")
        assert fiche["id"] == attendu
        projets.supprimer_projet(racine, attendu, "Ventes")

    # Un nom dont l'identifiant finit par une date se retrouve aussi.
    date = projets.creer_projet(racine, "Bilan 2026-01-31")
    projets.supprimer_projet(racine, date["id"], date["nom"])
    assert projets.creer_projet(racine, "Bilan 2026-01-31")["id"] == "bilan-2026-01-31-2"
    # Seul l'identifiant exact est pris : un nom qui commence pareil reste libre.
    assert projets.creer_projet(racine, "Bilan")["id"] == "bilan"
    assert projets.creer_projet(racine, "Ventes 2026")["id"] == "ventes-2026"


def test_un_projet_lien_symbolique_vers_un_dossier_hors_des_donnees_est_refuse(racine, tmp_path):
    # Bug attrapé : le lien est suivi, le dossier d'un autre emplacement part en corbeille.
    dehors = tmp_path / "ailleurs"
    dehors.mkdir()
    (dehors / "projet.json").write_text('{"id": "x", "nom": "X", "cree_le": "2026"}')
    (dehors / "precieux.txt").write_text("à garder")
    (racine / "projets").mkdir(parents=True)
    (racine / "projets" / "x").symlink_to(dehors, target_is_directory=True)

    with pytest.raises(ErreurProjet):
        projets.supprimer_projet(racine, "x", "X")

    assert (dehors / "precieux.txt").read_text() == "à garder"
    assert not (racine / "corbeille").exists()


def test_un_projet_lien_symbolique_vers_un_autre_projet_ne_deplace_pas_celui_ci(racine):
    # Bug attrapé : `projets/copie -> projets/reel` : supprimer « copie » emporte « reel ».
    reel = projets.creer_projet(racine, "Reel")
    (racine / "projets" / "copie").symlink_to(racine / "projets" / reel["id"])

    with pytest.raises(ErreurProjet):
        projets.supprimer_projet(racine, "copie", reel["nom"])

    assert (racine / "projets" / reel["id"] / "projet.json").is_file()


def test_un_lien_symbolique_dans_le_projet_n_est_pas_suivi_a_la_suppression(racine, tmp_path):
    # Bug attrapé : la suppression entre dans le lien et déplace ou efface la cible.
    fiche = projets.creer_projet(racine, "Ventes")
    dehors = tmp_path / "cible"
    dehors.mkdir()
    (dehors / "secret.txt").write_text("intact")
    (racine / "projets" / fiche["id"] / "lien").symlink_to(dehors, target_is_directory=True)

    projets.supprimer_projet(racine, fiche["id"], "Ventes")

    assert (dehors / "secret.txt").read_text() == "intact"
    (deplace,) = (racine / "corbeille").iterdir()
    assert (deplace / "lien").is_symlink()


def test_une_ecriture_dans_un_projet_supprime_ne_recree_pas_son_dossier(racine):
    # Bug attrapé : un tour qui écrit `analyses/x.csv` après la suppression recrée
    # `projets/<id>/analyses/` hors de la corbeille (`mkdir(parents=True)`).
    fiche = projets.creer_projet(racine, "Ventes D")
    projets.ajouter_source(racine, fiche["id"], "ventes.csv", CSV_SIMPLE)
    dossier = dossier_projet(racine, fiche["id"])
    projets.supprimer_projet(racine, fiche["id"], "Ventes D")

    with pytest.raises(ErreurProjet):
        projets.ecrire(dossier / "analyses" / "tardive.csv", b"a\n1\n")
    with pytest.raises(ErreurProjet, match="supprimé"):
        projets.creer_dossier(dossier / "supports")

    assert not dossier.exists()


def test_creer_un_projet_et_y_ecrire_reste_possible_apres_une_suppression(racine):
    # Contrôle : le refus ne vise que le dossier d'un projet disparu.
    existant = projets.creer_projet(racine, "Stocks")
    projets.creer_dossier(dossier_projet(racine, existant["id"]) / "supports" / "x")
    assert (dossier_projet(racine, existant["id"]) / "supports" / "x").is_dir()

    fiche = projets.creer_projet(racine, "Ventes D")
    projets.supprimer_projet(racine, fiche["id"], "Ventes D")
    nouveau = projets.creer_projet(racine, "Ventes D")["id"]
    chemin = dossier_projet(racine, nouveau) / "analyses" / "neuve.csv"

    projets.ecrire(chemin, b"a\n1\n")

    assert chemin.read_bytes() == b"a\n1\n"
    projets.ecrire(racine / "agents" / "essai.json", b"{}")  # hors d'un projet : inchangé
    assert (racine / "agents" / "essai.json").read_bytes() == b"{}"


# --- Marque (spec 03) ---------------------------------------------------------------------------


def test_supprimer_marque_retire_le_dossier_et_ouvrir_rend_null(projet):
    dossier_marque = projet.dossier / "marque"
    dossier_marque.mkdir()
    (dossier_marque / "marque.json").write_text(json.dumps({"name": "Acme"}), encoding="utf-8")
    (dossier_marque / "logo.svg").write_bytes(b'<svg xmlns="http://www.w3.org/2000/svg"/>')

    assert projets.supprimer_marque(projet.racine, projet.id) is None

    assert not dossier_marque.exists()
    assert projets.ouvrir_projet(projet.racine, projet.id)["marque"] is None
    assert projet.source().exists()
    assert (projet.dossier / "glossaire.md").exists()


# --- Aperçu d'une source (spec 48) --------------------------------------------------------------


def valeurs_colonne(apercu: dict[str, Any], nom: str) -> list[str]:
    indice = apercu["colonnes"].index(nom)
    return [str(ligne[indice]) for ligne in apercu["lignes"]]


@pytest.fixture
def id_projet_48(racine: Path) -> str:
    return projets.creer_projet(racine, "Paramètres 48")["id"]


def test_apercu_source_rend_les_lignes_dans_l_ordre_du_fichier_et_coupe_les_cellules_a_60(
    racine, id_projet_48
):
    # Bug attrapé : aperçu vide, colonnes mélangées, lignes dans un autre ordre que le fichier,
    # cellule libre envoyée en entier ou coupée trop tôt (à 59) quand elle tient pile en 60.
    lignes = [("Paris", "2026-01", 150), ("Lyon", "2026-02", 110), ("Lille", "2026-03", 70)]
    deposer(racine, id_projet_48, "ventes", ("ville", "mois", "ca"), lignes, "\n")
    pile, longue = "a" * 60, "b" * 60 + "MARQUEUR_QUEUE_48"
    deposer(racine, id_projet_48, "notes", ("code", "texte"), [("pile", pile), ("longue", longue)])

    apercu = projets.apercu_source(racine, id_projet_48, "ventes")
    notes = projets.apercu_source(racine, id_projet_48, "notes")

    assert apercu["colonnes"] == ["ville", "mois", "ca"]
    assert [[str(c) for c in ligne] for ligne in apercu["lignes"]] == [
        ["Paris", "2026-01", "150"],
        ["Lyon", "2026-02", "110"],
        ["Lille", "2026-03", "70"],
    ]
    textes = valeurs_colonne(notes, "texte")
    assert textes[0] == pile
    assert len(textes[1]) <= 60
    assert textes[1].startswith("b" * 59)
    assert "MARQUEUR_QUEUE_48" not in json.dumps(notes, ensure_ascii=False)


def test_apercu_source_rend_au_plus_les_50_premieres_lignes_et_les_30_premieres_colonnes(
    racine, id_projet_48
):
    # Sources écrites à la main : l'aperçu ne lit que le profil et le CSV (un dépôt de 35
    # colonnes coûterait l'inférence entière). Bug attrapé : table entière envoyée, 50 dernières
    # lignes au lieu des premières, borne décalée, ou colonnes triées par nom.
    dossier = dossier_projet(racine, id_projet_48)
    planter_source(
        dossier, "exacte", ["rang", "ville"], [[str(i), f"ville-{i:03d}"] for i in range(1, 51)]
    )
    planter_source(
        dossier, "longue", ["rang", "ville"], [[str(i), f"ville-{i:03d}"] for i in range(1, 76)]
    )
    entete_35 = [f"col_{i:02d}" for i in range(1, 36)]
    planter_source(dossier, "trente", entete_35[:30], [[f"v{i}" for i in range(1, 31)]])
    planter_source(dossier, "large", entete_35, [[f"v{i}" for i in range(1, 36)]])

    exacte = projets.apercu_source(racine, id_projet_48, "exacte")
    longue = projets.apercu_source(racine, id_projet_48, "longue")
    trente = projets.apercu_source(racine, id_projet_48, "trente")
    large = projets.apercu_source(racine, id_projet_48, "large")

    assert len(exacte["lignes"]) == 50
    assert len(longue["lignes"]) == 50
    villes = valeurs_colonne(longue, "ville")
    assert (villes[0], villes[-1]) == ("ville-001", "ville-050")
    assert "ville-051" not in json.dumps(longue, ensure_ascii=False)
    assert trente["colonnes"] == entete_35[:30]
    assert large["colonnes"] == entete_35[:30]
    assert len(large["lignes"][0]) == 30
    assert "col_31" not in json.dumps(large, ensure_ascii=False)
    assert "v31" not in json.dumps(large, ensure_ascii=False)


def test_apercu_source_masque_les_colonnes_sensibles_du_contrat(racine, id_projet_48):
    # Bug attrapé : une colonne sensible préremplie (`email`, `salaire`) ou marquée sensible à la
    # main par l'utilisateur sort en clair dans l'aperçu, ou tout le tableau est masqué à tort.
    deposer(
        racine,
        id_projet_48,
        "clients",
        ("ville", "email", "salaire", "dossier"),
        [
            ("Paris", "alice.secret@exemple.test", 48213, "confidentiel-alpha-48"),
            ("Lyon", "bob.secret@exemple.test", 52100, "confidentiel-beta-48"),
        ],
        "\n",
    )
    contrat = contrats.lire_contrat(racine, id_projet_48, "clients")
    next(c for c in contrat["colonnes"] if c["nom"] == "dossier")["sensible"] = True
    contrats.definir_contrat(racine, id_projet_48, "clients", contrat)

    apercu = projets.apercu_source(racine, id_projet_48, "clients")

    assert valeurs_colonne(apercu, "ville") == ["Paris", "Lyon"]
    for nom in ("email", "salaire", "dossier"):
        assert valeurs_colonne(apercu, nom) == [MASQUE, MASQUE], nom
    texte = json.dumps(apercu, ensure_ascii=False)
    for fuite in (
        "alice.secret@exemple.test",
        "bob.secret@exemple.test",
        "48213",
        "52100",
        "confidentiel-alpha-48",
        "confidentiel-beta-48",
    ):
        assert fuite not in texte


def test_apercu_source_refuse_une_table_inconnue_ou_hostile(racine, id_projet_48):
    # Bug attrapé : table absente qui lève `FileNotFoundError` au lieu de `ErreurProjet`, ou nom
    # non vérifié qui ouvre un fichier hors du dossier `sources/`.
    deposer(racine, id_projet_48, "ventes", ("ville", "ca"), [("Paris", 10)], "\n")

    for table in ["inconnue", "../projet", "ventes; DROP TABLE ventes", ""]:
        with pytest.raises(ErreurProjet):
            projets.apercu_source(racine, id_projet_48, table)


def test_graphe_projet_expose_apercu_source_et_refuse_une_table_inconnue_sans_chemin(
    racine, id_projet_48
):
    deposer(racine, id_projet_48, "ventes", ("ville", "ca"), [("Paris", 150), ("Lyon", 110)], "\n")
    graphe = build_graphe_projet(racine)

    ok = graphe.invoke({"action": "apercu_source", "projet": id_projet_48, "table": "ventes"})
    refus_table = graphe.invoke(
        {"action": "apercu_source", "projet": id_projet_48, "table": "inconnue"}
    )
    refus_arg = graphe.invoke({"action": "apercu_source", "projet": id_projet_48})

    assert reussite(ok) == projets.apercu_source(racine, id_projet_48, "ventes")
    assert refus_table["ok"] is False
    assert refus_table["resultat"] is None
    assert refus_table["erreur"]
    assert str(racine) not in refus_table["erreur"]
    assert refus_arg["ok"] is False
    assert refus_arg["resultat"] is None


def test_la_trace_de_apercu_source_masque_les_lignes(racine, id_projet_48):
    # Bug attrapé : les cellules de `apercu_source` partent en clair dans LangSmith, ou le
    # masquage modifie la sortie en place et vide ce que reçoit l'interface.
    deposer(
        racine,
        id_projet_48,
        "ventes",
        ("ville", "ca"),
        [("MarqueurTraceParis48", 150), ("MarqueurTraceLyon48", 110)],
        "\n",
    )
    graphe = build_graphe_projet(racine)
    sortie = graphe.invoke({"action": "apercu_source", "projet": id_projet_48, "table": "ventes"})
    assert sortie["ok"] is True, sortie
    avant = json.dumps(sortie, ensure_ascii=False)

    masque = traces.masquer({"outputs": sortie})

    resultat_masque = masque["outputs"]["resultat"]
    assert isinstance(resultat_masque["lignes"], str)
    assert re.fullmatch(r"^\[masqué : \d+ caractères\]$", resultat_masque["lignes"])
    texte_masque = json.dumps(masque, ensure_ascii=False)
    assert "MarqueurTraceParis48" not in texte_masque
    assert "MarqueurTraceLyon48" not in texte_masque
    # Les métadonnées restent lisibles et la sortie originale n'a pas été modifiée.
    assert masque["outputs"]["ok"] is True
    assert resultat_masque["colonnes"] == ["ville", "ca"]
    assert json.dumps(sortie, ensure_ascii=False) == avant


def marquer_colonne_sensible(racine: Path, id_projet: str, table: str, nom: str) -> None:
    contrat = contrats.lire_contrat(racine, id_projet, table)
    (col,) = [c for c in contrat["colonnes"] if c["nom"] == nom]
    col["sensible"] = True
    contrats.definir_contrat(racine, id_projet, table, contrat)


@pytest.fixture
def illisible(tmp_path: Path) -> tuple[Path, str]:
    """Projet dont la source `ventes` (colonne sensible) ne se lit plus ; `agences`, lisible,
    porte aussi une colonne sensible. Une analyse a été calculée avant la panne."""
    racine = tmp_path / "donnees"
    id_projet = projets.creer_projet(racine, "Illisible")["id"]
    projets.ajouter_source(
        racine,
        id_projet,
        "ventes.csv",
        b"ville,email,ca\nQuimper,a@exemple.test,10\nBrest,b@exemple.test,20\n",
    )
    projets.ajouter_source(
        racine, id_projet, "agences.csv", b"nom,contact\nGare,secret-gare@exemple.test\n"
    )
    marquer_colonne_sensible(racine, id_projet, "ventes", "email")
    marquer_colonne_sensible(racine, id_projet, "agences", "contact")
    resultat = requetes.interroger(
        racine,
        id_projet,
        "SELECT ville, sum(ca) AS ca FROM ventes GROUP BY ville",
        "par-ville",
        "Par ville",
    )
    assert resultat.ok, resultat.texte
    dossier = racine / "projets" / id_projet
    meta = dossier / "analyses" / "par-ville.json"
    donnees = json.loads(meta.read_text(encoding="utf-8"))
    donnees["avertissements"] = [{"code": "X", "texte": "attention Quimper"}]
    donnees["choix"] = {
        "tables": [],
        "filtres": ["ville = 'Quimper'"],
        "groupes": [],
        "agregats": [],
    }
    meta.write_text(json.dumps(donnees), encoding="utf-8")
    (dossier / "sources" / "ventes.csv").unlink()
    return racine, id_projet


def test_l_apercu_d_une_source_est_masque_en_entier_quand_une_autre_source_est_illisible(
    illisible,
):
    # Bug attrapé : les valeurs sensibles lisibles (`agences`) rendent le masquage « complet »
    # alors que celles de `ventes` restent inconnues.
    racine, id_projet = illisible

    apercu = projets.apercu_source(racine, id_projet, "agences")

    assert {c for ligne in apercu["lignes"] for c in ligne} == {requetes.MASQUE}


# --- Façade du graphe `projet` ------------------------------------------------------------------


def test_le_graphe_projet_rend_ok_faux_avec_le_message_de_projets_sans_rien_ecrire(
    racine, tmp_path
):
    graphe = build_graphe_projet(racine)
    with pytest.raises(ErreurProjet) as attendue:
        projets.ouvrir_projet(racine, "inconnu")

    assert echec(graphe.invoke({"action": "ouvrir", "projet": "inconnu"})) == str(attendue.value)

    avant = sorted(tmp_path.rglob("*"))
    echec(graphe.invoke({"action": "ouvrir", "projet": "../x"}))
    assert sorted(tmp_path.rglob("*")) == avant

    graphe.invoke({"action": "creer", "nom": "Ventes"})
    sortie = graphe.invoke(
        {
            "action": "ajouter_source",
            "projet": "ventes",
            "nom_fichier": "ventes.json",
            "contenu_b64": base64.b64encode(b"binaire").decode("ascii"),
        }
    )
    assert "Format non pris en charge" in echec(sortie)


def ecrire_profil_corrompu(p) -> None:
    (p.dossier / "sources" / f"{p.table}.profil.json").write_text("{pas du json", encoding="utf-8")


def ecrire_fiche_corrompue(p) -> None:
    v = p.supports / "bilan" / "v1"
    v.mkdir(parents=True)
    (v / "fiche.json").write_text("{pas du json", encoding="utf-8")
    (v / "index.html").write_text("<html></html>", encoding="utf-8")


@pytest.mark.parametrize(
    "corrompre", [ecrire_profil_corrompu, ecrire_fiche_corrompue], ids=["profil", "fiche"]
)
def test_le_graphe_projet_renvoie_ok_false_sans_chemin_sur_un_fichier_corrompu(projet, corrompre):
    corrompre(projet)
    graphe = build_graphe_projet(projet.racine)

    sortie = graphe.invoke({"action": "ouvrir", "projet": projet.id})

    echec(sortie)
    texte = json.dumps(sortie, ensure_ascii=False, default=str)
    for chemin in {str(projet.racine), str(projet.racine.resolve())}:
        assert chemin not in texte


# --- Projet d'exemple (spec 45) -----------------------------------------------------------------

NOM_EXEMPLE = "Exemple : ventes"
COLONNES_EXEMPLE = ["date", "ville", "canal", "ca", "marge"]
POLARITES = ("HIGHER_IS_BETTER", "LOWER_IS_BETTER", "TARGET_BASED", "NEUTRAL_CATEGORICAL")


def test_creer_exemple_cree_un_projet_nomme_ouvrable_et_seul_marque_exemple(tmp_path):
    # Bug attrapé : projet créé à moitié (dossier sans `projet.json`), nom différent de la spec,
    # ou pastille « exemple » sur tous les projets, ou sur aucun.
    fiche = projets.creer_exemple(tmp_path)
    ordinaire = projets.creer_projet(tmp_path, "Mon projet")

    assert fiche["nom"] == NOM_EXEMPLE
    ouvert = projets.ouvrir_projet(tmp_path, fiche["id"])
    assert (ouvert["id"], ouvert["nom"]) == (fiche["id"], NOM_EXEMPLE)
    brut = json.loads((dossier_projet(tmp_path, fiche["id"]) / "projet.json").read_text("utf-8"))
    assert brut["exemple"] is True
    par_id = {f["id"]: f for f in projets.lister_projets(tmp_path)}
    assert set(par_id) == {fiche["id"], ordinaire["id"]}
    assert par_id[fiche["id"]].get("exemple") is True
    assert not par_id[ordinaire["id"]].get("exemple")


def test_l_exemple_porte_une_source_ventes_profilee_comme_un_vrai_depot_du_meme_fichier(tmp_path):
    # Bug attrapé : source copiée sans `ajouter_source` (ni profil, ni empreinte, ni index), profil
    # écrit à la main qui diverge de DuckDB, clé vide ou ligne dupliquée, mesures sans polarité.
    fiche = projets.creer_exemple(tmp_path)
    ouvert = projets.ouvrir_projet(tmp_path, fiche["id"])
    fichier_csv = dossier_projet(tmp_path, fiche["id"]) / "sources" / "ventes.csv"

    (profil,) = ouvert["sources"]
    assert (profil["table"], profil["fichier"]) == ("ventes", "ventes.csv")
    assert [c["nom"] for c in profil["colonnes"]] == COLONNES_EXEMPLE
    assert profil["lignes"] == 96  # décision F : 2 villes x 2 canaux x 24 mois
    assert colonne(profil, "date")["distincts"] == 24
    assert colonne(profil, "ville")["distincts"] == colonne(profil, "canal")["distincts"] == 2
    assert profil["empreinte"] == projets.empreinte_fichier(fichier_csv)
    assert re.fullmatch(r"[0-9a-f]{64}", profil["empreinte"])
    assert profil["empreinte"] == hashlib.sha256(fichier_csv.read_bytes()).hexdigest()
    assert profil["depose_le"]
    assert profil["cle_unique"] is True
    assert ouvert["contrats"]["ventes"]["contrat"]["cle"] == ["date", "ville", "canal"]
    for nom in ("ca", "marge"):
        assert colonne(profil, nom)["polarite"] in POLARITES, nom
        assert not colonne(profil, nom).get("polarite_a_confirmer"), nom

    autre = projets.creer_projet(tmp_path, "Vrai depot")
    reel = projets.ajouter_source(tmp_path, autre["id"], "ventes.csv", fichier_csv.read_bytes())

    # La polarité des mesures de l'exemple est posée par ses données (décision F) ; un vrai dépôt
    # sans Jev la laisse vide : elle est écartée de la comparaison, tout le reste est égal.
    def sans_polarite(colonnes: list[dict]) -> list[dict]:
        return [{k: v for k, v in c.items() if k != "polarite"} for c in colonnes]

    assert profil["lignes"] == reel["lignes"]
    assert sans_polarite(profil["colonnes"]) == sans_polarite(reel["colonnes"])


def test_l_exemple_porte_un_contrat_confirme_termes_evenements_metrique_et_marque_sans_support(
    tmp_path,
):
    # Bug attrapé : contrat non documenté ou à confirmer partout, glossaire, journal, métrique ou
    # marque oubliés, métrique au mauvais format ou cassée, support ou analyse livrés d'avance.
    fiche = projets.creer_exemple(tmp_path)
    ouvert = projets.ouvrir_projet(tmp_path, fiche["id"])
    dossier = dossier_projet(tmp_path, fiche["id"])

    assert list(ouvert["contrats"]) == ["ventes"]
    assert ouvert["contrats"]["ventes"]["completude"] == 1.0
    contrat = ouvert["contrats"]["ventes"]["contrat"]
    assert [c["nom"] for c in contrat["colonnes"]] == COLONNES_EXEMPLE
    assert contrat["origine_cle"] == "utilisateur"
    for c in contrat["colonnes"]:
        assert c["origines"], c["nom"]
        assert set(c["origines"].values()) == {"utilisateur"}, c["nom"]

    assert len(ouvert["termes"]) == 2
    assert all(t["terme"].strip() and t["definition"].strip() for t in ouvert["termes"])
    assert len(ouvert["evenements"]) == 2
    assert all(e["debut"] and e["titre"] for e in ouvert["evenements"])

    ecrites = json.loads((dossier / "metriques.json").read_text("utf-8"))
    assert len(ecrites) == 1
    assert ecrites[0]["table"] == "ventes"
    assert ecrites[0]["id"] and ecrites[0]["expression"]
    lues = metriques.lire(tmp_path, fiche["id"])
    assert len(lues) == 1
    assert lues[0]["etat"] == "valide", lues[0]
    assert metriques.definir(tmp_path, fiche["id"], lues) == lues

    assert isinstance(ouvert["marque"], dict)
    assert ouvert["marque"]["colors"]["primary"]
    assert ouvert["supports"] == []
    assert list((dossier / "analyses").glob("*")) == []


def test_un_second_exemple_prend_le_suffixe_et_l_exemple_reste_creable_apres_une_modification(
    tmp_path,
):
    # Bug attrapé : le second appel écrase le premier ou garde le même nom, ou l'exemple du paquet
    # est déplacé ou lié (pas copié) : modifier un exemple abîme celui qui est livré.
    premier = projets.creer_exemple(tmp_path)

    second = projets.creer_exemple(tmp_path)

    assert second["nom"] == "Exemple : ventes 2"
    assert second["id"] != premier["id"]
    noms = [p["nom"] for p in sorted(projets.lister_projets(tmp_path), key=lambda f: f["id"])]
    assert noms == [NOM_EXEMPLE, "Exemple : ventes 2"]
    assert len(projets.ouvrir_projet(tmp_path, premier["id"])["sources"]) == 1
    assert len(projets.ouvrir_projet(tmp_path, second["id"])["sources"]) == 1

    projets.supprimer_source(tmp_path, premier["id"], "ventes")
    troisieme = projets.creer_exemple(tmp_path)

    assert len(projets.ouvrir_projet(tmp_path, troisieme["id"])["sources"]) == 1


def test_un_nom_deja_pris_par_un_projet_de_l_utilisateur_donne_le_suffixe(tmp_path):
    projets.creer_projet(tmp_path, NOM_EXEMPLE)

    assert projets.creer_exemple(tmp_path)["nom"] == "Exemple : ventes 2"


def test_l_exemple_se_modifie_comme_un_autre_projet(tmp_path):
    # Bug attrapé : l'exemple est verrouillé ou ses fonctions de modification le refusent.
    fiche = projets.creer_exemple(tmp_path)
    id_ = fiche["id"]

    projets.definir_glossaire(tmp_path, id_, "Mon glossaire à moi.")
    projets.definir_termes(tmp_path, id_, [])
    projets.ajouter_source(tmp_path, id_, "stocks.csv", b"produit,quantite\npull,12\n")
    projets.supprimer_source(tmp_path, id_, "ventes")

    ouvert = projets.ouvrir_projet(tmp_path, id_)
    assert ouvert["glossaire"] == "Mon glossaire à moi."
    assert ouvert["termes"] == []
    assert [s["table"] for s in ouvert["sources"]] == ["stocks"]


def test_l_exemple_se_supprime_comme_un_autre_projet_et_son_nom_redevient_libre(tmp_path):
    # Bug attrapé : l'exemple laisse une trace hors de son dossier (registre, marqueur global) qui
    # le fait survivre ou garde son nom réservé.
    fiche = projets.creer_exemple(tmp_path)

    shutil.rmtree(dossier_projet(tmp_path, fiche["id"]))

    assert projets.lister_projets(tmp_path) == []
    assert projets.creer_exemple(tmp_path)["nom"] == NOM_EXEMPLE


@pytest.mark.parametrize(
    ("etape", "erreur"),
    [
        ("constat.contrats.definir_contrat", ErreurProjet("boum contrat")),
        ("constat.evenements.definir", ErreurProjet("boum événements")),
        ("constat.projets.definir_marque", ErreurProjet("boum marque")),
        ("constat.projets.definir_termes", OSError("disque plein")),
    ],
    ids=["contrat", "evenements", "marque", "termes-oserror"],
)
def test_un_echec_a_mi_chemin_ne_laisse_aucun_dossier_de_projet(
    tmp_path, monkeypatch, etape, erreur
):
    # Bug attrapé : `creer_exemple` laisse un projet « Exemple : ventes » à moitié rempli quand
    # une étape lève (une erreur prévue ou non) : il apparaît dans la liste, sans contrat ou
    # sans marque.
    def casse(*args: object, **kwargs: object) -> None:
        raise erreur

    monkeypatch.setattr(etape, casse)

    with pytest.raises(type(erreur)):
        projets.creer_exemple(tmp_path)

    assert list((tmp_path / "projets").glob("*")) == []
    assert projets.lister_projets(tmp_path) == []


def test_un_echec_du_second_exemple_laisse_le_premier_intact(tmp_path, monkeypatch):
    # Bug attrapé : le nettoyage retire le mauvais dossier (le premier exemple, de même nom de
    # base) au lieu du projet en cours de création.
    premier = projets.creer_exemple(tmp_path)

    def casse(*args: object, **kwargs: object) -> None:
        raise ErreurProjet("boum")

    monkeypatch.setattr("constat.projets.definir_termes", casse)
    with pytest.raises(ErreurProjet):
        projets.creer_exemple(tmp_path)

    assert [f["id"] for f in projets.lister_projets(tmp_path)] == [premier["id"]]
    assert len(projets.ouvrir_projet(tmp_path, premier["id"])["sources"]) == 1


def test_l_action_creer_exemple_du_graphe_cree_le_projet_sans_projet_ni_modele(
    tmp_path, monkeypatch
):
    def interdit(*args: object, **kwargs: object) -> None:
        raise AssertionError("le graphe `projet` n'appelle aucun modèle")

    monkeypatch.setattr("langchain.chat_models.init_chat_model", interdit)
    graphe = build_graphe_projet(tmp_path)

    resultat = reussite(graphe.invoke({"action": "creer_exemple"}))

    assert resultat["nom"] == NOM_EXEMPLE
    ouvert = reussite(graphe.invoke({"action": "ouvrir", "projet": resultat["id"]}))
    assert [s["table"] for s in ouvert["sources"]] == ["ventes"]


# --- Projet créé depuis un fichier (spec 45) ----------------------------------------------------

CSV_45 = b"ville,ca\nParis,420\nLyon,310\n"


def b64(octets: bytes) -> str:
    return base64.b64encode(octets).decode("ascii")


def aucun_dossier_de_projet(racine: Path) -> bool:
    return not (racine / "projets").exists() or list((racine / "projets").glob("*")) == []


def test_deposer_un_fichier_cree_le_projet_au_nom_du_fichier_sans_sa_derniere_extension(tmp_path):
    # Bug attrapé : projet créé sans source, source déposée ailleurs, nom avec « .csv », ou coupe
    # au premier point (« archive.2026.csv » devient « archive »).
    resultat = projets.creer_depuis_fichier(tmp_path, "Ventes 2026.csv", b64(CSV_45))

    assert resultat["projet"]["nom"] == "Ventes 2026"
    assert resultat["projet"]["id"] == "ventes-2026"
    assert resultat["source"]["table"] == "ventes_2026"
    assert resultat["source"]["lignes"] == 2
    ouvert = projets.ouvrir_projet(tmp_path, "ventes-2026")
    assert [s["table"] for s in ouvert["sources"]] == ["ventes_2026"]
    assert [f["id"] for f in projets.lister_projets(tmp_path)] == ["ventes-2026"]

    archive = projets.creer_depuis_fichier(tmp_path, "archive.2026.csv", b64(CSV_45))
    assert archive["projet"]["nom"] == "archive.2026"


def test_un_projet_tire_d_un_fichier_au_nom_long_garde_80_caracteres_et_se_renomme(tmp_path):
    # Bug réel : le nom passait entier, puis tout renommage qui le corrigeait était refusé.
    nom_long = "Ventes " + "x" * 120

    projet = projets.creer_depuis_fichier(tmp_path, f"{nom_long}.csv", b64(CSV_45))["projet"]

    assert projet["nom"] == nom_long[:80]
    assert projets.renommer(tmp_path, projet["id"], projet["nom"])["nom"] == projet["nom"]


def test_un_nom_deja_pris_recoit_un_suffixe_et_laisse_le_premier_projet_intact(tmp_path):
    premier = projets.creer_depuis_fichier(tmp_path, "ventes.csv", b64(CSV_45))

    second = projets.creer_depuis_fichier(tmp_path, "ventes.csv", b64(b"ville,ca\nNice,50\n"))

    assert premier["projet"]["id"] == "ventes"
    assert second["projet"]["id"] == "ventes-2"
    assert projets.ouvrir_projet(tmp_path, "ventes")["sources"][0]["lignes"] == 2
    assert projets.ouvrir_projet(tmp_path, "ventes-2")["sources"][0]["lignes"] == 1


@pytest.mark.parametrize(
    ("nom_fichier", "contenu", "reglage"),
    [
        pytest.param("rapport.pdf", CSV_45, {}, id="extension_pdf"),
        pytest.param("ancien.xls", CSV_45, {}, id="extension_xls"),
        pytest.param("vide.csv", b"", {}, id="fichier_vide"),
        pytest.param("sans-donnees.csv", b"ville,ca\n", {}, id="sans_ligne_de_donnees"),
        pytest.param(
            "large.csv", b"a,b,c,d\n1,2,3,4\n", {"MAX_COLONNES": 3}, id="trop_de_colonnes"
        ),
        pytest.param("gros.csv", CSV_45, {"MAX_SOURCE_MO": 0}, id="trop_gros"),
    ],
)
def test_un_fichier_refuse_ne_laisse_aucun_dossier_de_projet(
    tmp_path, monkeypatch, nom_fichier, contenu, reglage
):
    # Bug attrapé : le projet est créé avant le dépôt et reste vide quand le dépôt est refusé.
    for nom, valeur in reglage.items():
        monkeypatch.setattr(config, nom, valeur)

    with pytest.raises(ErreurProjet):
        projets.creer_depuis_fichier(tmp_path, nom_fichier, b64(contenu))

    assert aucun_dossier_de_projet(tmp_path)
    assert projets.lister_projets(tmp_path) == []


def test_le_refus_n_efface_pas_un_projet_existant_du_meme_nom(tmp_path):
    # Bug attrapé : le nettoyage retire le dossier d'après le nom (« ventes ») au lieu du projet
    # tout juste créé (« ventes-2 ») : le projet de l'utilisateur disparaît avec sa source.
    existant = projets.creer_depuis_fichier(tmp_path, "ventes.csv", b64(CSV_45))

    with pytest.raises(ErreurProjet):
        projets.creer_depuis_fichier(tmp_path, "ventes.csv", b64(b""))

    assert [f["id"] for f in projets.lister_projets(tmp_path)] == [existant["projet"]["id"]]
    assert len(projets.ouvrir_projet(tmp_path, "ventes")["sources"]) == 1
    assert not (tmp_path / "projets" / "ventes-2").exists()


RE_CHEMIN = re.compile(r"(?:^|[\s\"'(])(?:/(?:[\w.-]+/)+[\w.-]*|[A-Za-z]:\\)")


@pytest.mark.parametrize(
    ("entree", "raison"),
    [
        pytest.param(
            {"nom_fichier": "rapport.pdf", "contenu_b64": b64(CSV_45)},
            "Format non pris en charge",
            id="extension",
        ),
        pytest.param({"nom_fichier": "vide.csv", "contenu_b64": ""}, "vide", id="fichier_vide"),
        pytest.param(
            {"nom_fichier": "ventes.csv", "contenu_b64": "!!! pas du base64 !!!"},
            "base64",
            id="base64_invalide",
        ),
    ],
)
def test_l_action_creer_depuis_fichier_rend_ok_faux_avec_la_raison_et_ne_cree_rien(
    tmp_path, entree, raison
):
    # Bug attrapé : le graphe lève au lieu de rendre `ok: false`, perd la raison, laisse un projet
    # vide, ou met un chemin du disque dans le message.
    sortie = build_graphe_projet(tmp_path).invoke({"action": "creer_depuis_fichier", **entree})

    assert sortie["ok"] is False
    assert raison in sortie["erreur"]
    assert sortie["resultat"] is None
    assert aucun_dossier_de_projet(tmp_path)
    for chemin in (tmp_path, Path.home()):
        assert str(chemin) not in sortie["erreur"]
    assert RE_CHEMIN.search(sortie["erreur"]) is None, sortie["erreur"]
