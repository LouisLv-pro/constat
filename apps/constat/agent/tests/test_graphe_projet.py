"""Graphe `projet` (spec 01, décision 0002) : une façade sans modèle qui aiguille chaque action
vers sa fonction et ne lève jamais (une erreur prévue donne `ok: false`).

Chaque test passe par `build_graphe_projet` (ou `make_graphe_projet`) et vérifie que l'action est
branchée, que ses arguments arrivent à la fonction et que son refus revient en `ok: false`. Les
règles métier elles-mêmes sont testées dans le fichier de leur module.
"""

import base64
import json
import socket
from pathlib import Path
from typing import Any

import pytest

from constat import config, contrats, metriques, projets, requetes
from constat.graphe_projet import build_graphe_projet, make_graphe_projet
from constat.projets import ErreurProjet
from constat.suggestions import suggerer

VENTES_CSV = (
    "ville_id,mois,statut,montant_ht,marge\n"
    "1,2026-01,livree,100,20\n1,2026-02,livree,110,25\n2,2026-01,livree,80,10\n"
    "2,2026-02,annulee,90,12\n3,2026-01,livree,50,5\n"
)
VILLES_CSV = "id,nom_ville\n1,Paris\n2,Lyon\n3,Lille\n"
CA_PAR_VILLE = "SELECT ville_id, sum(montant_ht) AS ca FROM ventes GROUP BY ville_id ORDER BY 1"
QUESTION = "quel est le CA net par ville"


def b64(texte: str | bytes) -> str:
    return base64.b64encode(texte.encode() if isinstance(texte, str) else texte).decode("ascii")


def reussite(sortie: dict) -> Any:
    assert sortie["ok"] is True, sortie
    assert sortie["erreur"] is None
    return sortie["resultat"]


def echec(sortie: dict) -> str:
    assert sortie["ok"] is False, sortie
    assert sortie["resultat"] is None
    assert isinstance(sortie["erreur"], str) and sortie["erreur"].strip()
    return sortie["erreur"]


def instantane(chemin: Path) -> dict[str, bytes]:
    return {
        str(p.relative_to(chemin)): p.read_bytes() for p in sorted(chemin.rglob("*")) if p.is_file()
    }


def col(contrat: dict, nom: str) -> dict:
    return next(c for c in contrat["colonnes"] if c["nom"] == nom)


@pytest.fixture
def racine(tmp_path: Path) -> Path:
    return tmp_path / "donnees"


class Ventes:
    """Le projet `ventes` (sources `ventes` et `villes`) et son graphe, sans classifieur."""

    def __init__(self, racine: Path) -> None:
        self.racine = racine
        self.id = "ventes"
        self.dossier = racine / "projets" / "ventes"
        self.graphe = build_graphe_projet(racine)
        assert reussite(self.graphe.invoke({"action": "creer", "nom": "Ventes"}))["id"] == self.id
        for nom, contenu in (("ventes.csv", VENTES_CSV), ("villes.csv", VILLES_CSV)):
            reussite(self.agir(action="ajouter_source", nom_fichier=nom, contenu_b64=b64(contenu)))

    def agir(self, **entree: Any) -> dict[str, Any]:
        return self.graphe.invoke({"projet": self.id, **entree})


@pytest.fixture
def ventes(racine: Path) -> Ventes:
    return Ventes(racine)


# --- Socle et refus communs ----------------------------------------------------------------------


def test_les_actions_du_socle_creent_listent_ouvrent_deposent_et_retirent(racine):
    # Bug attrapé : une action du socle absente, le base64 non décodé, `contenu_b64` renvoyé
    # dans la sortie, ou un retrait et un glossaire qui ne rendent pas `null`.
    graphe = build_graphe_projet(racine)
    assert reussite(graphe.invoke({"action": "lister"})) == []

    fiche = reussite(graphe.invoke({"action": "creer", "nom": "Ventes Région"}))
    assert (fiche["id"], fiche["nom"]) == ("ventes-region", "Ventes Région")
    # Spec 69 : la fiche listée porte aussi `nb_supports` et `derniere_activite`.
    (listee,) = reussite(graphe.invoke({"action": "lister"}))
    assert {cle: listee[cle] for cle in fiche} == fiche
    ouvert = reussite(graphe.invoke({"action": "ouvrir", "projet": fiche["id"]}))
    attendu = {**fiche, "sources": [], "glossaire": "", "supports": []}
    assert {cle: ouvert[cle] for cle in attendu} == attendu

    depot = {
        "projet": fiche["id"],
        "nom_fichier": "Ventes 2026.csv",
        "contenu_b64": b64("v,ca\nL,1\nP,2\n"),
    }
    sortie = graphe.invoke({"action": "ajouter_source", **depot})
    assert "contenu_b64" not in sortie
    profil = reussite(sortie)
    assert (profil["table"], profil["lignes"]) == ("ventes_2026", 2)
    assert (racine / "projets" / fiche["id"] / "sources" / "ventes_2026.csv").is_file()

    retrait = {"action": "supprimer_source", "projet": fiche["id"], "table": "ventes_2026"}
    assert reussite(graphe.invoke(retrait)) is None
    texte = "CA net : hors taxes."
    glossaire = {"action": "definir_glossaire", "projet": fiche["id"], "texte": texte}
    assert reussite(graphe.invoke(glossaire)) is None
    ouvert = reussite(graphe.invoke({"action": "ouvrir", "projet": fiche["id"]}))
    assert (ouvert["sources"], ouvert["glossaire"]) == ([], texte)


def test_une_action_inconnue_ou_un_argument_manquant_rend_un_refus_qui_le_nomme(racine):
    # Bug attrapé : une action inconnue ou absente qui lève, ou un argument absent qui lève une
    # KeyError au lieu d'un refus qui nomme l'action et l'argument, sans rien créer.
    graphe = build_graphe_projet(racine)
    for entree in ({"action": "detruire"}, {"action": ""}, {}):
        echec(graphe.invoke(entree))  # type: ignore[arg-type]

    for action, arguments, manquant in (
        ("creer", {}, "nom"),
        ("ajouter_source", {"projet": "ventes", "nom_fichier": "v.csv"}, "contenu_b64"),
        ("definir_marque", {"projet": "ventes", "nom_fichier": "DESIGN.md"}, "contenu_b64"),
        ("lire_support", {"projet": "ventes", "support": "bilan"}, "version"),
        ("lire_preuves", {"projet": "ventes", "version": 1}, "support"),
        ("lire_analyse", {"projet": "ventes"}, "analyse"),
        ("creer_depuis_fichier", {"contenu_b64": b64("v,ca\nL,1\n")}, "nom_fichier"),
        ("creer_depuis_fichier", {"nom_fichier": "ventes.csv"}, "contenu_b64"),
    ):
        erreur = echec(graphe.invoke({"action": action, **arguments}))  # type: ignore[arg-type]
        assert "Argument manquant" in erreur and action in erreur
        assert manquant in erreur.split(" : ")[-1]
    assert not (racine / "projets").exists()


def test_un_contenu_qui_n_est_pas_du_base64_est_refuse_sans_rien_ecrire(ventes):
    # Bug attrapé : un base64 invalide décodé de travers (source ou marque écrite quand même), ou
    # une exception qui remonte du graphe.
    for contenu in ("!!" + b64(VENTES_CSV), "pas du base64 du tout"):
        sortie = ventes.agir(action="ajouter_source", nom_fichier="autre.csv", contenu_b64=contenu)
        assert "base64" in echec(sortie)
        marque = ventes.agir(action="definir_marque", nom_fichier="DESIGN.md", contenu_b64=contenu)
        assert "base64" in echec(marque)
    assert not (ventes.dossier / "sources" / "autre.csv").exists()
    assert not (ventes.dossier / "marque").exists()


# --- Projets : ranger, sans projet ---------------------------------------------------------------


def test_les_actions_de_rangement_renomment_archivent_et_suppriment_un_projet(racine):
    # Bug attrapé : action absente, argument facultatif (`epingle`, `archive`, `inclure_archives`)
    # non transmis, nom invalide ou confirmation fausse acceptés, ou dossier supprimé au lieu
    # d'être déplacé dans la corbeille.
    graphe = build_graphe_projet(racine)
    fiche = reussite(graphe.invoke({"action": "creer", "nom": "Ventes"}))
    renomme = reussite(
        graphe.invoke({"action": "renommer_projet", "projet": fiche["id"], "nom": "Ventes T3"})
    )
    assert (renomme["id"], renomme["nom"]) == (fiche["id"], "Ventes T3")
    echec(graphe.invoke({"action": "renommer_projet", "projet": fiche["id"], "nom": ""}))
    echec(graphe.invoke({"action": "renommer_projet", "projet": fiche["id"]}))

    etat = {"action": "definir_etat_projet", "projet": fiche["id"]}
    assert reussite(graphe.invoke({**etat, "epingle": True})).get("epingle") is True
    reussite(graphe.invoke({**etat, "archive": True}))
    assert reussite(graphe.invoke({"action": "lister"})) == []
    archives = reussite(graphe.invoke({"action": "lister", "inclure_archives": True}))
    assert [f["id"] for f in archives] == [fiche["id"]]
    echec(graphe.invoke({**etat, "projet": "inconnu", "archive": True}))

    suppression = {"action": "supprimer_projet", "projet": fiche["id"]}
    echec(graphe.invoke({**suppression, "confirmation": "Mauvais"}))
    echec(graphe.invoke(suppression))
    assert (racine / "projets" / fiche["id"]).is_dir()
    reussite(graphe.invoke({**suppression, "confirmation": "Ventes T3"}))
    assert not (racine / "projets" / fiche["id"]).exists()
    assert len(list((racine / "corbeille").iterdir())) == 1


def test_creer_refuse_un_nom_de_plus_de_80_caracteres_comme_le_renommage(racine):
    # Bug réel : un nom de 159 caractères passait à la création, puis bloquait le renommage.
    graphe = build_graphe_projet(racine)

    assert "80 caractères" in echec(graphe.invoke({"action": "creer", "nom": "a" * 81}))
    assert not (racine / "projets").exists()
    # Les espaces de bord ne comptent pas.
    fiche = reussite(graphe.invoke({"action": "creer", "nom": f"  {'a' * 80} "}))
    assert fiche["nom"] == "a" * 80


def test_suggerer_refuse_un_projet_inconnu_ou_invalide(racine):
    # Bug attrapé : projet inconnu traité comme « sans source », ou chemin traversé hors racine.
    graphe = build_graphe_projet(racine)
    for id_invalide in ("inconnu", "../secret"):
        with pytest.raises(ErreurProjet):
            suggerer(racine, id_invalide)
        echec(graphe.invoke({"action": "suggerer", "projet": id_invalide}))


def test_les_actions_sans_projet_n_appellent_aucun_modele(tmp_path, monkeypatch):
    # Bug attrapé : `modeles_permis`, `diagnostiquer` ou `creer_depuis_fichier` non branchées,
    # qui exigent `projet`, ou qui créent un modèle ou appellent un service.
    def interdit(*args: object, **kwargs: object) -> None:
        raise AssertionError("le graphe `projet` n'appelle aucun modèle ni service")

    monkeypatch.setattr("langchain.chat_models.init_chat_model", interdit)
    for nom in ("connect", "create_connection", "getaddrinfo"):
        cible = socket.socket if nom == "connect" else socket
        monkeypatch.setattr(cible, nom, interdit)
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    modeles = ["openrouter:essai/modele-a", "deepseek:essai-modele-b"]
    monkeypatch.setattr(config, "MODELES_PERMIS", modeles, raising=False)
    # Spec 72 : seuls les modèles d'un fournisseur connecté sont permis.
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-essai-qzx")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-ds-essai-qzx")
    graphe = build_graphe_projet(tmp_path)

    assert reussite(graphe.invoke({"action": "modeles_permis"})) == modeles
    controles = reussite(graphe.invoke({"action": "diagnostiquer"}))
    assert [c["id"] for c in controles] == ["donnees", "cle_modele", "jev", "traces", "duckdb"]
    depot = {"nom_fichier": "ventes.csv", "contenu_b64": b64(VENTES_CSV)}
    cree = reussite(graphe.invoke({"action": "creer_depuis_fichier", **depot}))
    assert (cree["projet"]["id"], cree["source"]["table"]) == ("ventes", "ventes")


def test_marquer_un_projet_sensible_est_possible_meme_tracage_actif(projet, monkeypatch):
    # Bug attrapé : impossible de basculer un projet en sensible tant que LangSmith tourne (la spec
    # dit explicitement : « Marquer un projet sensible est possible traçage actif ; c'est l'usage
    # qui est refusé »).
    graphe = build_graphe_projet(projet.racine)
    monkeypatch.setenv("LANGSMITH_TRACING", "true")

    reussite(
        graphe.invoke({"action": "definir_sensibilite", "projet": projet.id, "sensible": True})
    )

    assert (
        json.loads((projet.dossier / "projet.json").read_text(encoding="utf-8"))["sensible"] is True
    )
    refus = "Projet sensible : coupe les traces LangSmith avant de continuer."
    assert echec(graphe.invoke({"action": "ouvrir", "projet": projet.id})) == refus


# --- Dépôt : polarité et inférence ---------------------------------------------------------------


@pytest.fixture
def seuils(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(config, "SEUIL_CONFIANCE_POLARITE", 0.6, raising=False)
    monkeypatch.setattr(config, "DECISIONS_ACTIVES", True, raising=False)


def colonne(profil: dict, nom: str) -> dict:
    return next(c for c in profil["colonnes"] if c["nom"] == nom)


def deposer(graphe: Any, contenu: str) -> dict:
    reussite(graphe.invoke({"action": "creer", "nom": "Ventes"}))
    depot = {"projet": "ventes", "nom_fichier": "ventes.csv", "contenu_b64": b64(contenu)}
    return reussite(graphe.invoke({"action": "ajouter_source", **depot}))


def test_sans_classifieur_le_depot_rend_une_polarite_null_a_confirmer(racine, seuils, monkeypatch):
    # Bug attrapé : un dépôt qui échoue sans Jev (sans classifieur, ou serveur sans clé
    # `TYPESAFE_API_KEY`), ou une polarité inventée au lieu de `null`.
    profil = deposer(build_graphe_projet(racine), VENTES_CSV)
    assert colonne(profil, "montant_ht")["polarite"] is None
    assert isinstance(colonne(profil, "montant_ht")["polarite_a_confirmer"], bool)

    monkeypatch.delenv("TYPESAFE_API_KEY", raising=False)
    monkeypatch.setattr(config, "DATA_DIR", racine / "serveur")
    profil = deposer(make_graphe_projet(), VENTES_CSV)
    assert [colonne(profil, nom)["polarite"] for nom in ("montant_ht", "marge")] == [None, None]


def test_une_source_sans_colonne_nombre_n_appelle_pas_jev_et_infere_les_types(
    faux_classifieur, racine, seuils
):
    # Bug attrapé : le classifieur appelé sans colonne `nombre` à classer, ou un type sémantique
    # demandé à Jev au lieu d'être inféré par le code.
    classifieur = faux_classifieur()
    graphe = build_graphe_projet(racine, classifieur=classifieur)
    lignes = [f"personne{i % 10}@exemple.fr,https://exemple.fr/page{i % 10}" for i in range(20)]

    profil = deposer(graphe, "valeur_x,site\n" + "\n".join(lignes) + "\n")

    assert profil["table"] == "ventes"
    assert colonne(profil, "valeur_x")["type_semantique"] == "courriel"
    assert colonne(profil, "site")["type_semantique"] == "url"
    assert classifieur.appels == 0


class Espion:
    def __init__(self) -> None:
        self.appels = 0

    def __call__(self) -> None:
        self.appels += 1


def test_r10_make_graphe_projet_branche_le_masquage(tmp_path, monkeypatch):
    espion = Espion()
    for module in ("constat.traces", "constat.graph", "constat.graphe_projet"):
        monkeypatch.setattr(f"{module}.brancher_masquage", espion, raising=False)
    monkeypatch.delenv("TYPESAFE_API_KEY", raising=False)
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)

    make_graphe_projet()

    assert espion.appels >= 1


# --- Contenu du projet : marque, mémoire, contrats, métriques, skills ----------------------------


def test_les_actions_de_la_marque_et_de_la_memoire_ecrivent_ou_refusent(ventes, monkeypatch):
    # Bug attrapé : logo accepté sans marque, marque non supprimée, mémoire non écrite, ou refus
    # d'une mémoire trop longue qui écrit quand même.
    logo = {
        "nom_fichier": "logo.svg",
        "contenu_b64": b64('<svg xmlns="http://www.w3.org/2000/svg"/>'),
    }
    assert "marque" in echec(ventes.agir(action="definir_logo", **logo)).lower()
    (ventes.dossier / "marque").mkdir()
    (ventes.dossier / "marque" / "marque.json").write_text(json.dumps({"name": "Acme"}))
    assert reussite(ventes.agir(action="supprimer_marque")) is None
    assert not (ventes.dossier / "marque").exists()

    assert reussite(ventes.agir(action="definir_memoire", texte="- 2026-11-13 : En k€.")) is None
    assert projets.lire_memoire(ventes.racine, ventes.id) == "- 2026-11-13 : En k€."
    (ventes.dossier / "memoire.md").unlink()
    monkeypatch.setattr(config, "MAX_MEMOIRE_CARACTERES", 10, raising=False)
    assert "tri" in echec(ventes.agir(action="definir_memoire", texte="a" * 11)).lower()
    assert not (ventes.dossier / "memoire.md").exists()


def test_les_actions_des_contrats_termes_et_relations_ecrivent_et_ouvrir_les_rend(ventes):
    # Bug attrapé : action absente, contrat ou complétude absents du projet ouvert (ou recopiés
    # dans les sources), refus du module qui fait planter le graphe, ou `colonnes` obligatoire
    # pour confirmer un contrat.
    ouvert = reussite(ventes.agir(action="ouvrir"))
    assert set(ouvert["contrats"]) == {"ventes", "villes"}
    assert ouvert["contrats"]["ventes"]["contrat"] == contrats.lire_contrat(
        ventes.racine, "ventes", "ventes"
    )
    assert ouvert["contrats"]["ventes"]["completude"] == 0
    assert [s["table"] for s in ouvert["sources"]] == ["ventes", "villes"]
    assert "contrat" not in ouvert["sources"][0]

    contrat = contrats.lire_contrat(ventes.racine, "ventes", "ventes")
    col(contrat, "montant_ht")["libelle"] = "Chiffre d'affaires"
    reussite(ventes.agir(action="definir_contrat", table="ventes", contrat=contrat))
    relu = contrats.lire_contrat(ventes.racine, "ventes", "ventes")
    assert col(relu, "montant_ht")["libelle"] == "Chiffre d'affaires"
    col(contrat, "montant_ht")["role"] = "metrique"
    assert "Action inconnue" not in echec(
        ventes.agir(action="definir_contrat", table="ventes", contrat=contrat)
    )

    terme = {
        "terme": "Panier moyen",
        "definition": "CA par commande",
        "synonymes": [],
        "formule": "",
        "colonnes": [],
    }
    reussite(ventes.agir(action="definir_termes", termes=[terme]))
    relation = {
        "de": "ventes.ville_id",
        "vers": "villes.id",
        "cardinalite": "n-1",
        "statut": "confirmee",
    }
    reussite(ventes.agir(action="definir_relations", relations=[relation]))
    ouvert = reussite(ventes.agir(action="ouvrir"))
    assert ouvert["termes"] == [terme]
    assert [r for r in ouvert["relations"] if r["de"] == "ventes.ville_id"] == [relation]
    inconnue = {**relation, "de": "ventes.inconnue"}
    assert "Action inconnue" not in echec(
        ventes.agir(action="definir_relations", relations=[inconnue])
    )

    reussite(ventes.agir(action="confirmer_contrat", table="ventes"))
    confirme = contrats.lire_contrat(ventes.racine, "ventes", "ventes")
    assert confirme["origine_cle"] == "utilisateur"
    for c in confirme["colonnes"]:
        suivis = ("role", "agregation", "sensible") + (
            ("additivite",) if c["role"] == "mesure" else ()
        )
        assert {c["origines"][k] for k in suivis} == {"utilisateur"}, c


def test_action_definir_contrat_transmet_origine_import_et_refuse_une_origine_invalide(ventes):
    # Bug attrapé : le graphe `projet` oublie l'argument facultatif `origine` sur `definir_contrat`,
    # ou accepte une origine interdite (`regle`, `inconnu`) envoyée par le client.
    contrat = contrats.lire_contrat(ventes.racine, ventes.id, "ventes")
    col(contrat, "statut")["sensible"] = True

    sortie = reussite(
        ventes.agir(action="definir_contrat", table="ventes", contrat=contrat, origine="import")
    )

    assert col(sortie["contrat"], "statut")["origines"]["sensible"] == "import"

    # Origine non permise refusée sans écriture.
    avant = contrats.lire_contrat(ventes.racine, ventes.id, "ventes")
    col(contrat, "montant_ht")["sensible"] = True
    echec(ventes.agir(action="definir_contrat", table="ventes", contrat=contrat, origine="regle"))
    assert contrats.lire_contrat(ventes.racine, ventes.id, "ventes") == avant


def metrique(id_: str, expression: str, filtre: str = "") -> dict[str, Any]:
    return {
        "id": id_,
        "libelle": id_,
        "description": "Métrique de test.",
        "table": "ventes",
        "expression": expression,
        "filtre": filtre,
        "unite": "k€",
        "polarite": "HIGHER_IS_BETTER",
        "synonymes": [],
    }


def test_les_actions_des_metriques_des_analyses_et_des_certifications(ventes):
    # Bug attrapé : action absente, argument (`analyse`, `question`) perdu par le schéma
    # d'entrée, `ouvrir` sans les métriques, refus de certification qui écrit quand même, ou
    # retrait qui supprime l'analyse avec la certification.
    liste = [
        metrique("ca_net", "sum(montant_ht)", "statut = 'livree'"),
        metrique("taux_marge", "sum(marge) / sum(montant_ht)"),
    ]
    definies = reussite(ventes.agir(action="definir_metriques", metriques=liste))
    assert [m["id"] for m in definies] == ["ca_net", "taux_marge"]
    ouvert = reussite(ventes.agir(action="ouvrir"))
    assert ouvert["metriques"] == metriques.lire(ventes.racine, ventes.id)
    assert {m["etat"] for m in ouvert["metriques"]} == {"valide"}

    assert requetes.interroger(ventes.racine, ventes.id, CA_PAR_VILLE, "ca-par-ville", "CA").ok
    lue = reussite(ventes.agir(action="lire_analyse", analyse="ca-par-ville"))
    assert lue == requetes.lire_analyse(ventes.racine, ventes.id, "ca-par-ville")

    avant = instantane(ventes.dossier)
    refus = ventes.agir(action="certifier_requete", analyse="ca-par-ville", question="")
    assert "Action inconnue" not in echec(refus)
    assert instantane(ventes.dossier) == avant
    certifiee = reussite(
        ventes.agir(action="certifier_requete", analyse="ca-par-ville", question=QUESTION)
    )
    assert (certifiee["id"], certifiee["question"]) == ("ca-par-ville", QUESTION)
    fichier = ventes.dossier / "requetes" / "ca-par-ville.json"
    assert json.loads(fichier.read_text(encoding="utf-8"))["question"] == QUESTION
    reussite(ventes.agir(action="retirer_certification", analyse="ca-par-ville"))
    assert not fichier.exists()
    assert (ventes.dossier / "analyses" / "ca-par-ville.csv").is_file()


def test_les_actions_des_skills_definissent_desactivent_lisent_et_suppriment(ventes):
    # Bug attrapé : action absente ou arguments non transmis à `constat.skills`, aucune action
    # pour relire les consignes, ou un nom invalide ou réservé qui contourne la validation.
    skill = {
        "portee": "projet",
        "nom": "mensuel",
        "description": "Bilan du mois.",
        "consignes": "Plan en trois parties.",
    }
    reussite(ventes.agir(action="definir_skill", **skill))
    reussite(ventes.agir(action="activer_skill", nom="mensuel", actif=False))
    par_nom = {s["nom"]: s for s in reussite(ventes.agir(action="lister_skills"))}
    assert (par_nom["mensuel"]["origine"], par_nom["mensuel"]["actif"]) == ("projet", False)
    lu = reussite(ventes.agir(action="lire_skill", nom="mensuel"))
    assert lu["consignes"].strip() == "Plan en trois parties."
    assert lu["description"] == "Bilan du mois."
    assert reussite(ventes.agir(action="lire_skill", nom="bilan"))["consignes"].strip()
    echec(ventes.agir(action="lire_skill", nom="inexistant"))

    avant = instantane(ventes.racine)
    for nom in ("Mauvais Nom", "nouveau"):
        echec(ventes.agir(action="definir_skill", **{**skill, "nom": nom}))
    assert instantane(ventes.racine) == avant

    reussite(ventes.agir(action="supprimer_skill", portee="projet", nom="mensuel"))
    assert "mensuel" not in {s["nom"] for s in reussite(ventes.agir(action="lister_skills"))}


def test_ouvrir_porte_les_automatisations_et_creer_sans_rejeu_dit_de_recomposer(ventes):
    # Bug attrapé : la clé `automatisations` manque (l'interface plante), ou le refus d'une
    # version sans `rejeu.json` remonte en message générique.
    assert reussite(ventes.agir(action="ouvrir"))["automatisations"] == []
    assert projets.ouvrir_projet(ventes.racine, ventes.id)["automatisations"] == []
    v1 = ventes.dossier / "supports" / "ancien" / "v1"
    v1.mkdir(parents=True)
    fiche = {
        "support": "ancien",
        "version": 1,
        "titre": "Ancien",
        "diapositives": 1,
        "avertissements": [],
    }
    (v1 / "fiche.json").write_text(json.dumps(fiche), encoding="utf-8")

    erreur = echec(
        ventes.agir(action="creer_automatisation", support="ancien", version=1, titre="Ancien")
    )

    assert "recomposer" in erreur.lower()
