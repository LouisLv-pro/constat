"""Specs 69 et 70, décision 0020 : fiche d'un projet dans la liste, état des lignes de la barre.

Tout passe par le graphe `projet` (`build_graphe_projet`), comme les tests voisins : la décision
fixe les actions (`etat_support`, `etat_source`, `definir_etat_projet` avec `ordre`) et le format
de `lignes.json`, pas les noms des fonctions de `projets.py`.

Contrats supposés (non fixés par la spec ni la décision, à confirmer par l'implémentation) :
- `lister` : chaque fiche porte `nb_supports` (entier) et `derniere_activite` (ISO 8601).
  Le nombre de conversations n'est pas testable ici : les conversations sont des fils LangGraph
  du serveur (métadonnées `projet`), hors de portée du graphe `projet`, sans fil ni checkpointer.
- `etat_support` : `projet`, `support`, et au moins un de `epingle`, `archive`, `titre`, `ordre`.
  `etat_source` : `projet`, `table` (l'identifiant de la source), `epingle`, `archive`, `ordre`.
- `ouvrir` : l'entrée de `lignes.json` est fusionnée dans la fiche de chaque support (`titre`
  remplacé, `epingle`, `archive`, `ordre`) et dans le profil de chaque source (`table`). Un
  support archivé reste dans `supports`.
- Refus (`ErreurProjet`) : support ou source inconnus, titre vide, booléen non strict.
- `supprimer_support` : `projet`, `support` ; déplace `supports/<id>/` dans `corbeille/`.
"""

import base64
import json
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

from constat.graphe_projet import ERREUR_GENERIQUE, build_graphe_projet

CSV_VENTES = "ville,ca\nParis,420\nLyon,310\n"
CSV_STOCKS = "article,quantite\nA,3\nB,5\n"
ORDRES_INVALIDES: list[Any] = ["", "a" * 65, "a-b", "é", "a b", "a/b", 12, True, ["a"]]
ORDRES_VALIDES = ["0", "z", "Zz9", "a" * 64]


def b64(texte: str) -> str:
    return base64.b64encode(texte.encode()).decode("ascii")


def reussite(sortie: dict) -> Any:
    assert sortie["ok"] is True, sortie
    assert sortie["erreur"] is None
    return sortie["resultat"]


def refus_metier(sortie: dict) -> str:
    """Refus par `ErreurProjet` : ni action inconnue, ni erreur générique de disque."""
    assert sortie["ok"] is False, sortie
    assert sortie["resultat"] is None
    erreur = sortie["erreur"]
    assert isinstance(erreur, str) and erreur.strip()
    assert "Action inconnue" not in erreur, erreur
    assert erreur != ERREUR_GENERIQUE, erreur
    return erreur


def instantane(chemin: Path) -> dict[str, bytes]:
    return {
        str(p.relative_to(chemin)): p.read_bytes() for p in sorted(chemin.rglob("*")) if p.is_file()
    }


def publier(dossier_projet: Path, support: str, version: int, titre: str, publie_le: str) -> None:
    """Une version de support sur disque, comme la publication de la spec 13 la laisse."""
    dossier = dossier_projet / "supports" / support / f"v{version}"
    dossier.mkdir(parents=True)
    fiche = {
        "support": support,
        "version": version,
        "titre": titre,
        "diapositives": 1,
        "avertissements": [],
        "publie_le": publie_le,
    }
    (dossier / "fiche.json").write_text(json.dumps(fiche), encoding="utf-8")
    (dossier / "index.html").write_text(f"<html><body>{titre} v{version}</body></html>", "utf-8")


class Ventes:
    """Projet `ventes` : sources `ventes` et `stocks`, supports `bilan` (2 versions) et `revue`."""

    def __init__(self, racine: Path) -> None:
        self.racine = racine
        self.graphe = build_graphe_projet(racine)
        self.fiche = reussite(self.graphe.invoke({"action": "creer", "nom": "Ventes"}))
        self.id = self.fiche["id"]
        self.dossier = racine / "projets" / self.id
        for nom, contenu in (("ventes.csv", CSV_VENTES), ("stocks.csv", CSV_STOCKS)):
            reussite(self.agir(action="ajouter_source", nom_fichier=nom, contenu_b64=b64(contenu)))
        publier(self.dossier, "bilan", 1, "Bilan T3", "2026-12-01T09:00:00+00:00")
        publier(self.dossier, "bilan", 2, "Bilan T3", "2026-12-02T09:00:00+00:00")
        publier(self.dossier, "revue", 1, "Revue mensuelle", "2026-12-03T09:00:00+00:00")

    @property
    def lignes(self) -> Path:
        return self.dossier / "lignes.json"

    def lire_lignes(self) -> dict[str, Any]:
        return json.loads(self.lignes.read_text(encoding="utf-8"))

    def agir(self, **entree: Any) -> dict[str, Any]:
        return self.graphe.invoke({"projet": self.id, **entree})


@pytest.fixture
def racine(tmp_path: Path) -> Path:
    return tmp_path / "donnees"


@pytest.fixture
def ventes(racine: Path) -> Ventes:
    return Ventes(racine)


# --- Spec 69 : la fiche d'un projet dans la liste ------------------------------------------------


def test_la_fiche_listee_compte_les_supports_et_porte_la_derniere_activite(ventes):
    # Bug attrapé : `lister` rend la fiche de `projet.json` sans compteur ni activité, compte les
    # versions au lieu des supports (3 au lieu de 2), ou date l'activité de la création du projet.
    vide = reussite(ventes.graphe.invoke({"action": "creer", "nom": "Stocks"}))

    par_id = {f["id"]: f for f in reussite(ventes.graphe.invoke({"action": "lister"}))}

    assert par_id[ventes.id]["nb_supports"] == 2
    assert par_id[vide["id"]]["nb_supports"] == 0
    activite = datetime.fromisoformat(par_id[ventes.id]["derniere_activite"])
    assert activite >= datetime.fromisoformat("2026-12-03T09:00:00+00:00")
    assert activite >= datetime.fromisoformat(ventes.fiche["cree_le"])
    datetime.fromisoformat(par_id[vide["id"]]["derniere_activite"])  # lève si absent ou non ISO


def test_la_derniere_activite_d_un_projet_ancien_avance_quand_un_support_est_publie(projet):
    # Bug attrapé : l'activité reste `cree_le` (projet créé avant la spec, sans champ d'activité)
    # au lieu de suivre la publication la plus récente.
    chemin = projet.dossier / "projet.json"
    fiche = json.loads(chemin.read_text(encoding="utf-8"))
    chemin.write_text(json.dumps({**fiche, "cree_le": "2026-01-01T09:00:00+00:00"}), "utf-8")
    graphe = build_graphe_projet(projet.racine)
    (avant,) = reussite(graphe.invoke({"action": "lister"}))

    publier(projet.dossier, "bilan", 1, "Bilan", "2026-12-10T09:00:00+00:00")
    (apres,) = reussite(graphe.invoke({"action": "lister"}))

    assert avant["nb_supports"] == 0
    assert apres["nb_supports"] == 1
    assert datetime.fromisoformat(apres["derniere_activite"]) >= datetime.fromisoformat(
        "2026-12-10T09:00:00+00:00"
    )
    assert datetime.fromisoformat(apres["derniere_activite"]) > datetime.fromisoformat(
        "2026-01-01T09:00:00+00:00"
    )


def test_une_fiche_de_support_illisible_ne_fait_tomber_ni_la_liste_ni_le_compte(ventes):
    # Bug attrapé (relecture) : une `fiche.json` qui vaut `[]` lève `TypeError` et retire tous
    # les projets de la liste ; un JSON invalide remet le compte à 0 au lieu de compter les
    # supports lisibles.
    vide = reussite(ventes.graphe.invoke({"action": "creer", "nom": "Stocks"}))
    publier(ventes.dossier, "liste", 1, "Liste", "2026-12-04T09:00:00+00:00")
    publier(ventes.dossier, "casse", 1, "Casse", "2026-12-05T09:00:00+00:00")
    (ventes.dossier / "supports" / "liste" / "v1" / "fiche.json").write_text("[]", "utf-8")
    (ventes.dossier / "supports" / "casse" / "v1" / "fiche.json").write_text("{", "utf-8")

    par_id = {f["id"]: f for f in reussite(ventes.graphe.invoke({"action": "lister"}))}

    assert set(par_id) == {ventes.id, vide["id"]}
    assert par_id[ventes.id]["nb_supports"] == 2


def test_la_derniere_activite_suit_les_depots_derriere_un_lien_symbolique(tmp_path):
    # Bug attrapé (relecture) : dossier des données atteint par un lien symbolique, le dossier
    # non résolu fait refuser la lecture des sources par `sous`, et le dépôt est oublié.
    reel = tmp_path / "reel"
    ventes = Ventes(reel)
    profil = ventes.dossier / "sources" / "ventes.profil.json"
    donnees = json.loads(profil.read_text(encoding="utf-8"))
    profil.write_text(json.dumps({**donnees, "depose_le": "2099-01-01T00:00:00+00:00"}), "utf-8")
    lien = tmp_path / "lien"
    lien.symlink_to(reel, target_is_directory=True)

    (fiche,) = reussite(build_graphe_projet(lien).invoke({"action": "lister"}))

    assert datetime.fromisoformat(fiche["derniere_activite"]) == datetime.fromisoformat(
        "2099-01-01T00:00:00+00:00"
    )


# --- Spec 70, décision 0020 : `lignes.json` -------------------------------------------------------


def test_etat_support_ecrit_epingle_archive_titre_et_ordre_dans_lignes_json(ventes):
    # Bug attrapé : action absente, argument non transmis, fichier ailleurs qu'à la racine du
    # projet, ou format différent de `{"supports": {id: {...}}, "sources": {...}}`.
    assert not ventes.lignes.exists()

    reussite(ventes.agir(action="etat_support", support="bilan", epingle=True))
    reussite(ventes.agir(action="etat_support", support="bilan", ordre="V"))
    reussite(ventes.agir(action="etat_support", support="revue", archive=True))
    reussite(ventes.agir(action="etat_support", support="revue", titre="Revue de décembre"))

    lignes = ventes.lire_lignes()
    assert lignes["supports"] == {
        "bilan": {"epingle": True, "ordre": "V"},
        "revue": {"archive": True, "titre": "Revue de décembre"},
    }
    assert lignes.get("sources", {}) == {}


def test_etat_source_ecrit_epingle_archive_et_ordre_sans_toucher_aux_supports(ventes):
    # Bug attrapé : l'écriture d'une source écrase la section `supports` (fichier réécrit au lieu
    # d'être fusionné), ou range la source sous `supports`.
    reussite(ventes.agir(action="etat_support", support="bilan", epingle=True, ordre="V"))

    reussite(ventes.agir(action="etat_source", table="ventes", epingle=True, ordre="a"))
    reussite(ventes.agir(action="etat_source", table="stocks", archive=True))

    lignes = ventes.lire_lignes()
    assert lignes["sources"] == {
        "ventes": {"epingle": True, "ordre": "a"},
        "stocks": {"archive": True},
    }
    assert lignes["supports"] == {"bilan": {"epingle": True, "ordre": "V"}}


def test_une_ecriture_fusionne_sans_perdre_les_autres_cles_de_la_ligne(ventes):
    # Bug attrapé : changer l'ordre efface l'épingle (entrée remplacée), ou désépingler supprime
    # le titre ; un seul champ passé ne touche que ce champ.
    reussite(
        ventes.agir(action="etat_support", support="bilan", epingle=True, titre="Bilan annuel")
    )
    reussite(ventes.agir(action="etat_support", support="bilan", ordre="k"))
    assert ventes.lire_lignes()["supports"]["bilan"] == {
        "epingle": True,
        "titre": "Bilan annuel",
        "ordre": "k",
    }

    reussite(ventes.agir(action="etat_support", support="bilan", epingle=False))
    entree = ventes.lire_lignes()["supports"]["bilan"]
    assert not entree.get("epingle")
    assert (entree["titre"], entree["ordre"]) == ("Bilan annuel", "k")


def test_l_etat_ecrit_survit_a_une_reouverture_du_graphe(ventes):
    # Bug attrapé : l'état gardé en mémoire du processus et non relu du disque (spec 70 :
    # « son ordre survit à un rechargement du projet »).
    reussite(ventes.agir(action="etat_support", support="bilan", epingle=True, ordre="V"))

    autre = build_graphe_projet(ventes.racine)
    entree = {"action": "etat_support", "projet": ventes.id, "support": "revue"}
    reussite(autre.invoke({**entree, "epingle": True, "ordre": "W"}))

    assert ventes.lire_lignes()["supports"] == {
        "bilan": {"epingle": True, "ordre": "V"},
        "revue": {"epingle": True, "ordre": "W"},
    }


@pytest.mark.parametrize("ordre", ORDRES_VALIDES)
def test_un_ordre_base_62_de_1_a_64_caracteres_est_accepte(ventes, ordre):
    # Bug attrapé : la validation refuse les majuscules ou les chiffres, ou plafonne sous 64.
    reussite(ventes.agir(action="etat_support", support="bilan", ordre=ordre))
    reussite(ventes.agir(action="etat_source", table="ventes", ordre=ordre))

    lignes = ventes.lire_lignes()
    assert lignes["supports"]["bilan"]["ordre"] == ordre
    assert lignes["sources"]["ventes"]["ordre"] == ordre


@pytest.mark.parametrize("ordre", ORDRES_INVALIDES, ids=repr)
def test_un_ordre_invalide_est_refuse_sans_rien_ecrire(ventes, ordre):
    # Bug attrapé : clé vide, trop longue, hors base 62 ou non textuelle acceptée ; le tri
    # lexicographique du front se casserait, ou le fichier serait modifié avant le refus.
    reussite(ventes.agir(action="etat_support", support="bilan", epingle=True, ordre="V"))
    reussite(ventes.agir(action="etat_source", table="ventes", epingle=True, ordre="V"))
    avant = ventes.lignes.read_bytes()

    refus_metier(ventes.agir(action="etat_support", support="bilan", ordre=ordre))
    refus_metier(ventes.agir(action="etat_source", table="ventes", ordre=ordre))

    assert ventes.lignes.read_bytes() == avant


def test_l_etat_d_un_support_ou_d_une_source_inconnus_ou_invalides_est_refuse(ventes):
    # Bug attrapé : une entrée créée pour un support absent, ou un identifiant qui sort du
    # dossier du projet (`../`), ou un booléen non strict (`"oui"`) accepté.
    reussite(ventes.agir(action="etat_support", support="bilan", epingle=True))
    avant = ventes.lignes.read_bytes()

    refus_metier(ventes.agir(action="etat_support", support="inconnu", epingle=True))
    refus_metier(ventes.agir(action="etat_support", support="../ventes", epingle=True))
    refus_metier(ventes.agir(action="etat_support", support="bilan", epingle="oui"))
    refus_metier(ventes.agir(action="etat_source", table="inconnue", epingle=True))
    refus_metier(ventes.agir(action="etat_source", table="ventes", archive="non"))

    assert ventes.lignes.read_bytes() == avant


# --- Spec 70 : renommer, archiver, supprimer un support -----------------------------------------


def test_renommer_un_support_change_son_titre_pas_son_identifiant_ni_son_dossier(ventes):
    # Bug attrapé : le renommage renomme `supports/bilan/` ou réécrit `fiche.json` des versions
    # (publiées par renommage, spec 13), ou `ouvrir` garde le titre d'origine.
    avant = instantane(ventes.dossier / "supports")

    reussite(ventes.agir(action="etat_support", support="bilan", titre="Bilan annuel"))

    assert instantane(ventes.dossier / "supports") == avant
    assert sorted(p.name for p in (ventes.dossier / "supports").iterdir()) == ["bilan", "revue"]
    supports = {s["support"]: s for s in reussite(ventes.agir(action="ouvrir"))["supports"]}
    assert set(supports) == {"bilan", "revue"}
    assert supports["bilan"]["titre"] == "Bilan annuel"
    assert supports["revue"]["titre"] == "Revue mensuelle"


def test_un_titre_de_support_vide_est_refuse(ventes):
    # Bug attrapé : un titre vide ou fait d'espaces rend la ligne invisible dans la barre.
    for titre in ("", "   "):
        refus_metier(ventes.agir(action="etat_support", support="bilan", titre=titre))
    assert not ventes.lignes.exists() or "titre" not in ventes.lire_lignes()["supports"].get(
        "bilan", {}
    )


def test_un_support_archive_reste_sur_disque_et_dans_le_projet_ouvert(ventes):
    # Bug attrapé : archiver déplace ou retire les versions (les automatisations ne les trouvent
    # plus), ou `ouvrir` filtre le support archivé : l'interface ne pourrait plus le montrer par
    # « 1 archivé ». L'archive ne fait que marquer la ligne.
    avant = instantane(ventes.dossier / "supports")

    reussite(ventes.agir(action="etat_support", support="bilan", archive=True))

    assert instantane(ventes.dossier / "supports") == avant
    supports = {s["support"]: s for s in reussite(ventes.agir(action="ouvrir"))["supports"]}
    assert set(supports) == {"bilan", "revue"}
    assert (supports["bilan"]["archive"], supports["bilan"]["versions"]) == (True, 2)
    assert not supports["revue"].get("archive")


def test_ouvrir_rend_l_etat_des_lignes_relu_du_disque(ventes):
    # Bug attrapé : l'état est écrit dans `lignes.json` mais `ouvrir` ne le relit pas (l'interface
    # perd épingle et ordre au rechargement), ou l'applique à la mauvaise ligne.
    reussite(ventes.agir(action="etat_support", support="bilan", epingle=True, ordre="V"))
    reussite(ventes.agir(action="etat_source", table="ventes", archive=True, ordre="a"))

    ouvert = reussite(
        build_graphe_projet(ventes.racine).invoke({"action": "ouvrir", "projet": ventes.id})
    )

    supports = {s["support"]: s for s in ouvert["supports"]}
    assert (supports["bilan"]["epingle"], supports["bilan"]["ordre"]) == (True, "V")
    assert not supports["revue"].get("epingle") and not supports["revue"].get("ordre")
    sources = {s["table"]: s for s in ouvert["sources"]}
    assert (sources["ventes"]["archive"], sources["ventes"]["ordre"]) == (True, "a")
    assert not sources["stocks"].get("archive") and not sources["stocks"].get("ordre")


def test_supprimer_un_support_le_deplace_avec_toutes_ses_versions_dans_la_corbeille(ventes):
    # Bug attrapé : `shutil.rmtree` au lieu d'un déplacement, seule la dernière version déplacée,
    # ou corbeille ailleurs que dans le dossier des données.
    dossier_support = ventes.dossier / "supports" / "bilan"
    avant = instantane(dossier_support)
    assert {"v1/fiche.json", "v2/fiche.json"} <= set(avant)

    reussite(ventes.agir(action="supprimer_support", support="bilan"))

    assert not dossier_support.exists()
    assert (ventes.dossier / "supports" / "revue" / "v1" / "fiche.json").is_file()
    corbeille = ventes.racine / "corbeille"
    deplaces = [d for d in corbeille.rglob("*") if d.is_dir() and instantane(d) == avant]
    assert deplaces, sorted(str(p.relative_to(corbeille)) for p in corbeille.rglob("*"))
    supports = reussite(ventes.agir(action="ouvrir"))["supports"]
    assert [s["support"] for s in supports] == ["revue"]


def test_supprimer_un_support_inconnu_est_refuse_sans_rien_deplacer(ventes):
    # Bug attrapé : un identifiant absent ou qui remonte (`..`) déplace autre chose en corbeille.
    avant = instantane(ventes.dossier)

    refus_metier(ventes.agir(action="supprimer_support", support="inconnu"))
    refus_metier(ventes.agir(action="supprimer_support", support=".."))

    assert instantane(ventes.dossier) == avant
    corbeille = ventes.racine / "corbeille"
    assert not corbeille.exists() or list(corbeille.iterdir()) == []


# --- Décision 0020 : migration et export ----------------------------------------------------------


def test_un_projet_cree_avant_la_spec_s_ouvre_sans_epingle_ni_archive(projet):
    # Bug attrapé : `ouvrir` lève sur un `lignes.json` absent, ou en crée un à la lecture, ou rend
    # des lignes épinglées ou archivées par défaut. La première écriture crée alors le fichier.
    graphe = build_graphe_projet(projet.racine)
    publier(projet.dossier, "bilan", 1, "Bilan", "2026-12-01T09:00:00+00:00")
    assert not (projet.dossier / "lignes.json").exists()

    ouvert = reussite(graphe.invoke({"action": "ouvrir", "projet": projet.id}))

    assert not (projet.dossier / "lignes.json").exists()
    assert [s["support"] for s in ouvert["supports"]] == ["bilan"]
    assert ouvert["supports"][0]["titre"] == "Bilan"
    for ligne in [*ouvert["supports"], *ouvert["sources"]]:
        assert not ligne.get("epingle") and not ligne.get("archive"), ligne
    assert not ouvert.get("ordre")

    sortie = graphe.invoke(
        {"action": "etat_support", "projet": projet.id, "support": "bilan", "epingle": True}
    )
    reussite(sortie)
    lignes = json.loads((projet.dossier / "lignes.json").read_text(encoding="utf-8"))
    assert lignes["supports"] == {"bilan": {"epingle": True}}


# --- Décision 0020 : `ordre` d'un projet ----------------------------------------------------------


def test_l_ordre_d_un_projet_est_ecrit_dans_projet_json_sans_toucher_a_l_epingle(ventes):
    # Bug attrapé : `definir_etat_projet` ignore `ordre` (non transmis par le graphe), l'écrit
    # ailleurs que dans `projet.json`, ou efface `epingle` en l'écrivant.
    etat = {"action": "definir_etat_projet"}
    reussite(ventes.agir(**etat, epingle=True))

    fiche = reussite(ventes.agir(**etat, ordre="Q"))

    assert (fiche["ordre"], fiche.get("epingle")) == ("Q", True)
    sur_disque = json.loads((ventes.dossier / "projet.json").read_text(encoding="utf-8"))
    assert (sur_disque["ordre"], sur_disque["epingle"]) == ("Q", True)
    (listee,) = reussite(ventes.graphe.invoke({"action": "lister"}))
    assert listee["ordre"] == "Q"


@pytest.mark.parametrize("ordre", ORDRES_INVALIDES, ids=repr)
def test_un_ordre_de_projet_invalide_est_refuse_sans_rien_ecrire(ventes, ordre):
    # Bug attrapé : la validation base 62 existe pour `lignes.json` mais pas pour `projet.json`.
    reussite(ventes.agir(action="definir_etat_projet", epingle=True, ordre="Q"))
    chemin = ventes.dossier / "projet.json"
    avant = chemin.read_bytes()

    refus_metier(ventes.agir(action="definir_etat_projet", ordre=ordre))

    assert chemin.read_bytes() == avant
