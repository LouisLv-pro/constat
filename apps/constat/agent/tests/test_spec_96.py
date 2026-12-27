"""Spec 96, décision 0030 : `POST /constat/projet/lecture` rend hors de la file des runs ce que le
graphe `projet` rend, n'accepte que des lectures et n'écrit jamais."""

import asyncio
import copy
import hashlib
import json
import re
from pathlib import Path
from typing import Any

import keyring
import pytest
from starlette.testclient import TestClient

from constat import (
    catalogue,
    cles,
    config,
    connexions,
    graphe_projet,
    projets,
    requetes,
    routes,
    supports,
)

ORIGINE = {"Origin": "http://localhost:1420"}
NOTE = b"# Regles\n\nLe panier moyen exclut les retours.\n"


@pytest.fixture
def racine(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    dossier = tmp_path / "donnees"
    monkeypatch.setattr(config, "DATA_DIR", dossier)
    return dossier


@pytest.fixture
def client() -> TestClient:
    return TestClient(routes.app, base_url="http://localhost:2024")


@pytest.fixture
def exemple(racine: Path) -> str:
    return projets.creer_exemple(racine)["id"]


def par_le_graphe(racine: Path, demande: dict[str, Any]) -> Any:
    sortie = asyncio.run(graphe_projet.build_graphe_projet(racine).ainvoke(demande))  # type: ignore[arg-type]
    return json.loads(json.dumps(sortie))


def photo(racine: Path) -> dict[str, str]:
    return {
        str(f.relative_to(racine)): hashlib.sha256(f.read_bytes()).hexdigest()
        for f in racine.rglob("*")
        if f.is_file()
    }


def publier_deux_versions(racine: Path, projet: str) -> str:
    sql = "SELECT ville, sum(ca) AS ca FROM ventes GROUP BY ville ORDER BY 2 DESC"
    assert requetes.interroger(racine, projet, sql, "ca-par-ville", "CA par ville").ok
    diapositive = {
        "analyse": "ca-par-ville",
        "titre": "Le CA par ville",
        "sous_titre": "CA en EUR",
        "polarite": "HIGHER_IS_BETTER",
        "commentaire": "Les deux villes sont suivies.",
    }
    demande = {
        "titre": "Bilan",
        "sections": [{"titre": "Ventes", "diapositives": [diapositive]}],
        "conclusion": ["Suivre les ventes"],
    }
    for _ in range(2):
        resultat = supports.composer(racine, projet, copy.deepcopy(demande))
        assert resultat.ok, resultat.texte
    return projets.ouvrir_projet(racine, projet)["supports"][0]["support"]


def demandes(racine: Path, projet: str) -> dict[str, dict[str, Any]]:
    """Une demande valable par lecture : une action ajoutée à `LECTURES` doit être ajoutée ici."""
    from constat import affichages, connaissances, tableaux_de_bord

    table = projets.ouvrir_projet(racine, projet)["sources"][0]["table"]
    document = connaissances.ajouter_document(racine, projet, "regles.md", NOTE)["id"]
    support = publier_deux_versions(racine, projet)
    version = {"projet": projet, "support": support, "version": 1}
    _, affichage = affichages.creer(
        racine, projet, "ca-par-ville", analyses_du_fil=["ca-par-ville"]
    )
    assert affichage is not None
    vignettes = [{"analyse": "ca-par-ville", "titre": "CA par ville"}]
    _, tableau = tableaux_de_bord.composer(
        racine,
        projet,
        {"titre": "Ventes", "onglets": [{"titre": "Vue d'ensemble", "vignettes": vignettes}]},
        analyses_du_fil=["ca-par-ville"],
    )
    assert tableau is not None
    return {
        "lister": {"inclure_archives": True},
        "ouvrir": {"projet": projet},
        "reglages": {},
        "lister_modeles": {},
        "lister_fournisseurs": {},
        "lister_connexions": {},
        "catalogue_fournisseur": {"fournisseur": "openrouter", "actualiser": False},
        "lister_skills": {"projet": projet},
        "lire_skill": {"projet": projet, "nom": "bilan"},
        "lister_agents": {"projet": projet},
        "lire_usage": {"depuis": "2026-12-01", "jusqu_a": "2026-12-23"},
        "lire_journal": {"projet": projet},
        "lire_contexte": {"projet": projet},
        "lire_decisions_jev": {"projet": projet},
        "lire_document": {"projet": projet, "id": document},
        "apercu_source": {"projet": projet, "table": table},
        "lire_depots": {"projet": projet, "table": table},
        "proposer_tests": {"projet": projet, "table": table},
        "diagnostiquer": {},
        # Spec 98.
        "suggerer": {"projet": projet},
        "lire_support": version,
        "lire_textes": version,
        "lire_preuves": version,
        "comparer_versions": {
            "projet": projet,
            "support": support,
            "version_a": 1,
            "version_b": 2,
        },
        "exporter_methode": version,
        # Spec 104.
        "prevoir_depot": {"projet": projet, "nom_fichier": "ventes.csv"},
        "texte_diagnostic": {},
        # Spec 109.
        "lire_affichage": {"projet": projet, "affichage": affichage["affichage"]},
        # Spec 112.
        "lire_trames": {"projet": projet},
        "lire_tableau_de_bord": {"projet": projet, "tableau": tableau["tableau"]},
        "versions_tableau_de_bord": {"projet": projet, "tableau": tableau["tableau"]},
    }


def test_chaque_lecture_rend_ce_que_rend_le_graphe_sans_rien_ecrire(racine, client, exemple):
    # Bug attrapé : une lecture perd un contrôle ou un champ par la route, ou écrit hors de la file.
    toutes = demandes(racine, exemple)
    assert set(toutes) == set(graphe_projet.LECTURES)
    avant = photo(racine)
    for action, arguments in toutes.items():
        demande = {"action": action, **arguments}
        reponse = client.post("/constat/projet/lecture", json=demande, headers=ORIGINE)
        assert reponse.status_code == 200, action
        assert reponse.json()["ok"] is True, action
        assert photo(racine) == avant, action
        assert reponse.json() == par_le_graphe(racine, demande), action


def test_l_interface_et_l_agent_ont_la_meme_liste_de_lectures():
    # Bug attrapé : une lecture ajoutée d'un seul côté reste lente sans que rien ne le dise.
    web = Path(__file__).parents[2] / "web" / "src" / "lib" / "lecture.ts"
    liste = web.read_text(encoding="utf-8").split("new Set([")[1].split("])")[0]
    assert set(re.findall(r'"([a-z_]+)"', liste)) == set(graphe_projet.LECTURES)


@pytest.mark.parametrize(
    "demande",
    [
        {"action": "creer", "nom": "Ventes"},
        {"action": "inconnue"},
        # Spec 98 : l'agent réécrit une analyse en deux fichiers, dont celui du masquage.
        {"action": "lire_analyse", "projet": "ventes", "analyse": "ca-par-ville"},
        {
            "action": "apercu_edition",
            "projet": "ventes",
            "support": "s",
            "version": 1,
            "changements": [],
        },
        {"nom": "Ventes"},
        ["lister"],
    ],
)
def test_la_route_refuse_ce_qui_n_est_pas_une_lecture(racine, client, demande):
    # Bug attrapé : une écriture court hors de la file, en même temps qu'une autre.
    reponse = client.post("/constat/projet/lecture", json=demande, headers=ORIGINE)
    assert reponse.status_code == 422
    assert not racine.exists()


def test_actualiser_un_catalogue_reste_dans_la_file(racine, client, monkeypatch):
    # Bug attrapé : la route appelle le réseau et réécrit `catalogue.json`.
    async def interroger(*_: Any) -> list[dict[str, Any]]:
        raise AssertionError("réseau appelé par une lecture")

    monkeypatch.setattr(catalogue, "interroger", interroger)
    monkeypatch.setenv("OPENROUTER_API_KEY", "valeur-factice")
    demande = {"action": "catalogue_fournisseur", "fournisseur": "openrouter", "actualiser": True}
    reponse = client.post("/constat/projet/lecture", json=demande, headers=ORIGINE)
    assert reponse.status_code == 422


def test_une_lecture_qui_doit_ecrire_est_renvoyee_a_la_file(racine, client, exemple):
    # Bug attrapé : compléter un ancien profil hors de la file écrase une écriture simultanée.
    profil = next((racine / "projets" / exemple / "sources").glob("*.profil.json"))
    ancien = {k: v for k, v in projets.lire_json(profil).items() if k != "empreinte"}
    projets.ecrire_json(profil, ancien)
    demande = {"action": "ouvrir", "projet": exemple}

    assert client.post("/constat/projet/lecture", json=demande, headers=ORIGINE).status_code == 409
    assert projets.lire_json(profil) == ancien

    # Une fois le profil complété par la file, la route sert de nouveau.
    assert (par_le_graphe(racine, demande))["ok"] is True
    assert client.post("/constat/projet/lecture", json=demande, headers=ORIGINE).status_code == 200


def test_un_resultat_sans_forme_json_est_renvoye_a_la_file(racine, client, monkeypatch):
    # Bug attrapé : un `NaN` part tel quel et l'interface ne sait pas lire la réponse.
    monkeypatch.setitem(
        graphe_projet.ACTIONS, "lister", ((), lambda racine, inclure_archives: [float("nan")])
    )
    reponse = client.post("/constat/projet/lecture", json={"action": "lister"}, headers=ORIGINE)
    assert reponse.status_code == 409


def test_la_premiere_lecture_voit_les_cles_du_trousseau(racine, client, trousseau, monkeypatch):
    # Bug attrapé : juste après un redémarrage, un onglet annonce une clé absente.
    monkeypatch.setattr(cles, "_charge", False)
    monkeypatch.setattr(cles, "_origine", {})
    monkeypatch.setattr(cles, "_trousseau", set())
    monkeypatch.setenv("DEEPSEEK_API_KEY", "")
    keyring.set_password("constat", "DEEPSEEK_API_KEY", "valeur-factice-96")
    reponse = client.post("/constat/projet/lecture", json={"action": "reglages"}, headers=ORIGINE)
    cle = next(c for c in reponse.json()["resultat"]["cles"] if c["nom"] == "DEEPSEEK_API_KEY")
    assert (cle["presente"], cle["source"]) == (True, "trousseau")


def test_un_fichier_illisible_est_redemande_a_la_file(racine, client, exemple):
    # Bug attrapé : une lecture tombée entre deux fichiers d'une écriture ferme le projet ouvert.
    (racine / "projets" / exemple / "projet.json").write_text("{", encoding="utf-8")
    demande = {"action": "ouvrir", "projet": exemple}
    assert par_le_graphe(racine, demande)["erreur"] == graphe_projet.ERREUR_GENERIQUE
    reponse = client.post("/constat/projet/lecture", json=demande, headers=ORIGINE)
    assert reponse.status_code == 409


def test_un_refus_est_le_meme_que_par_le_graphe(racine, client, exemple, monkeypatch):
    # Bug attrapé : un projet sensible se lit par la route alors que le traçage est actif.
    projets.definir_sensibilite(racine, exemple, True)
    monkeypatch.setattr(connexions, "tracage_actif", lambda: True)
    for projet in (exemple, "absent"):
        demande = {"action": "ouvrir", "projet": projet}
        reponse = client.post("/constat/projet/lecture", json=demande, headers=ORIGINE)
        assert reponse.status_code == 200
        assert reponse.json()["ok"] is False
        assert reponse.json() == par_le_graphe(racine, demande)


def test_la_route_refuse_une_origine_etrangere(racine, client):
    reponse = client.post(
        "/constat/projet/lecture",
        json={"action": "lister"},
        headers={"Origin": "https://exemple.test"},
    )
    assert reponse.status_code == 403
