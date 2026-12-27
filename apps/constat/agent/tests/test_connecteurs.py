"""Spec 21 : sources Excel (`.xlsx`) et Parquet (`.parquet`), converties en CSV au dépôt.

Sans modèle ni réseau. Les fichiers sont fabriqués par le test : `.xlsx` par `openpyxl`,
`.parquet` par DuckDB (`COPY ... (FORMAT parquet)`), archives piégées par `zipfile`.
Les tests du choix de la feuille (masquage, `feuille_a_choisir`) et du verrou de la connexion
DuckDB de conversion sont repris tels quels des anciens tests.
"""

import base64
import csv
import datetime as dt
import io
import json
import re
import tempfile
import zipfile
from decimal import Decimal
from pathlib import Path
from typing import Any

import duckdb
import openpyxl
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from constat import config, connecteurs, projets
from constat.graphe_projet import ERREUR_GENERIQUE, build_graphe_projet
from constat.projets import ErreurProjet
from constat.requetes import interroger

CORRECTIF_FORMAT = "enregistre en .xlsx ou .csv"  # spec 22 : tutoiement
CHEMIN_DU_DISQUE = re.compile(r"/(?:var|tmp|private|Users|home)/")


def refus_du_contenu(message: str) -> None:
    """Le refus porte sur le contenu, pas sur l'extension : `.xlsx` et `.parquet` sont acceptés."""
    assert "format non pris en charge" not in message.lower(), message
    assert CORRECTIF_FORMAT not in message.lower(), message


# --- Outils communs -----------------------------------------------------------------------------


@pytest.fixture
def racine(tmp_path: Path) -> Path:
    return tmp_path / "donnees"


@pytest.fixture
def id_projet(racine: Path) -> str:
    return projets.creer_projet(racine, "Ventes")["id"]


def dossier(racine: Path, id_projet: str) -> Path:
    return racine / "projets" / id_projet


def instantane(chemin: Path) -> dict[str, bytes]:
    return {
        str(p.relative_to(chemin)): p.read_bytes() for p in sorted(chemin.rglob("*")) if p.is_file()
    }


def classeur(
    feuilles: dict[str, list[list[Any]]],
    masquees: tuple[str, ...] = (),
    formats: dict[tuple[str, str], str] | None = None,
) -> bytes:
    """Un `.xlsx` : une feuille par entrée, lignes écrites à partir de A1 (`None` : cellule vide)."""
    wb = openpyxl.Workbook()
    wb.remove(wb.active)  # type: ignore[arg-type]
    for nom, lignes in feuilles.items():
        ws = wb.create_sheet(nom)
        for i, ligne in enumerate(lignes, start=1):
            for j, valeur in enumerate(ligne, start=1):
                if valeur is not None:
                    ws.cell(row=i, column=j, value=valeur)
        if nom in masquees:
            ws.sheet_state = "hidden"
    for (nom, cellule), format_ in (formats or {}).items():
        wb[nom][cellule].number_format = format_
    sortie = io.BytesIO()
    wb.save(sortie)
    return sortie.getvalue()


def parquet(select: str) -> bytes:
    """Un `.parquet` écrit par DuckDB à partir d'une requête."""
    with tempfile.TemporaryDirectory() as tmp:
        chemin = Path(tmp) / "f.parquet"
        con = duckdb.connect()
        try:
            con.execute(f"COPY ({select}) TO '{chemin}' (FORMAT parquet)")
        finally:
            con.close()
        return chemin.read_bytes()


def lignes_csv(resultat: dict) -> list[list[str]]:
    """Le CSV rendu par `vers_csv` (texte ou octets UTF-8), lu ligne à ligne."""
    texte = resultat["csv"]
    if isinstance(texte, bytes):
        texte = texte.decode("utf-8")
    return list(csv.reader(io.StringIO(texte)))


def b64(contenu: bytes) -> str:
    return base64.b64encode(contenu).decode("ascii")


def col(profil: dict, nom: str) -> dict:
    return next(c for c in profil["colonnes"] if c["nom"] == nom)


def reecrire(contenu: bytes, transformer: Any, ajout: tuple[str, bytes] | None = None) -> bytes:
    """Le classeur, chaque membre passé par `transformer(nom, octets)`, plus un membre `ajout`."""
    sortie = io.BytesIO()
    with (
        zipfile.ZipFile(io.BytesIO(contenu)) as source,
        zipfile.ZipFile(sortie, "w", zipfile.ZIP_DEFLATED) as cible,
    ):
        for info in source.infolist():
            cible.writestr(info, transformer(info.filename, source.read(info.filename)))
        if ajout is not None:
            cible.writestr(*ajout)
    return sortie.getvalue()


def avec_membre(contenu: bytes, nom: str, donnees: bytes) -> bytes:
    """Le classeur, plus un membre `nom`."""
    return reecrire(contenu, lambda _nom, octets: octets, (nom, donnees))


def avec_membre_geant(contenu: bytes, taille: int) -> bytes:
    """Le classeur, plus un membre de `taille` octets nuls (très compressible)."""
    return avec_membre(contenu, "xl/media/gros.bin", b"\0" * taille)


def avec_dtd_apres_commentaire(contenu: bytes) -> bytes:
    """Le classeur, dont `xl/workbook.xml` déclare une entité après un commentaire de 100 Ko."""
    dtd = b"<!--" + b"x" * 100_000 + b'--><!DOCTYPE workbook [<!ENTITY e "x">]>'

    def transformer(nom: str, donnees: bytes) -> bytes:
        if nom != "xl/workbook.xml":
            return donnees
        prologue, balise, suite = donnees.partition(b"<workbook")
        return prologue + dtd + balise + suite

    return reecrire(contenu, transformer)


def avec_dimension(contenu: bytes, plage: str) -> bytes:
    """Le classeur, dont chaque feuille déclare `<dimension ref="plage"/>`."""

    def transformer(nom: str, donnees: bytes) -> bytes:
        if not nom.startswith("xl/worksheets/"):
            return donnees
        donnees, remplacements = re.subn(
            rb'<dimension ref="[^"]*"', f'<dimension ref="{plage}"'.encode(), donnees
        )
        assert remplacements == 1, nom
        return donnees

    return reecrire(contenu, transformer)


# Une feuille simple : ville, jour, ca.
FEUILLE_VENTES: list[list[Any]] = [
    ["ville", "jour", "ca"],
    ["Paris", dt.date(2026, 1, 15), 150],
    ["Lyon", dt.date(2026, 2, 1), 110],
    ["Lille", dt.date(2026, 3, 10), 70],
]

# Deux feuilles remplies, une vide, une masquée (remplie).
CLASSEUR_MULTI: dict[str, list[list[Any]]] = {
    "2025": [["ville", "ca"], ["Paris", 400], ["Lyon", 300], ["Lille", 170]],
    "Été 2026": [["ville", "ca", "marge"], ["Paris", 420, 0.2], ["Lyon", 310, 0.1]],
    "Vide": [],
    "Brouillon": [["ville", "ca"], ["Nantes", 1]],
}
MASQUEES = ("Brouillon",)


# --- Excel : une feuille ------------------------------------------------------------------------


def test_un_xlsx_a_une_feuille_donne_une_source_au_profil_attendu_sans_garder_le_fichier(
    racine, id_projet
):
    # Bug attrapé : dates lues comme nombres de série Excel (type nombre au lieu de date), en-tête
    # compté comme une ligne de données, `origine` sans le nom de la feuille, ou le `.xlsx` déposé
    # recopié dans le projet (spec : il n'est pas gardé).
    contenu = classeur({"Données": FEUILLE_VENTES})

    assert connecteurs.vers_csv("ventes.xlsx", contenu)["origine"] == {
        "format": "xlsx",
        "feuille": "Données",
    }
    profil = projets.ajouter_source(racine, id_projet, "ventes.xlsx", contenu)

    assert profil["table"] == "ventes"
    assert profil["lignes"] == 3
    assert [(c["nom"], c["type"]) for c in profil["colonnes"]] == [
        ("ville", "texte"),
        ("jour", "date"),
        ("ca", "nombre"),
    ]
    assert col(profil, "jour")["min"] == "2026-01-15"
    assert col(profil, "ca")["max"] == 150
    assert profil["origine"]["format"] == "xlsx"
    assert profil["origine"]["feuille"] == "Données"
    sources = dossier(racine, id_projet) / "sources"
    assert (sources / "ventes.csv").is_file()
    # Spec 27 : le compte rendu du dépôt est rendu avec le profil, jamais écrit dans `profil.json`.
    sans_compte_rendu = {k: v for k, v in profil.items() if k != "compte_rendu"}
    assert json.loads((sources / "ventes.profil.json").read_text(encoding="utf-8")) == (
        sans_compte_rendu
    )
    fichiers = instantane(dossier(racine, id_projet))
    assert not [nom for nom in fichiers if nom.lower().endswith((".xlsx", ".parquet"))]


# --- Excel : cellules ---------------------------------------------------------------------------


def classeur_cellules() -> bytes:
    lignes: list[list[Any]] = [
        ["jour", "heure", "ca", "entier", "grand", "actif", "ratio", "double"],
        [
            dt.date(2026, 1, 15),
            dt.datetime(2026, 1, 15, 14, 30),
            1234.5,
            42,
            1234567.891,
            True,
            "#DIV/0!",
            "=C2*2",
        ],
        [
            dt.date(2026, 2, 1),
            dt.datetime(2026, 2, 1, 9, 5, 7),
            0.1,
            -3,
            2.5,
            False,
            0.5,
            "=C3*2",
        ],
    ]
    return classeur({"Cellules": lignes}, formats={("Cellules", "E2"): "#,##0"})


def test_les_cellules_d_un_classeur_sont_ecrites_comme_la_spec_le_dit_et_les_formules_comptees():
    # Bug attrapé : date écrite « 2026-01-15 00:00:00 », nombre écrit selon son format
    # d'affichage (« 1,234,568 »), booléen « True », erreur « #DIV/0! » ou formule recopiée ; ou
    # les formules sans valeur gardée deviennent vides sans que l'utilisateur le sache.
    resultat = connecteurs.vers_csv("cellules.xlsx", classeur_cellules())

    lignes = lignes_csv(resultat)
    assert lignes[0] == ["jour", "heure", "ca", "entier", "grand", "actif", "ratio", "double"]
    jour, heure, ca, entier, grand, actif, ratio, double = lignes[1]
    assert jour == "2026-01-15"
    assert heure in {"2026-01-15T14:30:00", "2026-01-15 14:30:00"}
    assert ca == "1234.5"
    assert entier == "42"
    assert grand == "1234567.891"
    assert actif == "true"
    assert ratio == ""
    assert double == ""
    assert lignes[2][:6] == ["2026-02-01", lignes[2][1], "0.1", "-3", "2.5", "false"]
    assert lignes[2][1] in {"2026-02-01T09:05:07", "2026-02-01 09:05:07"}
    assert lignes[2][6] == "0.5"

    formules = [a for a in resultat["avertissements"] if "formule" in str(a).lower()]
    assert len(formules) == 1, resultat["avertissements"]
    assert "2" in str(formules[0])


def test_un_nombre_tres_petit_ou_tres_grand_est_ecrit_sans_exposant():
    # Bug attrapé : `str(1e-07)` ou `str(1e+20)` écrit dans le CSV, lu ensuite comme du texte.
    contenu = classeur({"F": [["petit", "grand"], [1e-7, 1e20]]})

    petit, grand = lignes_csv(connecteurs.vers_csv("mesures.xlsx", contenu))[1]

    assert (petit, grand) == ("0.0000001", "100000000000000000000")


# Douze chiffres significatifs au plus : openpyxl lui-même n'écrit pas les 17 chiffres d'un
# flottant (la perte serait celle du classeur, pas de la conversion).
NOMBRES_DE_CLASSEUR = st.floats(allow_nan=False, allow_infinity=False).map(
    lambda n: float(f"{n:.12g}")
)


@settings(max_examples=25)
@given(st.lists(NOMBRES_DE_CLASSEUR, min_size=1, max_size=10))
def test_tout_nombre_d_un_classeur_est_ecrit_en_entier_sans_exposant_et_sans_perte(
    nombres: list[float],
):
    # Bug attrapé : un nombre écrit avec un exposant (lu ensuite comme du texte) ou arrondi.
    contenu = classeur({"F": [["n"], *([n] for n in nombres)]})

    cellules = [ligne[0] for ligne in lignes_csv(connecteurs.vers_csv("n.xlsx", contenu))[1:]]

    assert len(cellules) == len(nombres)
    for cellule, nombre in zip(cellules, nombres, strict=True):
        assert "e" not in cellule.lower(), cellule
        assert Decimal(cellule) == Decimal(repr(nombre)), (cellule, nombre)


# --- Excel : en-tête et lignes vides ------------------------------------------------------------


def classeur_entete() -> bytes:
    lignes: list[list[Any]] = [
        [],
        [None, None, None, None],
        ["ville", None, "ca", "ca"],
        ["Paris", "a", 150, 1],
        [],
        ["Lyon", "b", 110, 2],
        [None, None, None, None],
    ]
    return classeur({"F": lignes})


def test_en_tete_vide_et_doublons_recoivent_leurs_noms_et_les_lignes_vides_sont_sautees(
    racine, id_projet
):
    # Bug attrapé : en-tête vide laissé vide ou doublon écrasé (DuckDB renomme à sa façon,
    # `ca_1`), en-tête cherché en ligne 1 alors qu'elle est vide, ou une ligne vide du milieu ou
    # de la fin devient une ligne de données vide.
    profil = projets.ajouter_source(racine, id_projet, "ventes.xlsx", classeur_entete())

    assert [c["nom"] for c in profil["colonnes"]] == ["ville", "colonne_2", "ca", "ca_2"]
    assert profil["lignes"] == 2
    assert col(profil, "ville")["manquants"] == 0
    assert sorted(col(profil, "ville")["exemples"]) == ["Lyon", "Paris"]


@pytest.mark.parametrize("plage", ["A1:B2", "A1:XFD5000"], ids=["courte", "gonflee"])
def test_la_plage_declaree_par_le_fichier_ne_change_pas_ce_qui_est_lu(racine, id_projet, plage):
    # Bug attrapé : openpyxl en lecture seule se fie à `<dimension>`. Périmée (exports de BI), la
    # feuille est tronquée sans avertissement ; gonflée, des millions de cellules vides sont lues.
    contenu = avec_dimension(classeur({"F": FEUILLE_VENTES}), plage)

    profil = projets.ajouter_source(racine, id_projet, "ventes.xlsx", contenu)

    assert profil["lignes"] == 3
    assert [c["nom"] for c in profil["colonnes"]] == ["ville", "jour", "ca"]


# --- Excel : plusieurs feuilles -----------------------------------------------------------------


FEUILLES_ATTENDUES = [
    {"nom": "2025", "lignes": 3, "colonnes": 2},
    {"nom": "Été 2026", "lignes": 2, "colonnes": 3},
]


def test_plusieurs_feuilles_sans_feuille_rendent_la_liste_a_choisir(racine, id_projet):
    # Bug attrapé : la première feuille est importée d'office, ou la feuille vide et la feuille
    # masquée sont proposées.
    contenu = classeur(CLASSEUR_MULTI, masquees=MASQUEES)

    resultat = projets.ajouter_source(racine, id_projet, "ventes.xlsx", contenu)

    assert resultat == {"etat": "feuille_a_choisir", "feuilles": FEUILLES_ATTENDUES}


def test_feuille_a_choisir_n_ecrit_rien(racine, id_projet):
    # Bug attrapé : une source (ou un profil, un contrat) est écrite avant de demander la feuille.
    avant = instantane(dossier(racine, id_projet))

    projets.ajouter_source(
        racine, id_projet, "ventes.xlsx", classeur(CLASSEUR_MULTI, masquees=MASQUEES)
    )

    assert instantane(dossier(racine, id_projet)) == avant


def test_vers_csv_rend_feuille_a_choisir_sans_csv():
    # Bug attrapé : `vers_csv` convertit la première feuille au lieu de demander laquelle.
    resultat = connecteurs.vers_csv("ventes.xlsx", classeur(CLASSEUR_MULTI, masquees=MASQUEES))

    assert resultat == {"etat": "feuille_a_choisir", "feuilles": FEUILLES_ATTENDUES}


def test_la_liste_des_feuilles_compte_lignes_et_colonnes_sans_l_en_tete():
    # Bug attrapé : la mesure sans garder les lignes compte l'en-tête ou la ligne la plus courte.
    contenu = classeur({"A": [["a", "b"], [1], [1, 2]], "B": [["a", "b", "c"], [1, 2, 3]]})

    resultat = connecteurs.vers_csv("ventes.xlsx", contenu)

    assert resultat["feuilles"] == [
        {"nom": "A", "lignes": 2, "colonnes": 2},
        {"nom": "B", "lignes": 1, "colonnes": 3},
    ]


def test_une_seule_feuille_visible_et_remplie_est_importee_sans_choix(racine, id_projet):
    # Bug attrapé : la feuille vide ou masquée compte, et un classeur à une seule vraie feuille
    # demande un choix inutile.
    contenu = classeur(
        {"Vide": [], "Données": FEUILLE_VENTES, "Cachée": [["x"], [1]]}, masquees=("Cachée",)
    )

    profil = projets.ajouter_source(racine, id_projet, "ventes.xlsx", contenu)

    assert profil["table"] == "ventes"
    assert profil["origine"]["feuille"] == "Données"


def test_le_graphe_rend_feuille_a_choisir_sans_classifieur_ni_source(racine, faux_classifieur):
    # Bug attrapé : le graphe appelle Jev (polarité) sur une réponse sans profil, ou transforme
    # la réponse en erreur, ou écrit un contrat.
    classifieur = faux_classifieur()
    graphe = build_graphe_projet(racine, classifieur)
    id_ = graphe.invoke({"action": "creer", "nom": "Ventes"})["resultat"]["id"]
    avant = instantane(dossier(racine, id_))

    sortie = graphe.invoke(
        {
            "action": "ajouter_source",
            "projet": id_,
            "nom_fichier": "ventes.xlsx",
            "contenu_b64": b64(classeur(CLASSEUR_MULTI, masquees=MASQUEES)),
        }
    )

    assert sortie["ok"] is True, sortie
    assert sortie["erreur"] is None
    assert sortie["resultat"] == {"etat": "feuille_a_choisir", "feuilles": FEUILLES_ATTENDUES}
    assert classifieur.appels == 0
    assert instantane(dossier(racine, id_)) == avant
    assert graphe.invoke({"action": "ouvrir", "projet": id_})["resultat"]["sources"] == []


def test_un_classeur_a_plusieurs_feuilles_cree_le_projet_sans_source_et_rend_les_feuilles(
    tmp_path: Path,
):
    # Spec 45 : depuis un fichier, un classeur à plusieurs feuilles n'est pas un refus. Le projet
    # reste créé (sans source) pour que l'interface l'ouvre sur le choix des feuilles. Bug
    # attrapé : `ok: false` (projet retiré, feuilles perdues), ou une source écrite sans choix.
    contenu = classeur({"Janvier": [["ville", "ca"], ["Paris", 150]], "Février": FEUILLE_VENTES})

    sortie = build_graphe_projet(tmp_path).invoke(
        {
            "action": "creer_depuis_fichier",
            "nom_fichier": "classeur.xlsx",
            "contenu_b64": b64(contenu),
        }
    )

    assert sortie["ok"] is True, sortie
    assert sortie["resultat"]["projet"]["nom"] == "classeur"
    assert sortie["resultat"]["source"]["etat"] == "feuille_a_choisir"
    assert [f["nom"] for f in sortie["resultat"]["source"]["feuilles"]] == ["Janvier", "Février"]
    assert [f["id"] for f in projets.lister_projets(tmp_path)] == ["classeur"]
    assert projets.ouvrir_projet(tmp_path, "classeur")["sources"] == []


# --- Excel : feuille choisie --------------------------------------------------------------------


def test_avec_feuille_la_table_s_appelle_fichier_underscore_feuille(racine, id_projet):
    # Bug attrapé : la table garde le nom du fichier seul (la 2e feuille écraserait la 1re).
    contenu = classeur(CLASSEUR_MULTI, masquees=MASQUEES)

    premiere = projets.ajouter_source(racine, id_projet, "ventes.xlsx", contenu, feuille="2025")
    seconde = projets.ajouter_source(racine, id_projet, "ventes.xlsx", contenu, feuille="Été 2026")

    assert premiere["table"] == "ventes_2025"
    assert premiere["lignes"] == 3
    assert premiere["origine"] == {"format": "xlsx", "feuille": "2025"}
    assert seconde["table"] == "ventes_ete_2026"
    assert [c["nom"] for c in seconde["colonnes"]] == ["ville", "ca", "marge"]
    tables = {s["table"] for s in projets.ouvrir_projet(racine, id_projet)["sources"]}
    assert tables == {"ventes_2025", "ventes_ete_2026"}


def test_le_graphe_transmet_la_feuille(racine):
    # Bug attrapé : `feuille` absent du schéma d'entrée du graphe, donc perdu (réponse
    # `feuille_a_choisir` en boucle dans l'interface).
    graphe = build_graphe_projet(racine)
    id_ = graphe.invoke({"action": "creer", "nom": "Ventes"})["resultat"]["id"]

    sortie = graphe.invoke(
        {
            "action": "ajouter_source",
            "projet": id_,
            "nom_fichier": "ventes.xlsx",
            "contenu_b64": b64(classeur(CLASSEUR_MULTI, masquees=MASQUEES)),
            "feuille": "2025",
        }
    )

    assert sortie["ok"] is True, sortie
    assert sortie["resultat"]["table"] == "ventes_2025"


@pytest.mark.parametrize("feuille", ["2027", "Brouillon"], ids=["inconnue", "masquee"])
def test_une_feuille_inconnue_ou_masquee_est_refusee(racine, id_projet, feuille):
    # Bug attrapé : une feuille absente donne une table vide, ou la feuille masquée (qui ne
    # compte pas) est importée quand même.
    avant = instantane(dossier(racine, id_projet))

    with pytest.raises(ErreurProjet):
        projets.ajouter_source(
            racine,
            id_projet,
            "ventes.xlsx",
            classeur(CLASSEUR_MULTI, masquees=MASQUEES),
            feuille=feuille,
        )

    assert instantane(dossier(racine, id_projet)) == avant


# --- Excel : refus ------------------------------------------------------------------------------


def test_le_plafond_de_decompression_refuse_une_bombe_et_accepte_un_classeur_dessous(
    racine, id_projet, monkeypatch
):
    # Bug attrapé : garde-fou absent (une bombe de décompression est ouverte par openpyxl), refus
    # sans dire quoi faire, ou plafond calculé sur `MAX_SOURCE_MO` seul (sans le facteur 20), qui
    # refuserait des classeurs légitimes.
    monkeypatch.setattr(config, "MAX_SOURCE_MO", 1)
    bombe = avec_membre_geant(classeur({"F": FEUILLE_VENTES}), 21 * 1024 * 1024)
    assert len(bombe) < 1024 * 1024  # sous la limite du fichier déposé
    avant = instantane(dossier(racine, id_projet))

    with pytest.raises(ErreurProjet, match="filtre ou agrège") as erreur:  # spec 22 : tutoiement
        projets.ajouter_source(racine, id_projet, "ventes.xlsx", bombe)

    refus_du_contenu(str(erreur.value))
    assert instantane(dossier(racine, id_projet)) == avant

    dessous = avec_membre_geant(classeur({"F": FEUILLE_VENTES}), 5 * 1024 * 1024)
    assert projets.ajouter_source(racine, id_projet, "ventes.xlsx", dessous)["lignes"] == 3


def test_un_classeur_chiffre_est_refuse_avec_le_mot_de_passe_a_retirer(racine, id_projet):
    # Bug attrapé : un classeur protégé par mot de passe (conteneur OLE, pas un ZIP) donne une
    # erreur obscure au lieu du correctif.
    entete_ole = bytes.fromhex("D0CF11E0A1B11AE1")
    contenu = (
        entete_ole
        + b"\0" * 504
        + "EncryptionInfo".encode("utf-16-le")
        + "EncryptedPackage".encode("utf-16-le")
        + b"\0" * 2048
    )
    avant = instantane(dossier(racine, id_projet))

    with pytest.raises(ErreurProjet) as erreur:
        projets.ajouter_source(racine, id_projet, "ventes.xlsx", contenu)

    assert "mot de passe" in str(erreur.value).lower()
    assert instantane(dossier(racine, id_projet)) == avant


def zip_sans_classeur() -> bytes:
    tampon = io.BytesIO()
    with zipfile.ZipFile(tampon, "w") as archive:
        archive.writestr("lisez-moi.txt", "rien")
    return tampon.getvalue()


@pytest.mark.parametrize(
    "contenu",
    [b"ville,ca\nParis,420\n", zip_sans_classeur()],
    ids=["texte", "zip-sans-classeur"],
)
def test_un_fichier_qui_n_est_pas_un_classeur_est_refuse_sans_trace_avec_un_correctif(
    racine, id_projet, contenu
):
    # Bug attrapé : l'exception d'openpyxl ou de zipfile remonte (trace de pile, chemin
    # temporaire) au lieu d'un refus lisible, ou le refus dit « illisible » sans dire quoi faire.
    avant = instantane(dossier(racine, id_projet))

    with pytest.raises(ErreurProjet) as erreur:
        projets.ajouter_source(racine, id_projet, "ventes.xlsx", contenu)

    message = str(erreur.value)
    assert re.search(r"réenregistre-le.*\.csv", message), message  # spec 22 : tutoiement
    refus_du_contenu(message)
    assert "Traceback" not in message
    assert not CHEMIN_DU_DISQUE.search(message), message
    assert instantane(dossier(racine, id_projet)) == avant


DTD_MEMBRE = b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY e "x">]><x>&e;</x>'


@pytest.mark.parametrize(
    "piege",
    [
        avec_dtd_apres_commentaire,
        lambda contenu: avec_membre(contenu, "xl/media/image1.svg", DTD_MEMBRE),
    ],
    ids=["apres-long-commentaire", "membre-sans-extension-xml"],
)
def test_un_doctype_dans_un_membre_du_classeur_est_refuse(racine, id_projet, piege):
    # Bug attrapé : le `DOCTYPE` n'est cherché que dans les premiers kilo-octets du membre (un
    # commentaire le pousse au-delà), ou que dans les `.xml`, `.rels` et `.vml`, alors que ce sont
    # les relations du classeur, pas les noms, qui disent quoi lire comme du XML.
    contenu = piege(classeur({"F": FEUILLE_VENTES}))
    avant = instantane(dossier(racine, id_projet))

    with pytest.raises(ErreurProjet, match="DOCTYPE") as erreur:
        projets.ajouter_source(racine, id_projet, "ventes.xlsx", contenu)

    refus_du_contenu(str(erreur.value))
    assert instantane(dossier(racine, id_projet)) == avant


def test_une_feuille_trop_grosse_une_fois_convertie_est_refusee(racine, id_projet, monkeypatch):
    # Bug attrapé : un texte partagé, écrit une fois dans l'archive et cité par des milliers de
    # cellules, donne un CSV de plusieurs dizaines de Mo que rien ne plafonne.
    monkeypatch.setattr(config, "MAX_SOURCE_MO", 1)
    texte = "x" * 2000
    contenu = classeur({"F": [["texte"], *([texte] for _ in range(6000))]})  # 12 Mo de CSV
    assert len(contenu) < 1024 * 1024  # sous la limite du fichier déposé
    avant = instantane(dossier(racine, id_projet))

    with pytest.raises(ErreurProjet, match="trop grosse une fois convertie") as erreur:
        projets.ajouter_source(racine, id_projet, "textes.xlsx", contenu)

    refus_du_contenu(str(erreur.value))
    assert instantane(dossier(racine, id_projet)) == avant


def test_le_plafond_de_cellules_compte_aussi_les_lignes_manquantes(racine, id_projet, monkeypatch):
    # Bug attrapé : seules les lignes sont plafonnées (200 000 lignes de 200 colonnes lues en
    # mémoire), ou les lignes vides ne comptent pour rien : un numéro de ligne énorme fait
    # parcourir autant de lignes vides, sans qu'aucun plafond ne s'applique.
    monkeypatch.setattr(config, "MAX_CELLULES_CLASSEUR", 10)
    avant = instantane(dossier(racine, id_projet))

    with pytest.raises(ErreurProjet, match="cellules") as erreur:
        projets.ajouter_source(racine, id_projet, "ventes.xlsx", classeur({"F": FEUILLE_VENTES}))

    refus_du_contenu(str(erreur.value))
    assert instantane(dossier(racine, id_projet)) == avant

    def ligne_lointaine(nom: str, donnees: bytes) -> bytes:
        if not nom.startswith("xl/worksheets/"):
            return donnees
        donnees, remplacements = re.subn(rb'<row r="4"', b'<row r="4000000000"', donnees)
        assert remplacements == 1
        return donnees.replace(b'r="A4"', b'r="A4000000000"')

    monkeypatch.setattr(config, "MAX_CELLULES_CLASSEUR", 10_000)
    contenu = reecrire(classeur({"F": FEUILLE_VENTES}), ligne_lointaine)
    with pytest.raises(ErreurProjet, match="cellules au plus"):
        connecteurs.vers_csv("ventes.xlsx", contenu)


def test_une_feuille_trop_large_est_refusee_des_la_liste_des_feuilles(monkeypatch):
    # Bug attrapé : la largeur n'est contrôlée qu'à la conversion ; la liste des feuilles lit
    # et garde une feuille de largeur quelconque.
    monkeypatch.setattr(config, "MAX_COLONNES", 3)
    contenu = classeur({"A": [["a", "b"], [1, 2]], "B": [["a", "b", "c", "d"], [1, 2, 3, 4]]})

    with pytest.raises(ErreurProjet, match="Trop de colonnes : 4, 3 au plus"):
        connecteurs.vers_csv("ventes.xlsx", contenu)


def test_un_classeur_a_trop_de_feuilles_est_refuse(monkeypatch):
    # Bug attrapé : chaque feuille est lue en entier pour la liste, sans borne sur leur nombre.
    monkeypatch.setattr(config, "MAX_FEUILLES_CLASSEUR", 2)
    contenu = classeur({nom: [["a"], [1]] for nom in ("A", "B", "C")})

    with pytest.raises(ErreurProjet, match="Trop de feuilles : 3, 2 au plus"):
        connecteurs.vers_csv("ventes.xlsx", contenu)


# --- Parquet ------------------------------------------------------------------------------------


CSV_EQUIVALENT = (
    b"ville,jour,ca,actif,quantite\n"
    b"Paris,2026-01-15,150.5,true,3\n"
    b"Lyon,2026-02-01,110.25,false,7\n"
    b"Lille,2026-03-10,70,true,\n"
)
SELECT_EQUIVALENT = (
    "SELECT * FROM (VALUES "
    "('Paris', DATE '2026-01-15', 150.5::DOUBLE, true, 3::BIGINT), "
    "('Lyon', DATE '2026-02-01', 110.25::DOUBLE, false, 7::BIGINT), "
    "('Lille', DATE '2026-03-10', 70.0::DOUBLE, true, NULL::BIGINT)"
    ") AS t(ville, jour, ca, actif, quantite)"
)


def test_un_parquet_donne_le_meme_profil_que_le_csv_equivalent(racine):
    # Bug attrapé : types perdus à la conversion (dates en texte, `70.0` au lieu de `70`, NULL
    # écrit « None »), donc un profil différent du CSV équivalent ; ou `origine.format` laissé à
    # « xlsx » ou absent pour un Parquet.
    contenu = parquet(SELECT_EQUIVALENT)
    converti = connecteurs.vers_csv("ventes.parquet", contenu)
    assert converti["origine"]["format"] == "parquet"
    assert converti["avertissements"] == []
    assert lignes_csv(converti)[0] == ["ville", "jour", "ca", "actif", "quantite"]

    depuis_csv = projets.creer_projet(racine, "Depuis CSV")["id"]
    depuis_parquet = projets.creer_projet(racine, "Depuis Parquet")["id"]
    profil_csv = projets.ajouter_source(racine, depuis_csv, "ventes.csv", CSV_EQUIVALENT)

    profil = projets.ajouter_source(racine, depuis_parquet, "ventes.parquet", contenu)

    assert profil["origine"]["format"] == "parquet"
    assert profil["origine"].get("feuille") is None
    # Spec 22 : `depose_le` diffère d'un dépôt à l'autre ; l'empreinte porte sur le CSV obtenu,
    # dont l'écriture peut différer de celle du CSV équivalent.
    # Spec 27 : le compte rendu du dépôt n'est pas un fait du profil.
    sans = {"origine", "fichier", "empreinte", "depose_le", "compte_rendu"}
    assert {k: v for k, v in profil.items() if k not in sans} == {
        k: v for k, v in profil_csv.items() if k not in sans
    }


SELECT_IMBRIQUE = (
    "SELECT 'Paris' AS ville, 420::BIGINT AS ca, {'a': 1} AS detail, [1, 2] AS tags, "
    "MAP {'k': 1} AS attributs"
)


def test_les_colonnes_imbriquees_sont_retirees_nommees_et_absentes_du_profil(racine, id_projet):
    # Bug attrapé : STRUCT, LIST ou MAP écrits en texte (« {'a': 1} ») dans le CSV, retirés sans
    # prévenir, ou la colonne retirée du CSV reste dans le profil.
    contenu = parquet(SELECT_IMBRIQUE)
    resultat = connecteurs.vers_csv("stocks.parquet", contenu)

    assert lignes_csv(resultat) == [["ville", "ca"], ["Paris", "420"]]
    texte = " ".join(str(a) for a in resultat["avertissements"])
    for nom in ("detail", "tags", "attributs"):
        assert nom in texte, resultat["avertissements"]

    profil = projets.ajouter_source(racine, id_projet, "stocks.parquet", contenu)

    assert [c["nom"] for c in profil["colonnes"]] == ["ville", "ca"]


def test_un_parquet_trop_gros_une_fois_converti_est_refuse(racine, id_projet, monkeypatch):
    # Bug attrapé : un petit fichier très compressé donne un CSV de plusieurs dizaines de Mo,
    # écrit et profilé sans plafond.
    monkeypatch.setattr(config, "MAX_SOURCE_MO", 1)
    contenu = parquet("SELECT repeat('x', 200) AS texte FROM range(100000)")  # 20 Mo de texte
    assert len(contenu) < 1024 * 1024  # sous la limite du fichier déposé
    avant = instantane(dossier(racine, id_projet))

    with pytest.raises(ErreurProjet, match="trop gros une fois converti") as erreur:
        projets.ajouter_source(racine, id_projet, "textes.parquet", contenu)

    refus_du_contenu(str(erreur.value))
    assert instantane(dossier(racine, id_projet)) == avant


def test_un_parquet_sans_colonne_plate_est_refuse(racine, id_projet):
    # Bug attrapé : une source sans aucune colonne est écrite (CSV vide, profil vide).
    contenu = parquet("SELECT {'a': 1} AS detail, [1, 2] AS tags")
    avant = instantane(dossier(racine, id_projet))

    with pytest.raises(ErreurProjet) as erreur:
        projets.ajouter_source(racine, id_projet, "stocks.parquet", contenu)

    refus_du_contenu(str(erreur.value))
    assert instantane(dossier(racine, id_projet)) == avant


def test_le_graphe_refuse_un_faux_parquet_avec_ok_false_sans_trace_ni_chemin(racine):
    # Bug attrapé : l'erreur de lecture Parquet n'est pas une `ErreurProjet` et devient l'erreur
    # générique ou fait planter le graphe, ou le message de DuckDB remonte tel quel, avec le
    # chemin du fichier temporaire.
    graphe = build_graphe_projet(racine)
    id_ = graphe.invoke({"action": "creer", "nom": "Ventes"})["resultat"]["id"]
    avant = instantane(dossier(racine, id_))

    sortie = graphe.invoke(
        {
            "action": "ajouter_source",
            "projet": id_,
            "nom_fichier": "stocks.parquet",
            "contenu_b64": b64(b"ville,ca\nParis,420\n"),
        }
    )

    assert sortie["ok"] is False
    message = sortie["erreur"]
    assert isinstance(message, str) and message.strip()
    assert message != ERREUR_GENERIQUE
    refus_du_contenu(message)
    assert "Traceback" not in message
    assert str(racine) not in message
    assert tempfile.gettempdir() not in message
    assert not CHEMIN_DU_DISQUE.search(message), message
    assert instantane(dossier(racine, id_)) == avant

    # Le graphe retire les chemins de ses messages : le refus du dépôt lui-même n'en cite aucun.
    with pytest.raises(ErreurProjet) as erreur:
        projets.ajouter_source(racine, id_, "stocks.parquet", b"ville,ca\nParis,420\n")
    direct = str(erreur.value)
    assert direct.strip()
    refus_du_contenu(direct)
    assert "Traceback" not in direct
    assert str(racine) not in direct
    assert tempfile.gettempdir() not in direct
    assert not CHEMIN_DU_DISQUE.search(direct), direct
    assert instantane(dossier(racine, id_)) == avant


class ConnexionEspionnee:
    """Enveloppe d'une vraie connexion : relève ses réglages juste avant sa fermeture."""

    REGLAGES = ("allow_community_extensions", "lock_configuration", "enable_external_access")

    def __init__(self, con: duckdb.DuckDBPyConnection) -> None:
        self._con = con
        self.releve: dict[str, Any] | None = None

    def __getattr__(self, nom: str) -> Any:
        return getattr(self._con, nom)

    def relever(self) -> None:
        if self.releve is None:
            colonnes = ", ".join(f"current_setting('{r}')" for r in self.REGLAGES)
            ligne = self._con.execute(f"SELECT {colonnes}").fetchone()
            self.releve = dict(zip(self.REGLAGES, ligne or (), strict=True))

    def close(self) -> None:
        self.relever()
        self._con.close()

    def __enter__(self) -> "ConnexionEspionnee":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()


def test_la_connexion_de_conversion_d_un_parquet_refuse_les_extensions_communautaires(
    monkeypatch,
):
    # Bug attrapé : `connecteurs._verrouiller` oublie `allow_community_extensions` (seul le verrou
    # de `requetes` le pose). Espion sur `duckdb.connect`, faute d'interface publique : il rend une
    # vraie connexion enveloppée et relève ses réglages avant la fermeture.
    reel = duckdb.connect
    with tempfile.TemporaryDirectory() as tmp:
        chemin = Path(tmp) / "f.parquet"
        con = reel()
        con.execute(f"COPY (SELECT 'Paris' AS ville, 420 AS ca) TO '{chemin}' (FORMAT parquet)")
        con.close()
        contenu = chemin.read_bytes()
    ouvertes: list[ConnexionEspionnee] = []

    def connect(*args: Any, **kwargs: Any) -> ConnexionEspionnee:
        ouvertes.append(ConnexionEspionnee(reel(*args, **kwargs)))
        return ouvertes[-1]

    monkeypatch.setattr(duckdb, "connect", connect)

    connecteurs.vers_csv("ventes.parquet", contenu)

    assert ouvertes, "la conversion n'a ouvert aucune connexion DuckDB"
    for espion in ouvertes:
        espion.relever()  # sans effet si la connexion a déjà été fermée (relevé fait)
        assert espion.releve == {
            "allow_community_extensions": False,
            "lock_configuration": True,
            "enable_external_access": False,
        }


# --- Requêtes sur les sources converties --------------------------------------------------------


def test_interroger_lit_la_source_venue_d_excel_et_celle_venue_de_parquet(racine, id_projet):
    # Bug attrapé : le CSV converti n'est pas au format attendu par `read_csv` (en-tête,
    # séparateur, dates), ou le chargement des sources ignore les tables converties.
    projets.ajouter_source(racine, id_projet, "ventes.xlsx", classeur({"F": FEUILLE_VENTES}))
    projets.ajouter_source(
        racine,
        id_projet,
        "stocks.parquet",
        parquet(
            "SELECT * FROM (VALUES ('Paris', 5::BIGINT), ('Lyon', 8::BIGINT), "
            "('Lille', 2::BIGINT)) AS t(ville, stock)"
        ),
    )

    resultat = interroger(
        racine,
        id_projet,
        "SELECT v.ville, v.ca, s.stock, CAST(v.jour AS VARCHAR) AS jour "
        "FROM ventes v JOIN stocks s USING (ville) ORDER BY v.ca DESC",
        "ventes-et-stocks",
        "Ventes et stocks par ville",
    )

    assert resultat.ok is True, resultat.texte
    analyse = dossier(racine, id_projet) / "analyses" / "ventes-et-stocks.csv"
    assert list(csv.reader(io.StringIO(analyse.read_text(encoding="utf-8")))) == [
        ["ville", "ca", "stock", "jour"],
        ["Paris", "150", "5", "2026-01-15"],
        ["Lyon", "110", "8", "2026-02-01"],
        ["Lille", "70", "2", "2026-03-10"],
    ]
