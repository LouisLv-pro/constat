"""Diagnostic du poste (spec 45) : cinq contrôles calculés par le code, sans réseau ni modèle.

Aucune valeur de clé n'est lue (seule la présence l'est, dans `os.environ`, jamais dans un
`.env`), et aucun chemin du disque n'apparaît dans une réponse : les messages disent « le
dossier des données ». Un contrôle est `{id, libelle, etat, detail, remede, requis}`.
"""

import importlib.metadata
import os
import platform
import re
from pathlib import Path
from typing import Any

from constat import config, reglages

OK, ATTENTION, ERREUR = "ok", "attention", "erreur"
# Variable de la clé, selon le fournisseur de `config.MODEL` (`<fournisseur>:<modèle>`).
CLES_FOURNISSEUR = {
    "openrouter": "OPENROUTER_API_KEY",
    "deepseek": "DEEPSEEK_API_KEY",
    "anthropic": "ANTHROPIC_API_KEY",  # décision 0017
}
# Spec 94 : rien de choisi et rien d'utilisable, `(détail, remède)` par état.
SANS_MODELE = {
    "a_choisir": (
        "Aucun modèle par défaut choisi.",
        "Choisis-le dans Paramètres, Général.",
    ),
    "aucun_fournisseur": (
        "Aucune clé de modèle.",
        "Ajoute un fournisseur dans Paramètres, Fournisseurs. Tu peux déposer et documenter "
        "sans elle.",
    ),
    "aucun_modele": (
        "Clé présente, mais aucun modèle actif.",
        "Active un modèle dans Paramètres, Fournisseurs.",
    ),
}
# Le verrou de configuration de DuckDB (spec 22) est vérifié à partir de cette version.
DUCKDB_MAJEURE_MIN = 2
SYSTEMES = {"Darwin": "macOS"}


def _controle(
    id_: str, libelle: str, etat: str, detail: str, remede: str, requis: bool
) -> dict[str, Any]:
    return {
        "id": id_,
        "libelle": libelle,
        "etat": etat,
        "detail": detail,
        "remede": remede,
        "requis": requis,
    }


def _posee(variable: str) -> bool:
    """Vrai si la variable existe et n'est pas vide : sa valeur n'est jamais recopiée."""
    return bool(os.environ.get(variable, "").strip())


def _numeros(version: str) -> tuple[int, ...]:
    trouvee = re.search(r"\d+(?:\.\d+)*", version)
    return tuple(int(n) for n in trouvee.group(0).split(".")) if trouvee else ()


def _donnees() -> dict[str, Any]:
    """Le diagnostic ne crée rien : un dossier absent est `ok` si le plus proche parent existant
    accepte l'écriture (le premier projet le créera)."""
    libelle = "Dossier des données"
    remede = (
        "Vérifie que le dossier des données existe et que tu peux y écrire, "
        "ou choisis-en un autre avec CONSTAT_DATA_DIR."
    )
    dossier = Path(config.DATA_DIR).absolute()
    present = dossier.exists()
    base = dossier if present else next((p for p in dossier.parents if p.exists()), dossier)
    if not base.is_dir() or not os.access(base, os.W_OK | os.X_OK):
        return _controle(
            "donnees", libelle, ERREUR, "Le dossier des données n'est pas utilisable.", remede, True
        )
    detail = (
        "Le dossier existe et accepte l'écriture."
        if present
        else "Le dossier sera créé au premier projet."
    )
    return _controle("donnees", libelle, OK, detail, "", True)


def _cle_modele() -> dict[str, Any]:
    """Suit l'état du modèle par défaut (spec 94) : tant que rien n'est choisi, la valeur de repli
    du code ne fait réclamer aucune clé précise."""
    libelle = "Clé de modèle"
    from constat import fournisseurs, modeles  # imports tardifs : ils chargent `connexions`

    defaut = modeles.etat_du_defaut(Path(config.DATA_DIR))
    if not modeles.defaut_choisi():
        if defaut["etat"] == "a_choisir" and modeles.acceptable(config.MODEL):
            return _controle("cle_modele", libelle, OK, "Clé présente.", "", False)
        detail, remede = SANS_MODELE[defaut["etat"]]
        return _controle("cle_modele", libelle, ATTENTION, detail, remede, False)
    fournisseur = config.MODEL.partition(":")[0].lower()
    # Spec 72 : un préréglage porte sa variable dans le registre ; un local n'en a pas.
    entree = fournisseurs.REGISTRE.get(fournisseur)
    if entree is not None and entree["sorte"] == "prereglage" and not entree["variable_cle"]:
        return _controle("cle_modele", libelle, OK, "Fournisseur local, sans clé.", "", False)
    variable = CLES_FOURNISSEUR.get(fournisseur) or (entree or {}).get("variable_cle")
    if variable is None:
        # Fournisseur personnalisé (spec 72) ou connexion de `connexions.json` (spec 34).
        connexion = fournisseurs.connexion(Path(config.DATA_DIR), fournisseur)
        if connexion is None:
            return _controle(
                "cle_modele",
                libelle,
                ATTENTION,
                "Le fournisseur du modèle est inconnu du diagnostic.",
                "Vérifie la clé de ton fournisseur dans Paramètres, Fournisseurs.",
                False,
            )
        variable = connexion["variable_cle"]
        if variable is None:
            return _controle("cle_modele", libelle, OK, "Fournisseur sans clé.", "", False)
    if _posee(variable):
        return _controle("cle_modele", libelle, OK, "Clé présente.", "", False)
    # La clé d'une connexion de `connexions.json` ne se saisit pas dans l'app.
    saisie = variable in fournisseurs.noms_cles(Path(config.DATA_DIR))
    lieu = "Paramètres, Fournisseurs" if saisie else "l'environnement de l'agent"
    return _controle(
        "cle_modele",
        libelle,
        ATTENTION,
        "Clé manquante pour le modèle par défaut.",
        # Spec 72 : la clé se pose dans l'app (trousseau), le `.env` reste possible.
        f"Ajoute {variable} dans {lieu}, ou choisis le modèle d'un fournisseur déjà branché. "
        "Tu peux déposer et documenter sans elle.",
        False,
    )


def _jev() -> dict[str, Any]:
    libelle = "Jev"
    if not _posee("TYPESAFE_API_KEY"):
        return _controle(
            "jev",
            libelle,
            ATTENTION,
            "Clé manquante : les décisions typées sont sautées.",
            "Ajoute la clé TypeSafe dans Paramètres, Fournisseurs, pour les activer (facultatif).",
            False,
        )
    if not config.DECISIONS_ACTIVES:
        return _controle(
            "jev",
            libelle,
            ATTENTION,
            "Clé présente, mais les décisions sont coupées.",
            "Retire CONSTAT_DECISIONS_ACTIVES=0 pour les réactiver (facultatif).",
            False,
        )
    return _controle("jev", libelle, OK, "Clé présente, décisions actives.", "", False)


def _traces() -> dict[str, Any]:
    """Seul contrôle à porter un champ de plus : `tracage_langsmith`, lu par Confidentialité.
    Spec 108 : ce que LangSmith a répondu aux derniers envois, lu en mémoire."""
    from constat import connexions, envoi_traces  # imports tardifs, comme dans `_cle_modele`

    if _posee("LANGSMITH_API_KEY"):
        envoi_traces.attendre_le_demarrage()
        langsmith = envoi_traces.etat()
        if langsmith["reponse"] == envoi_traces.REFUSEE:
            region = (
                "LANGSMITH_ENDPOINT dans l'environnement"
                if langsmith["source"] == "environnement"
                else "la région du compte dans Paramètres, Services"
            )
            controle = _controle(
                "traces",
                "Traces",
                ATTENTION,
                "LangSmith refuse la clé : aucune trace n'arrive.",
                f"Vérifie {region}, puis la clé (facultatif).",
                False,
            )
        else:
            acceptee = langsmith["reponse"] == envoi_traces.ACCEPTEE
            detail = "Clé acceptée par LangSmith." if acceptee else "Clé présente."
            controle = _controle("traces", "Traces", OK, detail, "", False)
    else:
        controle = _controle(
            "traces",
            "Traces",
            ATTENTION,
            "Pas de clé LangSmith : les traces ne sont pas envoyées.",
            "Ajoute la clé LangSmith dans Paramètres, Fournisseurs, pour les suivre (facultatif).",
            False,
        )
    return {**controle, "tracage_langsmith": connexions.tracage_actif()}


def _duckdb() -> dict[str, Any]:
    libelle = "DuckDB"
    try:
        version = importlib.metadata.version("duckdb")
    except importlib.metadata.PackageNotFoundError:
        version = ""
    numeros = _numeros(version)
    if numeros and numeros[0] == DUCKDB_MAJEURE_MIN:
        return _controle("duckdb", libelle, OK, f"Version {version}.", "", True)
    if numeros and numeros[0] > DUCKDB_MAJEURE_MIN:
        return _controle(
            "duckdb",
            libelle,
            ATTENTION,
            f"Version {version} : le verrou des requêtes n'y est pas vérifié.",
            f"Reste sur la version {DUCKDB_MAJEURE_MIN}.x de DuckDB (uv sync) en cas de doute.",
            True,
        )
    return _controle(
        "duckdb",
        libelle,
        ERREUR,
        f"Version {version or 'inconnue'} : le verrou des requêtes n'est vérifié "
        f"qu'à partir de la {DUCKDB_MAJEURE_MIN}.0.",
        f"Mets DuckDB à jour (version {DUCKDB_MAJEURE_MIN}.0 ou plus récente) avec uv sync.",
        True,
    )


def diagnostiquer() -> list[dict[str, Any]]:
    """Les cinq contrôles, dans l'ordre de la spec (spec 55 : sans kit-charts ni Chrome). Ne
    lève pas."""
    return [_donnees(), _cle_modele(), _jev(), _traces(), _duckdb()]


def texte(controles: list[dict[str, Any]]) -> str:
    """Texte court à coller dans un rapport de bogue : versions, système, état de chaque contrôle.
    Ni chemin, ni clé, ni nom de projet : il ne lit que les contrôles et les versions."""
    systeme = SYSTEMES.get(platform.system(), platform.system())
    # Sur macOS, `release()` donne la version du noyau Darwin, pas celle de macOS.
    version = (platform.mac_ver()[0] if platform.system() == "Darwin" else "") or platform.release()
    lignes = [
        f"constat {reglages.version_paquet('constat-agent')}",
        f"Système : {systeme} {version} ({platform.machine()})",
    ]
    for c in controles:
        lignes.append(f"{c['libelle']} : {c['etat']}. {c['detail']}".strip())
    return "\n".join(lignes)[:2000]
