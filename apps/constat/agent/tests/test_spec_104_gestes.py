"""Spec 104 (décision 0034) : les gestes de rangement s'écrivent hors de la file des runs, par
`POST /constat/projet/geste`, un par un et sans toucher à ce qu'un tour de l'agent lit ou écrit."""

import re
import threading
from pathlib import Path
from typing import Any

import pytest
from starlette.testclient import TestClient

from constat import config, graphe_projet, modeles, projets, routes

ORIGINE = {"Origin": "http://localhost:1420"}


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


def poster(client: TestClient, demande: Any, origine: dict[str, str] | None = None) -> Any:
    return client.post("/constat/projet/geste", json=demande, headers=origine or ORIGINE)


def test_un_geste_est_ecrit_et_rend_ce_que_rend_le_graphe(racine, client, exemple) -> None:
    rendu = poster(client, {"action": "renommer_projet", "projet": exemple, "nom": "Boutiques"})
    assert rendu.status_code == 200
    assert rendu.json()["resultat"]["nom"] == "Boutiques"

    epingler = {"action": "definir_etat_projet", "projet": exemple, "epingle": True}
    assert poster(client, epingler).json()["resultat"]["epingle"] is True
    fiche = projets.lister_projets(racine)[0]
    assert (fiche["nom"], fiche["epingle"]) == ("Boutiques", True)


def test_une_source_s_epingle_par_la_route(racine, client, exemple) -> None:
    demande = {"action": "etat_source", "projet": exemple, "table": "ventes", "epingle": True}
    assert poster(client, demande).json()["ok"] is True
    assert projets.ouvrir_projet(racine, exemple)["sources"][0]["epingle"] is True


def test_un_refus_garde_son_message(racine, client, exemple) -> None:
    rendu = poster(client, {"action": "renommer_projet", "projet": exemple, "nom": "  "})
    assert rendu.status_code == 200
    assert rendu.json()["ok"] is False
    assert "1 à 80 caractères" in rendu.json()["erreur"]


@pytest.mark.parametrize(
    "demande",
    [
        # Ce qu'un tour lit ou écrit reste dans la file.
        {"action": "definir_glossaire", "projet": "p", "texte": "x"},
        {"action": "definir_reglages", "valeurs": {}},
        {"action": "supprimer_projet", "projet": "p", "confirmation": "p"},
        # Archiver une source change ce que l'agent peut interroger, au milieu de son tour.
        {"action": "etat_source", "projet": "p", "table": "ventes", "archive": True},
        {"action": "lister"},
        {"action": "inconnue"},
        ["renommer_projet"],
    ],
)
def test_la_route_refuse_ce_qui_n_est_pas_un_geste(racine, client, demande) -> None:
    assert poster(client, demande).status_code == 422
    assert not racine.exists()


def test_une_page_d_un_autre_site_est_refusee(racine, client, exemple) -> None:
    demande = {"action": "renommer_projet", "projet": exemple, "nom": "Volé"}
    assert poster(client, demande, {"Origin": "https://exemple.fr"}).status_code == 403
    assert projets.ouvrir_projet(racine, exemple)["nom"] != "Volé"


def test_un_geste_et_une_ecriture_de_la_file_en_meme_temps_se_gardent_l_un_l_autre(
    racine, exemple, monkeypatch
) -> None:
    """`projet.json` porte le nom, l'épingle, le modèle et la sensibilité : deux écritures à la
    fois ne doivent pas effacer le champ de l'autre."""
    monkeypatch.setattr(modeles, "controler", lambda id_, **_: id_)
    depart = threading.Barrier(4)

    def ecrire(fonction: Any) -> threading.Thread:
        def corps() -> None:
            depart.wait()
            fonction()

        fil = threading.Thread(target=corps)
        fil.start()
        return fil

    for tour in range(25):
        depart.reset()
        fils = [
            ecrire(lambda t=tour: projets.renommer(racine, exemple, f"Nom {t}")),
            ecrire(lambda t=tour: projets.definir_etat(racine, exemple, epingle=t % 2 == 0)),
            ecrire(lambda t=tour: projets.definir_sensibilite(racine, exemple, t % 2 == 0)),
            ecrire(lambda t=tour: modeles.definir_modele_projet(racine, exemple, f"faux:{t}")),
        ]
        for fil in fils:
            fil.join()
        fiche = projets.lire_json(racine / "projets" / exemple / "projet.json")
        assert (fiche["nom"], fiche["epingle"], fiche["sensible"], fiche["modele"]) == (
            f"Nom {tour}",
            tour % 2 == 0,
            tour % 2 == 0,
            f"faux:{tour}",
        )


def test_l_interface_et_l_agent_ont_la_meme_liste_de_gestes() -> None:
    web = Path(__file__).parents[2] / "web" / "src" / "lib" / "lecture.ts"
    liste = web.read_text(encoding="utf-8").split("GESTES = new Set([")[1].split("])")[0]
    assert set(re.findall(r'"([a-z_]+)"', liste)) == set(graphe_projet.GESTES)
