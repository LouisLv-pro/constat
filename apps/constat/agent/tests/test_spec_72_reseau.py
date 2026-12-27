"""Spec 72, hors du faux réseau de `test_spec_72` : un serveur éteint par le vrai transport, et
le diagnostic de la clé du modèle par défaut pour un préréglage.

Bug réel corrigé : la `ConnectError` levée par le transport réel ne porte pas encore sa requête ;
la garde du pilote `compatible` levait alors `RuntimeError`, et l'essai rendait `inconnue` au
lieu de `reseau` (la carte n'affichait pas « Le serveur ne répond pas »). Le test vise un port
local fermé (ouvert puis relâché) : aucun réseau extérieur.
"""

import asyncio
import socket

import pytest

from constat import catalogue, config, diagnostic


def _port_ferme() -> int:
    with socket.socket() as prise:
        prise.bind(("127.0.0.1", 0))
        return prise.getsockname()[1]


def test_l_essai_d_un_serveur_eteint_est_classe_reseau() -> None:
    _, classe = asyncio.run(catalogue.essayer("essai", "", f"http://127.0.0.1:{_port_ferme()}/v1"))

    assert classe == "reseau"


def test_un_compatible_qui_rend_le_tableau_seul_est_lu() -> None:
    # Bug réel évité : l'exemple de réponse de Mistral pour `/models` est un tableau sans
    # enveloppe `data` (doc lue le 2026-12-14) ; exiger `data` rendait le catalogue illisible.
    import httpx

    from constat import connexions

    def repondre(requete: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=[{"id": "mistral-large-latest"}], request=requete)

    reel = connexions.garde_async

    def garde_simulee(_interne: object, local: bool, nom: str) -> httpx.AsyncBaseTransport:
        return reel(httpx.MockTransport(repondre), local, nom)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(connexions, "garde_async", garde_simulee)
        nombre, classe = asyncio.run(
            catalogue.essayer("mistral", "cle", "https://api.mistral.ai/v1")
        )

    assert (nombre, classe) == (1, None)


def _cle_modele() -> dict:
    return next(c for c in diagnostic.diagnostiquer() if c["id"] == "cle_modele")


def test_le_diagnostic_connait_la_cle_d_un_prereglage_et_un_local_sans_cle(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Bug réel : le diagnostic ne connaissait que les trois natifs ; un modèle par défaut
    # `gemini:` y était « fournisseur inconnu », et le remède renvoyait au `.env` sans nom.
    monkeypatch.setattr(config, "MODEL", "gemini:gemini-pro")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    sans = _cle_modele()
    assert sans["etat"] != "ok"
    assert "GEMINI_API_KEY" in sans["remede"]

    monkeypatch.setenv("GEMINI_API_KEY", "cle-factice-de-test")
    assert _cle_modele()["etat"] == "ok"

    monkeypatch.setattr(config, "MODEL", "ollama:qwen")
    assert _cle_modele()["etat"] == "ok"
