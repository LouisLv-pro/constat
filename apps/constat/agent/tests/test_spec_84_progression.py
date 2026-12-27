"""Spec 84, décision 0025 : pendant la création de l'exemple riche, la route
`GET /constat/exemple-riche/progression` rend le texte de l'étape en cours, hors de la file des runs ;
elle rend `null` une fois la création finie, même en échec."""

from pathlib import Path

from starlette.testclient import TestClient

from constat import config, projets, routes
from constat.graphe_projet import build_graphe_projet
from constat.projets import ErreurProjet


def lire(client: TestClient) -> object:
    reponse = client.get(
        "/constat/exemple-riche/progression", headers={"Origin": "http://localhost:1420"}
    )
    assert reponse.status_code == 200
    return reponse.json()["texte"]


def test_la_route_rend_l_etape_en_cours_puis_rien_apres_un_echec(tmp_path, monkeypatch):
    # Bug attrapé : la progression notée par l'action n'atteint pas la route (autre racine, autre
    # état), ou reste affichée après un échec (le bouton resterait sur « Dépôt de… »).
    racine = tmp_path / "donnees"
    monkeypatch.setattr(config, "DATA_DIR", racine)
    client = TestClient(routes.app, base_url="http://localhost:2024")
    vus: list[object] = []

    def ajouter_source(racine_: Path, id_projet: str, nom_fichier: str, contenu: bytes) -> dict:
        vus.append(lire(client))
        raise ErreurProjet("arrêt du test")

    monkeypatch.setattr(projets, "ajouter_source", ajouter_source)
    sortie = build_graphe_projet(Path(config.DATA_DIR)).invoke({"action": "creer_exemple_riche"})

    assert sortie["ok"] is False
    assert vus == ["Dépôt de magasins…"]
    assert lire(client) is None


def test_la_route_refuse_une_origine_etrangere():
    client = TestClient(routes.app, base_url="http://localhost:2024")
    reponse = client.get(
        "/constat/exemple-riche/progression", headers={"Origin": "https://exemple.test"}
    )
    assert reponse.status_code == 403
