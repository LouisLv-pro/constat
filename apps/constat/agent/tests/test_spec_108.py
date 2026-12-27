"""Spec 108, décision 0035 : la région du compte LangSmith, et ce que LangSmith répond aux envois.

Un vrai client LangSmith parle à un faux serveur local : `…/api` pour les États-Unis, `…/eu.api`
pour l'Europe. Rien ne sort du poste."""

import json
import os
import threading
import time
from collections.abc import Callable, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import langsmith
import pytest
import zstandard
from langchain_core.runnables import RunnableLambda
from langsmith import run_trees
from starlette.testclient import TestClient

from constat import cles, config, diagnostic, envoi_traces, projets, reglages, routes, traces

ORIGINE = {"Origin": "http://localhost:1420"}
CLE = "lsv2-factice-QzxSecretSmith"


class FauxLangSmith:
    """Note chaque envoi (`(chemin, clé, corps)`) et répond `codes[préfixe]`, 202 par défaut."""

    def __init__(self) -> None:
        self.envois: list[tuple[str, str | None, bytes]] = []
        self.entetes: list[Any] = []
        self.codes: dict[str, int] = {}
        self.delai = 0.0
        faux = self

        class Reponses(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                self._rendre(200)

            def do_POST(self) -> None:
                corps = self.rfile.read(int(self.headers.get("content-length") or 0))
                if self.headers.get("content-encoding") == "zstd":
                    corps = zstandard.ZstdDecompressor().decompressobj().decompress(corps)
                faux.envois.append((self.path, self.headers.get("x-api-key"), corps))
                faux.entetes.append(self.headers)
                time.sleep(faux.delai)
                self._rendre(faux.codes.get(self.path.split("/")[1], 202))

            def _rendre(self, code: int) -> None:
                self.send_response(code)
                self.send_header("content-length", "2")
                self.end_headers()
                self.wfile.write(b"{}")

            def log_message(self, format: str, *args: Any) -> None:
                pass

        self.serveur = ThreadingHTTPServer(("127.0.0.1", 0), Reponses)
        threading.Thread(target=self.serveur.serve_forever, args=(0.02,), daemon=True).start()

    @property
    def modele_d_adresse(self) -> str:
        return f"http://127.0.0.1:{self.serveur.server_port}/{{prefixe}}api"

    def chemins(self) -> list[str]:
        return [chemin for chemin, _, _ in self.envois]


@pytest.fixture
def faux(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[FauxLangSmith]:
    """Aucune adresse dans l'environnement, une clé factice, un état vierge."""
    serveur = FauxLangSmith()
    for variable in (*envoi_traces.VARIABLES_ADRESSE, *envoi_traces.VARIABLES_ESPACE):
        monkeypatch.delenv(variable, raising=False)
    monkeypatch.setattr(envoi_traces, "_demarrage", None)
    monkeypatch.setenv("LANGSMITH_API_KEY", CLE)
    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "donnees")
    monkeypatch.setattr(config, "ADRESSE_LANGSMITH", serveur.modele_d_adresse)
    monkeypatch.setattr(envoi_traces, "_region", None)
    monkeypatch.setattr(envoi_traces, "_suivi", envoi_traces.Suivi())
    yield serveur
    serveur.serveur.shutdown()
    serveur.serveur.server_close()


@pytest.fixture
def tracage(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Le traçage envoie pour de bon, vers le faux serveur."""
    monkeypatch.setenv("LANGSMITH_TRACING", "true")
    monkeypatch.setenv("LANGSMITH_TRACING_SAMPLING_RATE", "1")
    monkeypatch.setattr(run_trees, "_CLIENT", None)
    traces.brancher_masquage.cache_clear()
    yield
    traces.brancher_masquage.cache_clear()


@pytest.fixture
def client() -> TestClient:
    return TestClient(routes.app, base_url="http://localhost:2024")


def attendre(condition: Callable[[], bool]) -> None:
    fin = time.monotonic() + 10
    while not condition():
        assert time.monotonic() < fin, "rien n'est arrivé"
        time.sleep(0.02)


def tracer(texte: str) -> None:
    """Une exécution tracée, comme un run du serveur : le traceur prend le client global."""
    RunnableLambda(lambda x: x).invoke({"contenu_b64": texte, "table": "ventes"})
    run_trees.get_cached_client().flush()


def controle_traces() -> dict[str, Any]:
    return next(c for c in diagnostic.diagnostiquer() if c["id"] == "traces")


# --- Région --------------------------------------------------------------------------------------


def test_la_region_choisie_sert_tout_de_suite_et_masque_toujours(faux, tracage) -> None:
    # Bugs attrapés : l'ancien client garde l'ancienne adresse jusqu'au redémarrage ; le client
    # recréé a perdu son masque et envoie le contenu d'un fichier déposé.
    envoi_traces._region = "us"
    traces.brancher_masquage()
    tracer("avant")
    attendre(lambda: "/api/runs/multipart" in faux.chemins())
    faux.envois.clear()

    envoi_traces.definir_region(config.DATA_DIR, "eu")
    tracer("contenu-secret-qzx")

    attendre(lambda: any(b"ventes" in corps for _, _, corps in faux.envois))
    assert set(faux.chemins()) == {"/eu.api/runs/multipart"}
    corps = b"".join(c for _, _, c in faux.envois)
    assert b"contenu-secret-qzx" not in corps
    assert "masqué".encode() in corps or b"masqu\\u00e9" in corps


def test_la_region_survit_a_un_redemarrage(faux, monkeypatch) -> None:
    envoi_traces.definir_region(config.DATA_DIR, "eu")
    monkeypatch.setattr(envoi_traces, "_region", None)

    envoi_traces.charger()

    assert (envoi_traces.etat()["region"], envoi_traces.etat()["source"]) == ("eu", "utilisateur")
    assert envoi_traces.adresse().endswith("/eu.api")


def test_sans_choix_les_traces_partent_aux_etats_unis_comme_avant(faux, tracage) -> None:
    # Bug attrapé : l'adresse affichée n'est pas celle du client de traces.
    traces.brancher_masquage()
    assert run_trees.get_cached_client().api_url == envoi_traces.adresse()
    assert envoi_traces.adresse().endswith("/api")
    assert (envoi_traces.etat()["region"], envoi_traces.etat()["source"]) == ("us", "defaut")


def test_les_adresses_sont_celles_de_la_documentation(monkeypatch) -> None:
    for variable in envoi_traces.VARIABLES_ADRESSE:
        monkeypatch.delenv(variable, raising=False)
    adresses = {}
    for region in envoi_traces.REGIONS:
        monkeypatch.setattr(envoi_traces, "_region", region)
        adresses[region] = envoi_traces.adresse()
    assert adresses == {
        "us": "https://api.smith.langchain.com",
        "eu": "https://eu.api.smith.langchain.com",
        "apac": "https://apac.api.smith.langchain.com",
        "aws": "https://aws.api.smith.langchain.com",
        "azure": "https://azure.api.smith.langchain.com",
    }


def test_l_environnement_l_emporte_et_ferme_le_choix(faux, monkeypatch) -> None:
    # Bugs attrapés : le choix de l'app contredit `LANGSMITH_ENDPOINT` sans le dire ; une adresse
    # privée, qui peut porter un identifiant, sort dans une réponse.
    envoi_traces.definir_region(config.DATA_DIR, "apac")
    europe = faux.modele_d_adresse.replace("{prefixe}", "eu.")
    monkeypatch.setenv("LANGSMITH_ENDPOINT", f"{europe}/")

    assert envoi_traces.adresse() == europe
    assert (envoi_traces.etat()["region"], envoi_traces.etat()["source"]) == ("eu", "environnement")
    with pytest.raises(projets.ErreurProjet, match="LANGSMITH_ENDPOINT"):
        envoi_traces.definir_region(config.DATA_DIR, "us")

    monkeypatch.setenv("LANGSMITH_ENDPOINT", "https://moi:mot-de-passe@langsmith.interne")
    assert envoi_traces.etat()["region"] is None
    assert "interne" not in json.dumps(envoi_traces.etat())


@pytest.mark.parametrize(
    "contenu", ["{", "[]", '{"region": "lune"}', '{"region": ["eu"]}', "\udcff"]
)
def test_un_fichier_abime_vaut_aucun_choix(faux, contenu) -> None:
    config.DATA_DIR.mkdir(parents=True)
    fichier = config.DATA_DIR / envoi_traces.NOM_FICHIER
    fichier.write_bytes(contenu.encode("utf-8", "surrogateescape"))

    envoi_traces.charger()

    assert envoi_traces.etat()["source"] == "defaut"


# --- Vérification ----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("code", "reponse"),
    [
        (422, "acceptee"),
        (202, "acceptee"),
        (401, "refusee"),
        (403, "refusee"),
        (503, "injoignable"),
    ],
)
def test_verifier_envoie_un_lot_vide_et_lit_la_reponse(faux, code, reponse) -> None:
    envoi_traces.definir_region(config.DATA_DIR, "eu")
    faux.codes["eu.api"] = code

    assert envoi_traces.verifier()["reponse"] == reponse

    ((chemin, cle, corps),) = faux.envois
    assert (chemin, cle) == ("/eu.api/runs/multipart", CLE)
    assert corps == b"--constat--\r\n"


def test_verifier_sans_reseau_ou_sans_cle_ne_leve_pas(faux, monkeypatch) -> None:
    monkeypatch.setattr(config, "ADRESSE_LANGSMITH", "http://127.0.0.1:9/{prefixe}api")
    assert envoi_traces.verifier()["reponse"] == "injoignable"

    monkeypatch.setattr(envoi_traces, "_suivi", envoi_traces.Suivi())
    monkeypatch.setattr(config, "ADRESSE_LANGSMITH", faux.modele_d_adresse)
    monkeypatch.delenv("LANGSMITH_API_KEY")
    assert envoi_traces.verifier()["reponse"] is None
    assert faux.envois == []


def test_verifier_envoie_les_memes_entetes_que_le_sdk(faux, monkeypatch) -> None:
    # Bug attrapé : une clé d'organisation ou collée entre guillemets, que le SDK sait lire, est
    # dite refusée alors que ses traces arrivent.
    monkeypatch.setenv("LANGSMITH_API_KEY", f'"{CLE}"')
    monkeypatch.setenv("LANGSMITH_WORKSPACE_ID", "espace-1")

    envoi_traces.verifier()

    (entetes,) = faux.entetes
    assert (entetes["x-api-key"], entetes["x-tenant-id"]) == (CLE, "espace-1")


def test_verifier_ne_laisse_ni_cle_ni_identifiant_dans_le_journal(
    faux, monkeypatch, caplog
) -> None:
    # Bugs attrapés : httpx journalise l'adresse entière ; une clé hors ASCII, illisible pour un
    # en-tête, fait lever la vérification avec la clé dans le message.
    caplog.set_level("DEBUG")
    port = faux.serveur.server_port
    monkeypatch.setenv("LANGSMITH_ENDPOINT", f"http://moi:mot-de-passe@127.0.0.1:{port}/api")
    assert envoi_traces.verifier()["reponse"] == "acceptee"
    assert faux.entetes[0]["authorization"].startswith("Basic ")

    monkeypatch.setenv("LANGSMITH_API_KEY", "clé-secrète-qzx")
    assert envoi_traces.verifier()["reponse"] == "injoignable"
    assert "mot-de-passe" not in caplog.text
    assert "qzx" not in caplog.text


# --- Client recréé -----------------------------------------------------------------------------------


def test_le_client_est_remplace_sans_jamais_disparaitre(faux, tracage, monkeypatch) -> None:
    # Bug attrapé : un instant sans client global, et le SDK en crée un sans masque.
    traces.brancher_masquage()
    poses: list[dict[str, Any]] = []
    monkeypatch.setattr(langsmith, "configure", lambda **options: poses.append(options))

    envoi_traces.definir_region(config.DATA_DIR, "eu")

    (pose,) = poses
    assert set(pose) == {"client"}
    assert pose["client"].api_url == envoi_traces.adresse()


def test_deux_changements_en_meme_temps_laissent_le_client_a_jour(
    faux, tracage, monkeypatch
) -> None:
    # Bug attrapé : le second changement, arrivé pendant le premier, ne recrée rien ; les traces
    # partent dans une région, l'interface en montre une autre.
    poses: list[str] = []

    def client_lent(api_url: str, **_: Any) -> Any:
        time.sleep(0.002)
        return SimpleNamespace(api_url=api_url)

    monkeypatch.setattr(langsmith, "Client", client_lent)
    monkeypatch.setattr(langsmith, "configure", lambda client: poses.append(client.api_url))
    traces.brancher_masquage()
    for _ in range(20):
        depart = threading.Barrier(2)

        def choisir(region: str, depart: threading.Barrier = depart) -> None:
            depart.wait()
            envoi_traces.definir_region(config.DATA_DIR, region)

        fils = [threading.Thread(target=choisir, args=(r,)) for r in ("eu", "apac")]
        for fil in fils:
            fil.start()
        for fil in fils:
            fil.join()
        assert poses[-1] == envoi_traces.adresse()
        ecrite = projets.lire_json(config.DATA_DIR / envoi_traces.NOM_FICHIER)["region"]
        assert ecrite == envoi_traces.etat()["region"]


# --- Diagnostic --------------------------------------------------------------------------------------


def test_un_envoi_refuse_se_voit_au_diagnostic_puis_un_envoi_accepte_l_efface(
    faux, tracage
) -> None:
    # Bug réel : 57 envois refusés, et le diagnostic disait « Clé présente ».
    envoi_traces._region = "eu"
    traces.brancher_masquage()
    faux.codes["eu.api"] = 403
    tracer("a")
    attendre(lambda: envoi_traces.etat()["reponse"] == "refusee")

    refuse = controle_traces()
    assert (refuse["etat"], refuse["requis"]) == ("attention", False)
    assert "refuse la clé" in refuse["detail"]
    assert "Paramètres, Services" in refuse["remede"]
    assert CLE not in json.dumps(refuse)

    faux.codes["eu.api"] = 202
    tracer("b")
    attendre(lambda: envoi_traces.etat()["reponse"] == "acceptee")
    assert controle_traces()["etat"] == "ok"


def test_le_remede_nomme_la_variable_quand_elle_decide(faux, monkeypatch) -> None:
    monkeypatch.setenv("LANGSMITH_ENDPOINT", faux.modele_d_adresse.replace("{prefixe}", ""))
    faux.codes["api"] = 403
    envoi_traces.verifier()

    assert "LANGSMITH_ENDPOINT" in controle_traces()["remede"]


@pytest.mark.parametrize("code", [408, 429, 500, 503])
def test_une_panne_passagere_ne_dit_rien_de_la_cle(faux, code) -> None:
    envoi_traces._suivi.noter(202)
    envoi_traces._suivi.noter(code)
    assert envoi_traces.etat()["reponse"] == "acceptee"


def test_un_envoi_retardataire_de_l_ancien_client_ne_compte_plus(faux) -> None:
    # Bug attrapé : la région est bonne, mais un dernier refus de l'ancienne la montre refusée.
    ancien = SimpleNamespace(session=SimpleNamespace(hooks={"response": []}))
    envoi_traces.suivre(ancien)
    envoi_traces.definir_region(config.DATA_DIR, "eu")

    refus = SimpleNamespace(request=SimpleNamespace(method="POST"), status_code=403)
    ancien.session.hooks["response"][0](refus)

    assert envoi_traces.etat()["reponse"] is None


# --- Clé et routes -------------------------------------------------------------------------------------


def test_une_nouvelle_cle_sert_tout_de_suite(faux, tracage) -> None:
    # Bug attrapé : la clé enregistrée n'est prise qu'au prochain démarrage.
    traces.brancher_masquage()
    envoi_traces._suivi.noter(403)

    cles.enregistrer("LANGSMITH_API_KEY", "lsv2-factice-nouvelle")

    assert run_trees.get_cached_client().api_key == "lsv2-factice-nouvelle"
    assert envoi_traces.etat()["reponse"] is None


def test_changer_la_cle_avant_tout_graphe_ne_cree_pas_de_client(faux, monkeypatch) -> None:
    traces.brancher_masquage.cache_clear()
    monkeypatch.setattr(langsmith, "Client", lambda **_: pytest.fail("client créé trop tôt"))
    cles.enregistrer("LANGSMITH_API_KEY", "lsv2-factice-nouvelle")


def test_les_routes_gardent_la_region_et_verifient_la_cle(faux, client) -> None:
    pose = client.put("/constat/langsmith/region", json={"region": "eu"}, headers=ORIGINE)
    assert pose.status_code == 200
    assert (
        pose.json() == envoi_traces.etat() == reglages.lire_reglages(config.DATA_DIR)["langsmith"]
    )
    assert projets.lire_json(config.DATA_DIR / envoi_traces.NOM_FICHIER) == {"region": "eu"}

    faux.codes["eu.api"] = 422
    essai = client.post("/constat/langsmith/essai", headers=ORIGINE)
    assert essai.json()["reponse"] == "acceptee"
    assert CLE not in essai.text


@pytest.mark.parametrize("corps", [{"region": "lune"}, {"region": None}, {}, ["eu"]])
def test_la_route_refuse_une_region_inconnue(faux, client, corps) -> None:
    rendu = client.put("/constat/langsmith/region", json=corps, headers=ORIGINE)
    assert (rendu.status_code, rendu.json()) == (422, {"erreur": envoi_traces.REFUS_REGION})
    assert not config.DATA_DIR.exists()


def test_une_page_d_un_autre_site_ne_choisit_ni_ne_verifie(faux, client) -> None:
    ailleurs = {"Origin": "https://exemple.fr"}
    region = client.put("/constat/langsmith/region", json={"region": "eu"}, headers=ailleurs)
    essai = client.post("/constat/langsmith/essai", headers=ailleurs)
    assert (region.status_code, essai.status_code) == (403, 403)
    assert faux.envois == []
    assert not config.DATA_DIR.exists()


@pytest.mark.parametrize("actif", [True, False])
def test_au_demarrage_la_cle_est_verifiee_si_le_tracage_est_actif(faux, monkeypatch, actif) -> None:
    # Bugs attrapés : l'accueil ne sait rien avant la première question ; un poste sans traçage
    # appelle LangSmith.
    monkeypatch.setenv("LANGSMITH_TRACING", "true" if actif else "false")
    monkeypatch.setattr(routes.file_reactive, "brancher", lambda: None)
    faux.codes["api"] = 403

    faux.delai = 0.2  # l'accueil demande le diagnostic avant la réponse

    with TestClient(routes.app, base_url="http://localhost:2024"):
        assert controle_traces()["etat"] == ("attention" if actif else "ok")
    assert len(faux.envois) == int(actif)
    assert os.environ["LANGSMITH_API_KEY"] == CLE


def test_langsmith_muet_ne_retient_ni_le_demarrage_ni_l_arret(faux, monkeypatch) -> None:
    monkeypatch.setenv("LANGSMITH_TRACING", "true")
    monkeypatch.setattr(routes.file_reactive, "brancher", lambda: None)
    faux.delai = 3
    debut = time.monotonic()

    with TestClient(routes.app, base_url="http://localhost:2024"):
        pass

    assert time.monotonic() - debut < 2
