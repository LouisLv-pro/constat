"""Diagnostic du poste (spec 45) : cinq contrôles calculés par le code, sans réseau ni modèle, et
le texte à copier dans un rapport de bogue.

Formes fixées (la spec ne les nomme pas) : ids `donnees`, `cle_modele`, `jev`, `traces`,
`duckdb` ; `etat` d'un échec : `erreur` pour un contrôle requis, `attention` ou `erreur` pour les
autres (`attention` pour les traces) ; le texte porte une ligne par contrôle avec son libellé et
son état.

L'environnement est simulé : dossier des données, PATH, clés (valeurs factices) et version de
DuckDB. Aucun `.env` n'est lu ; rien ne dépend de la machine.
"""

import importlib.metadata
import json
import os
import platform
import re
import socket
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import duckdb
import pytest

from constat import config, connexions, diagnostic, fournisseurs, projets
from constat.graphe_projet import build_graphe_projet

CLES = ("OPENROUTER_API_KEY", "DEEPSEEK_API_KEY", "TYPESAFE_API_KEY", "LANGSMITH_API_KEY")
# Valeurs factices et distinctives : leurs fragments ne ressemblent à rien d'autre d'une réponse.
SECRETS = {
    "OPENROUTER_API_KEY": "sk-or-test-QzxSecretRouteur",
    "DEEPSEEK_API_KEY": "sk-ds-test-QzxSecretDeepseek",
    "TYPESAFE_API_KEY": "ts-test-QzxSecretTypesafe",
    "LANGSMITH_API_KEY": "ls-test-QzxSecretSmith",  # sans « langsmith », nom d'un champ rendu
}
IDS = ["donnees", "cle_modele", "jev", "traces", "duckdb"]
REQUIS = {"donnees": True, "cle_modele": False, "jev": False, "traces": False, "duckdb": True}
CHAMPS = {"id", "libelle", "etat", "detail", "remede", "requis"}
ETATS = {"ok", "attention", "erreur"}
NOM_PROJET_PRIVE = "Zorglub Confidentiel"
RE_CHEMIN = re.compile(r"(?:^|[\s\"'(])(?:/(?:[\w.-]+/)+[\w.-]*|[A-Za-z]:\\)")


# --- Outils communs -----------------------------------------------------------------------------


def diagnostiquer() -> list[dict[str, Any]]:
    return diagnostic.diagnostiquer()


def texte(controles: list[dict[str, Any]]) -> str:
    return diagnostic.texte(controles)


def controle(controles: list[dict[str, Any]], id_: str) -> dict[str, Any]:
    trouves = [c for c in controles if c["id"] == id_]
    assert len(trouves) == 1, f"un contrôle `{id_}` attendu, reçu {[c['id'] for c in controles]}"
    return trouves[0]


@pytest.fixture
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """Poste neuf : dossier des données vide et inscriptible, aucune clé ; le PATH ne contient
    qu'un dossier vide."""
    racine = tmp_path / "donnees"
    racine.mkdir()
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    for variable in CLES:
        monkeypatch.delenv(variable, raising=False)
    monkeypatch.setenv("PATH", str(bin_))
    monkeypatch.setattr(config, "DATA_DIR", racine)
    monkeypatch.setattr(config, "MODEL", "openrouter:anthropic/claude-sonnet-5.5")
    monkeypatch.setattr(config, "DECISIONS_ACTIVES", True)
    return SimpleNamespace(racine=racine, bin=bin_, tmp=tmp_path)


@pytest.fixture
def env_complet(env: SimpleNamespace, monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """Tout est en place : clés posées (valeurs factices)."""
    for variable in ("OPENROUTER_API_KEY", "TYPESAFE_API_KEY", "LANGSMITH_API_KEY"):
        monkeypatch.setenv(variable, SECRETS[variable])
    return env


def toutes_les_cles(monkeypatch: pytest.MonkeyPatch) -> None:
    """Toutes les clés posées, dont celle de l'autre fournisseur."""
    for variable, secret in SECRETS.items():
        monkeypatch.setenv(variable, secret)


def fausse_version_duckdb(monkeypatch: pytest.MonkeyPatch, version: str) -> None:
    reel = importlib.metadata.version

    def faux(nom: str) -> str:
        return version if nom.lower() == "duckdb" else reel(nom)

    monkeypatch.setattr(importlib.metadata, "version", faux)
    monkeypatch.setattr(duckdb, "__version__", version)


def fragments(secret: str, taille: int = 8) -> set[str]:
    return {secret[i : i + taille] for i in range(len(secret) - taille + 1)}


def verifier_propre(sortie: object, env: SimpleNamespace) -> None:
    """Ni chemin du disque, ni valeur de clé (même coupée), ni nom de projet dans `sortie`."""
    contenu = sortie if isinstance(sortie, str) else json.dumps(sortie, ensure_ascii=False)
    for chemin in (env.tmp, env.racine, env.bin, Path.home()):
        assert str(chemin) not in contenu, f"chemin du disque dans la sortie : {chemin}"
    assert RE_CHEMIN.search(contenu) is None, f"chemin absolu dans la sortie : {contenu}"
    for nom, secret in SECRETS.items():
        for fragment in fragments(secret):
            assert fragment not in contenu, f"fragment de {nom} dans la sortie : {fragment!r}"
    assert "Zorglub" not in contenu
    assert "zorglub" not in contenu


@pytest.fixture
def sans_reseau(monkeypatch: pytest.MonkeyPatch) -> None:
    """Toute tentative de connexion ou de résolution de nom échoue le test."""

    def interdit(*args: object, **kwargs: object) -> None:
        raise AssertionError("le diagnostic ne doit appeler aucun service")

    monkeypatch.setattr(socket.socket, "connect", interdit)
    monkeypatch.setattr(socket, "create_connection", interdit)
    monkeypatch.setattr(socket, "getaddrinfo", interdit)


@pytest.fixture
def sans_modele(monkeypatch: pytest.MonkeyPatch) -> None:
    def interdit(*args: object, **kwargs: object) -> None:
        raise AssertionError("le diagnostic ne doit pas créer de modèle")

    monkeypatch.setattr("langchain.chat_models.init_chat_model", interdit)


# --- Poste neuf et poste complet ----------------------------------------------------------------


def test_le_diagnostic_rend_les_cinq_controles_dans_l_ordre_de_la_spec(env: SimpleNamespace):
    # Bug attrapé : un contrôle oublié (Jev) ou un champ manquant que l'interface lit.
    controles = diagnostiquer()

    assert [c["id"] for c in controles] == IDS
    for c in controles:
        assert set(c) == CHAMPS | ({"tracage_langsmith"} if c["id"] == "traces" else set())
        assert c["etat"] in ETATS
        assert isinstance(c["libelle"], str) and c["libelle"].strip()
        assert isinstance(c["requis"], bool)


def test_un_poste_neuf_rend_les_cles_en_attention_avec_un_remede_et_seuls_dossier_et_duckdb_requis(
    env: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
):
    # Bugs attrapés : une clé manquante marquée « requise » (bloquerait l'exemple et le dépôt) ;
    # un état d'échec sans remède ; Jev rendu ok sans clé ; une clé vide ou faite de blancs
    # comptée comme posée (`variable in os.environ`) ; la clé d'un autre fournisseur qui valide le
    # modèle (« une clé quelconque suffit »).
    controles = diagnostiquer()

    assert {c["id"]: c["requis"] for c in controles} == REQUIS
    hors_ok = [c for c in controles if c["etat"] != "ok"]
    assert hors_ok, "le poste neuf simulé doit avoir au moins un contrôle hors ok"
    for c in hors_ok:
        assert isinstance(c["remede"], str) and c["remede"].strip(), c["id"]
    jev = controle(controles, "jev")
    assert jev["etat"] in {"attention", "erreur"}
    assert jev["requis"] is False

    for valeur in ("", "   "):
        monkeypatch.setenv("OPENROUTER_API_KEY", valeur)
        assert controle(diagnostiquer(), "cle_modele")["etat"] != "ok", repr(valeur)

    monkeypatch.delenv("OPENROUTER_API_KEY")
    monkeypatch.setenv("DEEPSEEK_API_KEY", SECRETS["DEEPSEEK_API_KEY"])  # MODEL : openrouter
    autre = controle(diagnostiquer(), "cle_modele")
    assert autre["etat"] in {"attention", "erreur"}
    assert autre["requis"] is False
    assert autre["remede"].strip()


def test_un_poste_complet_sans_reseau_ni_modele_rend_tout_ok_sans_chemin_ni_cle(
    env_complet: SimpleNamespace,
    sans_reseau: None,
    sans_modele: None,
    monkeypatch: pytest.MonkeyPatch,
):
    # Bugs attrapés : un contrôle qui ne rend jamais `ok` (« Tout est prêt » ne s'afficherait
    # jamais), DuckDB toujours en erreur (version comparée au mauvais format) ; le diagnostic qui
    # ouvre un projet, interroge un service ou instancie le modèle ; un message qui cite un
    # chemin ou un morceau de clé.
    toutes_les_cles(monkeypatch)

    controles = diagnostiquer()

    assert [c["id"] for c in controles] == IDS
    assert {c["id"]: c["etat"] for c in controles} == dict.fromkeys(IDS, "ok")
    assert not (env_complet.racine / "projets").exists()
    verifier_propre(controles, env_complet)


def test_ni_le_diagnostic_ni_son_texte_ne_portent_chemin_cle_ou_nom_de_projet(
    env_complet: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
):
    # Toutes les clés posées, un projet sur disque. Bugs attrapés : le détail d'une clé en
    # reprend un morceau, un contrôle cite le dossier des données ; le texte lit le disque
    # (liste des projets) ou recopie une clé : il serait collé tel quel dans un rapport public.
    toutes_les_cles(monkeypatch)
    projets.creer_projet(env_complet.racine, NOM_PROJET_PRIVE)

    controles = diagnostiquer()

    verifier_propre(controles, env_complet)
    verifier_propre(texte(controles), env_complet)


# --- Dossier des données ------------------------------------------------------------------------


def test_un_dossier_des_donnees_qui_est_un_fichier_rend_erreur_sans_chemin_dans_le_texte(
    env_complet: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
):
    # Bugs attrapés : `exists()` au lieu de `is_dir()` (un fichier passerait) ; un message
    # d'échec, ou le texte qui reprend les détails d'échec, cite le chemin du dossier.
    toutes_les_cles(monkeypatch)
    fichier = env_complet.tmp / "fichier"
    fichier.write_text("x", encoding="utf-8")
    monkeypatch.setattr(config, "DATA_DIR", fichier)

    controles = diagnostiquer()

    assert controle(controles, "donnees")["etat"] == "erreur"
    verifier_propre(controles, env_complet)
    verifier_propre(texte(controles), env_complet)


def test_un_dossier_des_donnees_en_lecture_seule_rend_erreur_avec_son_remede(
    env_complet: SimpleNamespace,
):
    # Bug attrapé : le contrôle regarde seulement que le dossier existe, pas qu'on peut y écrire.
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        pytest.skip("root écrit dans un dossier en lecture seule")
    env_complet.racine.chmod(0o500)
    try:
        c = controle(diagnostiquer(), "donnees")
    finally:
        env_complet.racine.chmod(0o700)

    assert c["etat"] == "erreur"
    assert c["requis"] is True
    assert c["remede"].strip()
    verifier_propre(c, env_complet)


def test_un_dossier_absent_mais_creable_rend_ok_et_le_diagnostic_ne_cree_rien(
    env_complet: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
):
    # Décision B. Premier lancement : `~/.constat` n'existe pas encore. Bugs attrapés : un poste
    # neuf démarre en erreur (l'exemple reste grisé) ; le diagnostic, ou son texte, crée le
    # dossier ou laisse un fichier témoin du contrôle d'écriture.
    absent = env_complet.tmp / "pas-encore" / "donnees"
    monkeypatch.setattr(config, "DATA_DIR", absent)
    avant = sorted(p.relative_to(env_complet.tmp) for p in env_complet.tmp.rglob("*"))

    c = controle(diagnostiquer(), "donnees")
    texte(diagnostiquer())

    assert c["etat"] == "ok"
    assert "créé" in c["detail"].lower()
    assert sorted(p.relative_to(env_complet.tmp) for p in env_complet.tmp.rglob("*")) == avant
    assert not (env_complet.tmp / "pas-encore").exists(), "le diagnostic ne crée aucun dossier"
    assert list(env_complet.racine.iterdir()) == []
    verifier_propre(c, env_complet)


def test_un_dossier_absent_dont_le_parent_n_est_pas_inscriptible_rend_erreur(
    env_complet: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
):
    # Décision B. Bug attrapé : un dossier absent est toujours jugé ok, même quand le premier
    # projet ne pourra pas le créer.
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        pytest.skip("root écrit dans un dossier en lecture seule")
    parent = env_complet.tmp / "verrouille"
    parent.mkdir()
    monkeypatch.setattr(config, "DATA_DIR", parent / "sous" / "donnees")
    parent.chmod(0o500)
    try:
        c = controle(diagnostiquer(), "donnees")
    finally:
        parent.chmod(0o700)

    assert c["etat"] == "erreur"
    assert c["requis"] is True
    assert c["remede"].strip()
    assert not (parent / "sous").exists()
    verifier_propre(c, env_complet)


# --- Clés ---------------------------------------------------------------------------------------


def test_la_cle_du_fournisseur_du_modele_rend_ok_quand_elle_est_posee(
    env: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
):
    # Bug attrapé : le contrôle regarde toutes les clés ou la mauvaise : une clé DeepSeek ne
    # doit pas valider un modèle OpenRouter, et inversement.
    monkeypatch.setenv("OPENROUTER_API_KEY", SECRETS["OPENROUTER_API_KEY"])
    assert controle(diagnostiquer(), "cle_modele")["etat"] == "ok"

    monkeypatch.delenv("OPENROUTER_API_KEY")
    monkeypatch.setenv("DEEPSEEK_API_KEY", SECRETS["DEEPSEEK_API_KEY"])
    monkeypatch.setattr(config, "MODEL", "deepseek:deepseek-chat")
    assert controle(diagnostiquer(), "cle_modele")["etat"] == "ok"


def test_une_connexion_ou_un_fournisseur_personnalise_est_ok_si_sa_cle_eventuelle_est_posee(
    env: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
):
    # Bug réel : seul le registre était consulté : « fournisseur inconnu du diagnostic » pour un
    # modèle local qui répond.
    modeles = [{"id": "m", "outils": True}]
    (env.racine / "connexions.json").write_text(
        json.dumps(
            [
                {"nom": "sans-cle", "adresse": "http://127.0.0.1:9/v1", "modeles": modeles},
                {
                    "nom": "avec-cle",
                    "adresse": "http://127.0.0.1:9/v1",
                    "variable_cle": "MA_CLE",
                    "modeles": modeles,
                },
            ]
        ),
        encoding="utf-8",
    )
    fournisseurs.ajouter(env.racine, "maison", "Maison", "http://127.0.0.1:9/v1", False)
    monkeypatch.delenv("MA_CLE", raising=False)
    monkeypatch.delenv("CONSTAT_CLE_MAISON", raising=False)

    for modele, etat in (
        ("sans-cle:m", "ok"),
        ("avec-cle:m", "attention"),
        ("maison:m", "ok"),
        ("jamais-vu:m", "attention"),
    ):
        monkeypatch.setattr(config, "MODEL", modele)
        assert controle(diagnostiquer(), "cle_modele")["etat"] == etat, modele

    monkeypatch.setattr(config, "MODEL", "avec-cle:m")
    # Cette clé ne se saisit pas dans l'app : le remède ne promet pas le contraire.
    assert "Ajoute MA_CLE dans Paramètres" not in controle(diagnostiquer(), "cle_modele")["remede"]
    monkeypatch.setenv("MA_CLE", SECRETS["OPENROUTER_API_KEY"])
    assert controle(diagnostiquer(), "cle_modele")["etat"] == "ok"


def test_les_remedes_des_cles_de_service_renvoient_aux_parametres(env: SimpleNamespace):
    # Bug réel : l'accueil demandait d'éditer un fichier pour deux clés que l'app enregistre.
    controles = diagnostiquer()

    for id_, service in (("jev", "TypeSafe"), ("traces", "LangSmith")):
        remede = controle(controles, id_)["remede"]
        assert "Paramètres, Fournisseurs" in remede and service in remede
        assert ".env" not in remede


def test_jev_est_ok_avec_sa_cle_et_les_decisions_actives_et_pas_quand_elles_sont_coupees(
    env: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
):
    # Bug attrapé : seule la clé est regardée, `CONSTAT_DECISIONS_ACTIVES=0` est ignoré.
    monkeypatch.setenv("TYPESAFE_API_KEY", SECRETS["TYPESAFE_API_KEY"])
    assert controle(diagnostiquer(), "jev")["etat"] == "ok"

    monkeypatch.setattr(config, "DECISIONS_ACTIVES", False)
    assert controle(diagnostiquer(), "jev")["etat"] != "ok"


def test_les_traces_sont_ok_avec_la_cle_et_jamais_une_erreur_sans_elle(
    env: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
):
    # Bug attrapé : l'absence de LangSmith traitée en erreur (c'est une information).
    sans = controle(diagnostiquer(), "traces")
    assert sans["etat"] == "attention"
    assert sans["requis"] is False

    monkeypatch.setenv("LANGSMITH_API_KEY", SECRETS["LANGSMITH_API_KEY"])
    assert controle(diagnostiquer(), "traces")["etat"] == "ok"


@pytest.mark.parametrize("cle", [None, SECRETS["LANGSMITH_API_KEY"]])
@pytest.mark.parametrize(("valeur", "actif"), [("true", True), ("false", False), (None, False)])
def test_les_traces_disent_si_le_tracage_est_actif_avec_ou_sans_cle(
    env: SimpleNamespace,
    monkeypatch: pytest.MonkeyPatch,
    cle: str | None,
    valeur: str | None,
    actif: bool,
):
    # Bug attrapé : Confidentialité affiche « LangSmith : inconnu », faute de ce champ.
    for variable in connexions.VARIABLES_TRACAGE:
        monkeypatch.delenv(variable, raising=False)
    if cle is not None:
        monkeypatch.setenv("LANGSMITH_API_KEY", cle)
    if valeur is not None:
        monkeypatch.setenv("LANGSMITH_TRACING", valeur)

    assert controle(diagnostiquer(), "traces")["tracage_langsmith"] is actif


# --- DuckDB -------------------------------------------------------------------------------------


@pytest.mark.parametrize("version", ["2.0.0", "2.3.1"])
def test_toute_version_2_de_duckdb_rend_ok(
    env_complet: SimpleNamespace, monkeypatch: pytest.MonkeyPatch, version: str
):
    # Décision D. Bug attrapé : seule la version exacte du verrou est acceptée (une 2.x de
    # correction passerait en erreur).
    fausse_version_duckdb(monkeypatch, version)

    assert controle(diagnostiquer(), "duckdb")["etat"] == "ok"


def test_une_version_3_de_duckdb_rend_attention_car_le_verrou_n_y_est_pas_verifie(
    env_complet: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
):
    # Décision D. Bug attrapé : `>= 2` rend `ok` en 3.x, alors que le verrou n'a été vérifié que
    # sur la 2.x ; ou `erreur`, qui désactiverait l'exemple et le dépôt sans raison.
    fausse_version_duckdb(monkeypatch, "3.0.0")

    c = controle(diagnostiquer(), "duckdb")

    assert c["etat"] == "attention"
    assert c["remede"].strip()


def test_une_version_de_duckdb_que_le_verrou_ne_connait_pas_rend_erreur(
    env_complet: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
):
    # Spec 22 : le verrou (`lock_configuration`) n'est vérifié que sur duckdb >= 2.0.
    # Bug attrapé : la version n'est pas lue, le verrou serait cru sûr sur une version non vérifiée.
    fausse_version_duckdb(monkeypatch, "1.4.0")

    c = controle(diagnostiquer(), "duckdb")

    assert c["etat"] == "erreur"
    assert c["requis"] is True
    assert c["remede"].strip()


# --- Texte du diagnostic ------------------------------------------------------------------------


def test_le_texte_court_dit_l_etat_de_chaque_controle_la_version_de_constat_et_le_systeme(
    env: SimpleNamespace,
):
    # Poste neuf (clés manquantes) : des états variés. Bugs attrapés : un contrôle omis du
    # texte, un texte sans système d'exploitation (inutile dans un rapport de bogue), ou qui
    # embarque la sortie brute des commandes.
    controles = diagnostiquer()

    resultat = texte(controles)

    lignes = [ligne.lower() for ligne in resultat.splitlines()]
    for c in controles:
        assert any(c["libelle"].lower() in ligne and c["etat"] in ligne for ligne in lignes), (
            f"pas de ligne « {c['libelle']} » avec l'état {c['etat']} dans :\n{resultat}"
        )
    assert f"constat {importlib.metadata.version('constat-agent')}" in resultat
    systemes = {platform.system(), {"Darwin": "macOS"}.get(platform.system(), "")} - {""}
    assert any(s in resultat for s in systemes), resultat
    assert len(resultat.splitlines()) <= 20
    assert len(resultat) <= 2000


def test_le_texte_donne_la_version_de_macos_pas_celle_du_noyau(
    env: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
):
    # Décision E. macOS 14.5 tourne sur le noyau Darwin 23.5.0 : un rapport de bogue doit dire
    # « macOS 14.5 ». Bug attrapé : `platform.release()` ou `platform.platform()` donnent 23.5.0.
    monkeypatch.setattr(platform, "system", lambda: "Darwin")
    monkeypatch.setattr(platform, "mac_ver", lambda *a, **k: ("14.5", ("", "", ""), "arm64"))
    monkeypatch.setattr(platform, "release", lambda: "23.5.0")
    monkeypatch.setattr(platform, "version", lambda: "Darwin Kernel Version 23.5.0: test")
    monkeypatch.setattr(platform, "platform", lambda *a, **k: "macOS-23.5.0-arm64-arm-64bit")
    monkeypatch.setattr(
        platform,
        "uname",
        lambda: platform.uname_result("Darwin", "hote", "23.5.0", "Darwin Kernel 23.5.0", "arm64"),
    )

    resultat = texte(diagnostiquer())

    assert "14.5" in resultat
    assert "23.5" not in resultat


def test_l_action_texte_diagnostic_rend_le_texte_a_copier_sans_projet_ni_modele(
    env_complet: SimpleNamespace,
    sans_reseau: None,
    sans_modele: None,
    monkeypatch: pytest.MonkeyPatch,
):
    # Décision de la couche agent : `diagnostiquer` rend la liste seule, le texte vient d'une
    # action à part. Bug attrapé : action non branchée, texte vide, chemin ou clé dans le texte,
    # contrôle omis.
    toutes_les_cles(monkeypatch)

    sortie = build_graphe_projet(env_complet.racine).invoke({"action": "texte_diagnostic"})

    assert sortie["ok"] is True
    assert sortie["erreur"] is None
    resultat = sortie["resultat"]
    assert isinstance(resultat, str) and resultat.strip()
    verifier_propre(resultat, env_complet)
    lignes = [ligne.lower() for ligne in resultat.splitlines()]
    for c in diagnostiquer():
        assert any(c["libelle"].lower() in ligne and c["etat"] in ligne for ligne in lignes)
