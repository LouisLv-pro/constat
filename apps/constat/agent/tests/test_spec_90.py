"""Spec 90 : source liée à un fichier CSV du poste.

Lier un fichier le dépose comme un dépôt à la main et retient son chemin dans
`<projet>/liens.json`. `actualiser` redépose le fichier quand son contenu a changé, sans le lire si
sa taille et sa date n'ont pas bougé. Un fichier en erreur laisse à la source ses dernières
données et n'arrête pas les autres. Le chemin ne sort ni vers le modèle, ni dans l'export, ni
dans les traces.

Les fichiers liés vivent hors du dossier des données, dans un dossier au nom rare (`MARQUEUR`) :
sa présence dans un texte prouve qu'un chemin a fui. Leur date est posée par `os.utime`, jamais par
l'attente. `liens._lire_octets`, seule lecture du fichier lié, est enrobé pour compter les lectures,
refuser l'accès ou modifier le fichier pendant la lecture.
"""

import base64
import contextlib
import hashlib
import io
import json
import os
import threading
import zipfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from constat import config, contrats, liens, middleware, projets, qualite, requetes
from constat.graphe_projet import build_graphe_projet
from constat.projets import ErreurProjet
from constat.traces import masquer

MARQUEUR = "exports_qzx"
SECONDE = 1_000_000_000
DATE_INITIALE = 1_790_000_000 * SECONDE

VENTES = b"ville,ca\nParis,150\nLyon,100\n"  # total 250
VENTES_SUITE = b"ville,ca\nParis,150\nLyon,100\nLille,60\n"  # total 310
ACHATS = b"ville,ca\nParis,40\nLyon,30\n"  # total 70
TROP_GROS = b"ville,ca\n" + b"Paris,1\n" * 140_000  # un peu plus d'1 Mo


# --- Outils communs -----------------------------------------------------------------------------


def poser(chemin: Path, contenu: bytes, date_ns: int = DATE_INITIALE) -> Path:
    """Écrit le fichier avec une date de modification choisie."""
    chemin.parent.mkdir(parents=True, exist_ok=True)
    chemin.write_bytes(contenu)
    os.utime(chemin, ns=(date_ns, date_ns))
    return chemin


def reecrire(chemin: Path, contenu: bytes) -> None:
    """Réécrit le fichier, une seconde plus tard."""
    poser(chemin, contenu, chemin.stat().st_mtime_ns + SECONDE)


def b64(contenu: bytes) -> str:
    return base64.b64encode(contenu).decode("ascii")


def reussite(sortie: dict) -> Any:
    assert sortie["ok"] is True, sortie
    return sortie["resultat"]


def colonne(objet: dict, nom: str) -> dict:
    return next(c for c in objet["colonnes"] if c["nom"] == nom)


def sans_date(profil: dict) -> dict:
    return {cle: valeur for cle, valeur in profil.items() if cle != "depose_le"}


class Projet:
    """Un projet neuf dans `racine`, son graphe, et ce que ses sources contiennent."""

    def __init__(self, racine: Path, nom: str = "Atelier", classifieur: Any = None) -> None:
        self.racine = racine
        self.id = projets.creer_projet(racine, nom)["id"]
        self.dossier = racine / "projets" / self.id
        self.graphe = build_graphe_projet(racine, classifieur=classifieur)

    def lier(self, chemin: Path | str) -> dict:
        return liens.lier(self.racine, self.id, str(chemin))

    def deposer(self, nom_fichier: str, contenu: bytes) -> dict:
        return projets.ajouter_source(self.racine, self.id, nom_fichier, contenu)

    def actualiser(self) -> dict[str, dict]:
        """Le résultat d'`actualiser`, par table (une seule entrée par table)."""
        resultats = liens.actualiser(self.racine, self.id)
        par_table = {r["table"]: r for r in resultats}
        assert len(par_table) == len(resultats), resultats
        return par_table

    def agir(self, action: str, **entree: Any) -> dict[str, Any]:
        entree_graphe: Any = {"action": action, "projet": self.id, **entree}
        return self.graphe.invoke(entree_graphe)

    def liens(self) -> dict[str, dict]:
        return liens.lire(self.dossier)

    def tables(self) -> set[str]:
        return set(projets.profils_des_sources(self.dossier))

    def nb_depots(self, table: str) -> int:
        return len(qualite.lire_depots(self.racine, self.id, table))

    def total(self, table: str) -> int:
        """Somme de `ca`, lue par une vraie requête : la source est interrogeable."""
        sql = f"SELECT sum(ca) AS total FROM {table}"
        rendu = requetes.interroger(self.racine, self.id, sql, "total", "Essai spec 90")
        assert rendu.ok, rendu.texte
        ((valeur,),) = requetes.lire_analyse(self.racine, self.id, "total")["lignes"]
        return int(float(valeur))


@pytest.fixture
def racine(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Dossier des données temporaire (`CONSTAT_DATA_DIR`), jamais `~/.constat`."""
    dossier = tmp_path / "donnees"
    monkeypatch.setenv("CONSTAT_DATA_DIR", str(dossier))
    monkeypatch.setattr(config, "DATA_DIR", dossier, raising=False)
    return dossier


@pytest.fixture
def exports(tmp_path: Path) -> Path:
    """Dossier de l'utilisateur, hors des données, où vivent les fichiers liés."""
    dossier = tmp_path / MARQUEUR
    dossier.mkdir()
    return dossier


@pytest.fixture
def p(racine: Path) -> Projet:
    return Projet(racine)


@pytest.fixture
def ventes(p: Projet, exports: Path) -> Path:
    """Le fichier `ventes.csv`, déjà lié au projet `p`."""
    chemin = poser(exports / "ventes.csv", VENTES)
    p.lier(chemin)
    return chemin


@pytest.fixture
def enrober_lecture(monkeypatch: pytest.MonkeyPatch) -> Callable[..., list[str]]:
    """`enrober_lecture(avant=f, apres=g)` : appelle `f(chemin)` avant et `g(chemin)` après chaque
    lecture d'un fichier lié. Rend la liste, tenue à jour, des noms des fichiers lus."""
    vraie_lecture = liens._lire_octets

    def poser_enrobage(
        avant: Callable[[Path], None] | None = None, apres: Callable[[Path], None] | None = None
    ) -> list[str]:
        lus: list[str] = []

        def lire(chemin: Path) -> bytes:
            lus.append(chemin.name)
            if avant:
                avant(chemin)
            contenu = vraie_lecture(chemin)
            if apres:
                apres(chemin)
            return contenu

        monkeypatch.setattr(liens, "_lire_octets", lire)
        return lus

    return poser_enrobage


# --- Lier ---------------------------------------------------------------------------------------


def test_lier_donne_le_profil_et_le_contrat_d_un_depot_et_ecrit_le_lien(p, exports):
    # Bug attrapé : la liaison a son propre chemin de dépôt (autre nom de table, contrat ou
    # compte rendu absent), ou le lien retient l'empreinte du CSV normalisé, pas du fichier.
    contenu = "Ville;CA net\nParis;1 150,5\nLyon;100\n".encode("cp1252")
    chemin = poser(exports / "Ventes 2026.csv", contenu)
    temoin = Projet(p.racine, "Temoin")
    depose = temoin.deposer(chemin.name, contenu)

    lie = p.lier(chemin)

    assert lie["table"] == "ventes_2026"
    assert sans_date(lie) == sans_date(depose)
    assert contrats.lire_contrat(p.racine, p.id, "ventes_2026") == contrats.lire_contrat(
        temoin.racine, temoin.id, "ventes_2026"
    )
    assert p.liens() == {
        "ventes_2026": {
            "chemin_fichier": str(chemin),
            "taille": len(contenu),
            "modifie_ns": DATE_INITIALE,
            "sha256": hashlib.sha256(contenu).hexdigest(),
        }
    }
    assert json.loads((p.dossier / "liens.json").read_text(encoding="utf-8")) == p.liens()


@pytest.mark.parametrize(
    "saisie",
    [
        pytest.param('"{dossier}/ventes.csv"', id="guillemets-doubles"),
        pytest.param("'{dossier}/ventes.csv'", id="guillemets-simples"),
        pytest.param("  {dossier}/ventes.csv \n", id="espaces-de-bord"),
        pytest.param("~/ventes.csv", id="tilde"),
    ],
)
def test_le_chemin_colle_est_nettoye_et_le_tilde_developpe(p, exports, monkeypatch, saisie):
    # Bug attrapé : un chemin collé depuis le Finder ou un terminal est refusé comme relatif,
    # ou le lien garde `~` ou les guillemets et ne se retrouve plus à l'actualisation.
    monkeypatch.setenv("HOME", str(exports))
    chemin = poser(exports / "ventes.csv", VENTES)

    p.lier(saisie.format(dossier=exports))

    assert p.liens()["ventes"]["chemin_fichier"] == str(chemin)


@pytest.mark.parametrize(
    "contenu",
    [
        pytest.param(b"", id="vide"),
        pytest.param(b"\x00\x01", id="illisible"),
        pytest.param(TROP_GROS, id="trop-gros"),
    ],
)
def test_un_depot_refuse_a_la_liaison_n_ecrit_ni_lien_ni_source(p, exports, monkeypatch, contenu):
    # Bug attrapé : le lien est écrit avant le dépôt et reste après son refus, ou le refus du
    # dépôt est remplacé par un autre message.
    monkeypatch.setattr(config, "MAX_SOURCE_MO", 1)
    chemin = poser(exports / "ventes.csv", contenu)
    with pytest.raises(ErreurProjet) as refus_du_depot:
        p.deposer("ventes.csv", contenu)

    with pytest.raises(ErreurProjet) as refus:
        p.lier(chemin)

    assert str(refus.value) == str(refus_du_depot.value)
    assert p.liens() == {}
    assert p.tables() == set()


def test_lier_un_fichier_du_nom_d_une_source_garde_son_contrat_et_ses_polarites(p, exports):
    # Bug attrapé : la source existante est supprimée puis recréée (contrat et polarité perdus),
    # ou une seconde table `ventes_2` est créée au lieu de lier la première.
    p.deposer("ventes.csv", VENTES)
    projets.definir_polarite(p.racine, p.id, "ventes", "ca", "LOWER_IS_BETTER")
    contrat = contrats.lire_contrat(p.racine, p.id, "ventes")
    contrat["grain"] = "une ligne = une ville"
    contrats.definir_contrat(p.racine, p.id, "ventes", contrat)

    profil = p.lier(poser(exports / "ventes.csv", VENTES_SUITE))

    assert p.tables() == {"ventes"} == set(p.liens())
    assert p.total("ventes") == 310
    assert colonne(profil, "ca")["polarite"] == "LOWER_IS_BETTER"
    assert contrats.lire_contrat(p.racine, p.id, "ventes")["grain"] == "une ligne = une ville"


def test_relier_une_source_a_un_autre_dossier_change_le_fichier_suivi(p, ventes, exports):
    # Bug attrapé : l'ancien lien l'emporte, et la source suit encore l'ancien fichier.
    nouveau = poser(exports / "nouveau" / "ventes.csv", ACHATS)

    p.lier(nouveau)
    reecrire(ventes, VENTES_SUITE)

    assert p.liens()["ventes"]["chemin_fichier"] == str(nouveau)
    assert p.actualiser()["ventes"]["etat"] == "a_jour"
    assert p.total("ventes") == 70


# --- Chemins refusés ----------------------------------------------------------------------------


def chemin_relatif(exports: Path, racine: Path) -> str:
    poser(exports / "ventes.csv", VENTES)
    return "ventes.csv"  # le dossier courant est `exports` : le fichier existe


def dossier_en_csv(exports: Path, racine: Path) -> str:
    (exports / "ventes.csv").mkdir()
    return str(exports / "ventes.csv")


def autre_extension(exports: Path, racine: Path) -> str:
    return str(poser(exports / "ventes.txt", VENTES))


def symbolique_vers_txt(exports: Path, racine: Path) -> str:
    (exports / "ventes.csv").symlink_to(poser(exports / "secret.txt", VENTES))
    return str(exports / "ventes.csv")


def dans_les_donnees(exports: Path, racine: Path) -> str:
    return str(poser(racine / "ventes.csv", VENTES))


def symbolique_vers_les_donnees(exports: Path, racine: Path) -> str:
    (exports / "ventes.csv").symlink_to(poser(racine / "ventes.csv", VENTES))
    return str(exports / "ventes.csv")


def fichier_absent(exports: Path, racine: Path) -> str:
    return str(exports / "ventes.csv")


@pytest.mark.parametrize(
    "preparer",
    [
        chemin_relatif,
        dossier_en_csv,
        autre_extension,
        symbolique_vers_txt,
        dans_les_donnees,
        symbolique_vers_les_donnees,
        fichier_absent,
    ],
)
def test_un_chemin_non_admis_est_refuse_sans_lecture_ni_ecriture(
    p, exports, monkeypatch, enrober_lecture, preparer
):
    # Bug attrapé : l'extension ou le dossier des données est contrôlé sur le chemin saisi, pas
    # sur le fichier réel (un lien symbolique passe), un chemin relatif est résolu depuis le
    # dossier du serveur, ou le refus lève une `OSError` brute qui cite le dossier.
    monkeypatch.chdir(exports)
    saisie = preparer(exports, p.racine)
    lus = enrober_lecture()

    with pytest.raises(ErreurProjet) as refus:
        p.lier(saisie)

    assert MARQUEUR not in str(refus.value)
    assert lus == []
    assert p.liens() == {}
    assert p.tables() == set()


def test_un_fichier_lie_remplace_par_un_lien_vers_un_autre_type_n_est_plus_lu(
    p, ventes, exports, enrober_lecture
):
    # Bug attrapé : l'extension réelle n'est contrôlée qu'à la liaison ; un lien symbolique posé
    # ensuite à la place du CSV fait lire n'importe quel fichier du poste.
    secret = poser(exports / "secret.txt", VENTES_SUITE, DATE_INITIALE + SECONDE)
    ventes.unlink()
    ventes.symlink_to(secret)
    lus = enrober_lecture()

    assert p.actualiser()["ventes"]["etat"] == "refusee"
    assert lus == []
    assert p.total("ventes") == 250


# --- Actualiser ---------------------------------------------------------------------------------


def test_un_fichier_inchange_est_a_jour_sans_etre_lu(p, ventes, enrober_lecture):
    # Bug attrapé : chaque retour sur la fenêtre relit et hache tous les fichiers liés.
    lus = enrober_lecture()

    assert p.actualiser() == {"ventes": {"table": "ventes", "etat": "a_jour", "message": ""}}
    assert lus == []


def test_une_date_changee_au_contenu_identique_n_ajoute_aucun_depot(p, ventes, enrober_lecture):
    # Bug attrapé : un export réécrit à l'identique redépose la source (journal gonflé, rejeux
    # proposés pour rien), ou la nouvelle date n'est pas retenue et le fichier est relu sans fin.
    lus = enrober_lecture()
    reecrire(ventes, VENTES)

    resultat = p.actualiser()["ventes"]

    assert resultat["etat"] == "a_jour" and "source" not in resultat
    assert p.nb_depots("ventes") == 1
    assert p.liens()["ventes"]["modifie_ns"] == DATE_INITIALE + SECONDE
    assert lus == ["ventes.csv"]
    p.actualiser()
    assert lus == ["ventes.csv"]


@pytest.mark.parametrize(
    ("contenu", "decalage", "total"),
    [
        pytest.param(VENTES_SUITE, SECONDE, 310, id="taille-et-date"),
        pytest.param(VENTES.replace(b"150", b"950"), SECONDE, 1050, id="date-seule"),
        pytest.param(VENTES_SUITE, 0, 310, id="taille-seule"),
    ],
)
def test_un_contenu_change_redepose_la_source_et_rend_son_compte_rendu(
    p, ventes, enrober_lecture, contenu, decalage, total
):
    # Bug attrapé : seule la date (ou seule la taille) est comparée, le profil est rendu sans son
    # compte rendu, ou le redépôt retire le lien comme un dépôt à la main : la source ne serait
    # actualisée qu'une fois.
    lus = enrober_lecture()
    poser(ventes, contenu, DATE_INITIALE + decalage)

    resultat = p.actualiser()["ventes"]

    assert resultat["etat"] == "actualisee"
    assert resultat["source"]["table"] == "ventes"
    assert resultat["source"]["compte_rendu"]["derive"]["constats"] != []
    assert lus == ["ventes.csv"]
    assert p.total("ventes") == total
    assert p.nb_depots("ventes") == 2
    assert p.liens()["ventes"]["sha256"] == hashlib.sha256(contenu).hexdigest()
    assert p.actualiser()["ventes"]["etat"] == "a_jour"


def test_une_source_archivee_n_est_verifiee_qu_une_fois_desarchivee(p, ventes, enrober_lecture):
    # Bug attrapé : une source archivée est encore lue et redéposée, ou son lien est retiré à
    # l'archivage et la source désarchivée ne suit plus son fichier.
    lus = enrober_lecture()
    projets.definir_etat_source(p.racine, p.id, "ventes", archive=True)
    reecrire(ventes, VENTES_SUITE)

    assert p.actualiser() == {}
    assert lus == []
    assert p.nb_depots("ventes") == 1

    projets.definir_etat_source(p.racine, p.id, "ventes", archive=False)

    assert p.actualiser()["ventes"]["etat"] == "actualisee"
    assert p.total("ventes") == 310


# --- Erreurs ------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("cas", "etat", "extrait"),
    [
        pytest.param("absent", "introuvable", "introuvable", id="absent"),
        pytest.param("refuse", "acces_refuse", "Réglages Système", id="acces-refuse"),
        pytest.param(b"", "refusee", "Le fichier est vide.", id="vide"),
        pytest.param(TROP_GROS, "refusee", "Fichier trop gros : 1 Mo au plus.", id="trop-gros"),
    ],
)
def test_un_fichier_en_erreur_garde_les_donnees_et_n_arrete_pas_les_autres(
    p, exports, monkeypatch, enrober_lecture, cas, etat, extrait
):
    # Bug attrapé : la première source en erreur interrompt la boucle, son lien est oublié, ses
    # données sont effacées, ou le message cite le dossier de l'utilisateur.
    # `achats`, en erreur, est liée la première et précède `ventes` dans l'ordre alphabétique.
    monkeypatch.setattr(config, "MAX_SOURCE_MO", 1)
    achats = poser(exports / "achats.csv", ACHATS)
    ventes = poser(exports / "ventes.csv", VENTES)
    p.lier(achats)
    p.lier(ventes)
    lien = p.liens()["achats"]["chemin_fichier"]
    reecrire(ventes, VENTES_SUITE)
    if cas == "absent":
        achats.unlink()
    elif cas == "refuse":
        reecrire(achats, VENTES)

        def refuser(chemin: Path) -> None:
            if chemin.name == "achats.csv":
                raise PermissionError(1, "Operation not permitted", str(chemin))

        enrober_lecture(avant=refuser)
    else:
        reecrire(achats, cas)

    resultats = p.actualiser()

    assert resultats["achats"]["etat"] == etat
    assert extrait in resultats["achats"]["message"]
    assert MARQUEUR not in resultats["achats"]["message"]
    assert "source" not in resultats["achats"]
    assert p.total("achats") == 70
    assert p.nb_depots("achats") == 1
    assert p.liens()["achats"]["chemin_fichier"] == lien
    assert resultats["ventes"]["etat"] == "actualisee"
    assert p.total("ventes") == 310


def test_un_fichier_introuvable_donne_la_date_des_donnees_et_reprend_a_son_retour(p, ventes):
    # Bug attrapé : le message donne la date du jour au lieu de celle des données en place, ou le
    # lien d'un volume débranché est retiré et le fichier revenu n'est plus suivi.
    depose_le = projets.profils_des_sources(p.dossier)["ventes"]["depose_le"]
    for fichier in (p.dossier / "sources").glob("ventes.*.json"):
        texte = fichier.read_text(encoding="utf-8")
        fichier.write_text(texte.replace(depose_le, "2031-07-14T10:00:00+00:00"), encoding="utf-8")
    ventes.unlink()

    message = p.actualiser()["ventes"]["message"]

    assert "ventes.csv" in message
    assert "2031" in message and "14" in message
    poser(ventes, VENTES_SUITE, DATE_INITIALE + SECONDE)
    assert p.actualiser()["ventes"]["etat"] == "actualisee"
    assert p.total("ventes") == 310


def test_un_fichier_modifie_pendant_la_lecture_n_est_depose_qu_a_l_essai_suivant(
    p, ventes, enrober_lecture
):
    # Bug attrapé : la moitié d'un export en cours d'écriture est déposée, ou la nouvelle date
    # est retenue sans dépôt et le contenu final n'est jamais lu.
    partiel = VENTES + b"Lille,1\n"
    reecrire(ventes, partiel)
    lus = enrober_lecture(apres=lambda chemin: reecrire(chemin, VENTES_SUITE))

    resultat = p.actualiser()["ventes"]

    assert resultat["etat"] == "en_ecriture" and resultat["message"]
    assert "source" not in resultat
    assert lus == ["ventes.csv"]
    assert p.nb_depots("ventes") == 1
    assert p.total("ventes") == 250

    enrober_lecture()  # l'écriture est finie
    assert p.actualiser()["ventes"]["etat"] == "actualisee"
    assert p.total("ventes") == 310


def test_un_fichier_des_liens_illisible_ne_lie_rien_et_n_est_pas_ecrase(p, ventes, exports):
    # Bug attrapé : `liens.json` abîmé fait échouer l'ouverture du projet, ou se lit comme vide et
    # la liaison suivante l'écrase, avec tous les autres liens.
    abime = b'{"ventes": {"chemin_fichier": '
    (p.dossier / "liens.json").write_bytes(abime)
    reecrire(ventes, VENTES_SUITE)

    assert reussite(p.agir("ouvrir"))["liens"] == {}
    assert p.actualiser() == {}
    with contextlib.suppress(ErreurProjet):
        p.lier(poser(exports / "achats.csv", ACHATS))

    assert (p.dossier / "liens.json").read_bytes() == abime
    assert p.total("ventes") == 250


# --- Retirer le lien ----------------------------------------------------------------------------


def test_delier_garde_la_source_et_arrete_le_suivi(p, ventes):
    # Bug attrapé : délier supprime la source, ou n'enlève que l'affichage du lien et la source
    # continue de changer.
    liens.delier(p.racine, p.id, "ventes")
    reecrire(ventes, VENTES_SUITE)

    assert p.liens() == {}
    assert p.actualiser() == {}
    assert p.total("ventes") == 250


def test_supprimer_la_source_retire_son_lien_sans_toucher_au_fichier(p, ventes):
    # Bug attrapé : le lien survit à la suppression et l'actualisation suivante recrée la source,
    # ou le fichier de l'utilisateur est supprimé avec elle.
    reussite(p.agir("supprimer_source", table="ventes"))
    assert ventes.read_bytes() == VENTES
    reecrire(ventes, VENTES_SUITE)

    assert p.liens() == {}
    assert p.actualiser() == {}
    assert p.tables() == set()


def test_redeposer_a_la_main_retire_le_lien_et_le_dit(p, ventes):
    # Bug attrapé : le lien reste et le fichier lié écrase plus tard le dépôt, il est cherché par
    # nom de fichier et pas par table (« VENTES.csv »), un dépôt refusé le retire quand même, ou
    # chaque dépôt ordinaire annonce un lien retiré.
    refus = p.agir("ajouter_source", nom_fichier="VENTES.csv", contenu_b64=b64(b"\x00\x01"))
    assert refus["ok"] is False
    assert set(p.liens()) == {"ventes"}

    depot = {"nom_fichier": "VENTES.csv", "contenu_b64": b64(ACHATS)}
    premier = reussite(p.agir("ajouter_source", **depot))
    second = reussite(p.agir("ajouter_source", **depot))
    reecrire(ventes, VENTES_SUITE)

    assert premier["table"] == "ventes" and premier["lien_retire"] is True
    assert not second.get("lien_retire")
    assert p.liens() == {}
    assert p.actualiser() == {}
    assert p.total("ventes") == 70


@pytest.mark.parametrize("geste", ["depot", "suppression"])
def test_un_geste_pendant_la_verification_l_emporte(p, ventes, enrober_lecture, geste):
    # Bug attrapé : fermer le sélecteur de fichiers rend le focus à la fenêtre et lance une
    # vérification ; elle écrase le dépôt à la main, ou recrée la source supprimée.
    actions: dict[str, tuple[str, dict[str, str]]] = {
        "depot": (
            "ajouter_source",
            {"nom_fichier": "ventes.csv", "contenu_b64": b64(ACHATS)},
        ),
        "suppression": ("supprimer_source", {"table": "ventes"}),
    }
    action, entree = actions[geste]
    sorties: list[dict] = []
    fil = threading.Thread(target=lambda: sorties.append(p.agir(action, **entree)))

    def agir_pendant_la_lecture(_: Path) -> None:
        fil.start()
        fil.join(timeout=1)  # sans verrou, le geste finit ici, avant l'écriture de la vérification

    enrober_lecture(apres=agir_pendant_la_lecture)
    reecrire(ventes, VENTES_SUITE)
    p.actualiser()
    fil.join(timeout=30)

    reussite(sorties[0])
    assert p.liens() == {}
    assert p.tables() == (set() if geste == "suppression" else {"ventes"})
    if geste == "depot":
        assert p.total("ventes") == 70


# --- Graphe `projet` --------------------------------------------------------------------------


def test_les_actions_du_graphe_lient_ouvrent_actualisent_et_delient(p, exports, enrober_lecture):
    # Bug attrapé : une action non branchée ou un argument perdu, un refus qui lève au lieu de
    # rendre `ok: false`, ou `ouvrir` qui lit les fichiers liés ou rend taille et empreinte.
    chemin = poser(exports / "ventes.csv", VENTES)
    lus = enrober_lecture()
    assert p.agir("lier_source", chemin_fichier=str(exports / "absent.csv"))["ok"] is False

    profil = reussite(p.agir("lier_source", chemin_fichier=str(chemin)))
    assert profil["table"] == "ventes" and "compte_rendu" in profil
    reecrire(chemin, VENTES_SUITE)
    lus.clear()

    ouvert = reussite(p.agir("ouvrir"))
    assert ouvert["liens"] == {"ventes": {"chemin_fichier": str(chemin)}}
    assert lus == []

    (resultat,) = reussite(p.agir("actualiser_sources"))
    assert (resultat["table"], resultat["etat"]) == ("ventes", "actualisee")
    assert resultat["source"]["lignes"] == 3

    reussite(p.agir("delier_source", table="ventes"))
    assert reussite(p.agir("ouvrir"))["liens"] == {}


def test_une_source_liee_puis_actualisee_est_polarisee_comme_un_depot(
    racine, exports, faux_classifieur, monkeypatch
):
    # Bug attrapé : la polarité n'est demandée que par l'action `ajouter_source` : les colonnes
    # d'une source liée, ou apparues à l'actualisation, restent sans polarité.
    monkeypatch.setattr(config, "SEUIL_CONFIANCE_POLARITE", 0.6, raising=False)
    monkeypatch.setattr(config, "DECISIONS_ACTIVES", True, raising=False)
    polarites = {"ca": "HIGHER_IS_BETTER", "retours": "LOWER_IS_BETTER"}
    p = Projet(racine, classifieur=faux_classifieur(polarites=polarites))
    chemin = poser(exports / "ventes.csv", VENTES)

    lie = reussite(p.agir("lier_source", chemin_fichier=str(chemin)))
    assert colonne(lie, "ca")["polarite"] == "HIGHER_IS_BETTER"

    reecrire(chemin, b"ville,ca,retours\nParis,150,4\nLyon,100,7\n")
    (resultat,) = reussite(p.agir("actualiser_sources"))
    assert colonne(resultat["source"], "retours")["polarite"] == "LOWER_IS_BETTER"


# --- Le chemin ne sort pas ----------------------------------------------------------------------


def test_le_chemin_est_absent_de_la_tete_du_profil_et_de_l_export(p, ventes):
    # Bug attrapé : le chemin est rangé dans le profil ou le contrat, que le modèle voit et que
    # l'export recopie, ou `liens.json` part dans l'archive.
    assert MARQUEUR in p.liens()["ventes"]["chemin_fichier"]

    tete = middleware.tete_projet(p.racine, p.id)
    assert "ventes" in tete and MARQUEUR not in tete
    for fichier in (p.dossier / "sources").iterdir():
        assert MARQUEUR.encode() not in fichier.read_bytes(), fichier.name
    export = reussite(p.agir("exporter_projet"))
    with zipfile.ZipFile(io.BytesIO(base64.b64decode(export["contenu_b64"]))) as archive:
        fiches = {nom: archive.read(nom) for nom in archive.namelist()}
    assert "sources/ventes.md" in fiches
    for nom, contenu in fiches.items():
        assert "liens" not in nom and MARQUEUR.encode() not in contenu, nom


def test_le_chemin_est_masque_dans_les_traces_a_toute_profondeur(p, ventes):
    # Bug attrapé : seule l'entrée de `lier_source` est masquée, et le chemin (donc le nom du
    # compte) part par le `liens` d'`ouvrir`, par un refus ou par un message d'actualisation.
    chemin = str(ventes)
    masque = f"[masqué : {len(chemin)} caractères]"
    assert masquer({"inputs": [{"action": "lier_source", "chemin_fichier": chemin}]}) == {
        "inputs": [{"action": "lier_source", "chemin_fichier": masque}]
    }

    ouvert = p.agir("ouvrir")
    assert MARQUEUR in json.dumps(ouvert)
    assert masquer(ouvert)["resultat"]["liens"] == {"ventes": {"chemin_fichier": masque}}
    ventes.unlink()
    for sortie in (
        ouvert,
        p.agir("lier_source", chemin_fichier=chemin),
        p.agir("actualiser_sources"),
    ):
        assert MARQUEUR not in json.dumps(masquer(sortie), ensure_ascii=False)
