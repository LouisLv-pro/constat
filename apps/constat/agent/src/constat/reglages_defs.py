"""Spec 62 : les seize réglages modifiables, leurs bornes et le fichier de l'utilisateur.

Ce module n'importe pas `config` (qui l'appelle à la fin de son import) : il ne lit que
l'environnement et le disque. `modeles` n'est importé qu'à l'appel, pour `MODEL`.
"""

import contextlib
import json
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

NOM_FICHIER = "reglages.json"
NIVEAUX = ("", "low", "medium", "high", "xhigh", "max")


@dataclass(frozen=True)
class Def:
    nom: str
    libelle: str
    defaut: str | int | float
    type: str  # `liste`, `entier`, `nombre` ou `texte`
    min: float | None = None  # borne d'un nombre, longueur minimale d'un texte
    max: float | None = None


# Les défauts répètent ceux de `config.py` (un test les fige).
DEFS: tuple[Def, ...] = (
    Def("MODEL", "Modèle par défaut", "openrouter:anthropic/claude-sonnet-5.5", "liste"),
    Def("NIVEAU_RAISONNEMENT", "Réflexion par défaut", "", "liste"),
    Def("MODELE_DECISION", "Modèle de décision", "jev-1.13.0", "texte", 1, 100),
    Def(
        "BUDGET_TOKENS_PAR_FIL",
        "Budget de tokens par fil",
        3_000_000,
        "entier",
        10_000,
        50_000_000,
    ),
    Def("BUDGET_COUT_PAR_FIL", "Budget de coût par fil (dollars)", 5.0, "nombre", 0.1, 1000),
    Def("MAX_APPELS_MODELE_PAR_TOUR", "Appels du modèle par tour (maximum)", 30, "entier", 1, 200),
    Def("MAX_APPELS_OUTILS_PAR_TOUR", "Appels d'outils par tour (maximum)", 60, "entier", 1, 400),
    Def(
        "MAX_TOKENS_SORTIE", "Tokens de sortie par appel (maximum)", 32_000, "entier", 1000, 384_000
    ),
    Def(
        "MAX_TOKENS_ASSISTANT",
        "Tokens de sortie d'un assistant (maximum)",
        8000,
        "entier",
        500,
        64_000,
    ),
    Def("DELAI_REQUETE_S", "Délai d'une requête (secondes)", 10, "entier", 1, 300),
    Def("MAX_SOURCE_MO", "Taille maximale d'une source (Mo)", 20, "entier", 1, 500),
    Def("MAX_MARQUE_KO", "Taille maximale de la marque (Ko)", 512, "entier", 16, 4096),
    Def("MAX_LOGO_KO", "Taille maximale du logo (Ko)", 1024, "entier", 16, 8192),
    Def(
        "MAX_MEMOIRE_CARACTERES",
        "Taille maximale de la mémoire (caractères)",
        4000,
        "entier",
        500,
        20_000,
    ),
    Def("SEUIL_HORS_SUJET", "Seuil hors sujet (Jev)", 0.15, "nombre", 0, 1),
    Def(
        "SEUIL_CONFIANCE_POLARITE",
        "Seuil de confiance de la polarité (Jev)",
        0.6,
        "nombre",
        0,
        1,
    ),
)
PAR_NOM: dict[str, Def] = {d.nom: d for d in DEFS}


def fixe_par_l_environnement(nom: str) -> bool:
    """Vrai si `CONSTAT_<NOM>` est posée et non vide (sa valeur n'est pas lue ici)."""
    return bool(os.environ.get(f"CONSTAT_{nom}", "").strip())


def _borne(x: float) -> str:
    return str(int(x)) if float(x).is_integer() else str(x)


def erreur(
    nom: str, valeur: Any, dossier: Path | None = None, *, non_connectes: bool = False
) -> str | None:
    """Le refus (libellé, nom et borne franchie) ou `None`. Aucune conversion : `"5"`, `True`
    et `1.5` ne sont pas des entiers. `non_connectes` (spec 94) : `MODEL` est accepté même si
    son fournisseur n'est pas connecté."""
    d = PAR_NOM[nom]
    pref = f"{d.libelle} ({nom})"
    if d.type in ("entier", "nombre"):
        if d.type == "entier":
            ok_type = type(valeur) is int
            attendu = "un entier"
        else:
            ok_type = type(valeur) in (int, float)
            attendu = "un nombre"
        if not ok_type:
            return f"{pref} : {attendu} est attendu."
        assert d.min is not None and d.max is not None
        if not d.min <= valeur <= d.max:
            return f"{pref} : doit être compris entre {_borne(d.min)} et {_borne(d.max)}."
        return None
    if d.type == "texte":
        assert d.min is not None and d.max is not None
        if not isinstance(valeur, str):
            return f"{pref} : un texte est attendu."
        if not d.min <= len(valeur) <= d.max:
            return (
                f"{pref} : doit faire entre {_borne(d.min)} et {_borne(d.max)} caractères, "
                "sans blanc."
            )
        if any(c.isspace() for c in valeur):
            return f"{pref} : ne doit contenir aucun blanc."
        return None
    if nom == "NIVEAU_RAISONNEMENT":
        if not isinstance(valeur, str) or valeur not in NIVEAUX:
            return f"{pref} : « Auto » ou l'un des niveaux {', '.join(NIVEAUX[1:])}."
        return None
    from constat import modeles  # import différé : `modeles` lit `config`
    from constat.projets import ErreurProjet

    try:
        modeles.controler(valeur, non_connectes=non_connectes)
    except ErreurProjet as exception:
        return f"{pref} : {exception}"
    return None


def lire_brut(dossier: Path) -> dict[str, Any] | None:
    """Le contenu du fichier : `{}` s'il n'existe pas, `None` s'il est illisible (JSON cassé,
    octets invalides, vide, pas un objet)."""
    try:
        texte = (Path(dossier) / NOM_FICHIER).read_text(encoding="utf-8")
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        return None
    try:
        contenu = json.loads(texte)
    except ValueError:
        return None
    return contenu if isinstance(contenu, dict) else None


def sauvegarder_illisible(dossier: Path) -> None:
    """Copie le fichier existant dans `reglages.json.illisible` (remplace la copie précédente)."""
    source = Path(dossier) / NOM_FICHIER
    if source.exists():
        (Path(dossier) / f"{NOM_FICHIER}.illisible").write_bytes(source.read_bytes())


def charger(dossier: Path) -> tuple[dict[str, Any], list[dict[str, str]]]:
    """Au démarrage : les valeurs du fichier à appliquer, et ce qui est ignoré (sans chemin).
    Ne lève jamais. Un réglage fixé par l'environnement garde sa valeur, sans bruit."""
    brut = lire_brut(dossier)
    if brut is None:
        return {}, [{"nom": NOM_FICHIER, "raison": "fichier illisible, ignoré en entier"}]
    valeurs: dict[str, Any] = {}
    ignores: list[dict[str, str]] = []
    for nom, valeur in brut.items():
        if nom not in PAR_NOM:
            ignores.append({"nom": nom, "raison": "réglage inconnu"})
            continue
        if fixe_par_l_environnement(nom):
            continue
        try:
            # Spec 94 : `config` s'importe avant que les clés du trousseau soient posées
            # (`cles.charger`) ; la connexion du fournisseur se juge à l'usage, pas ici.
            refus = erreur(nom, valeur, dossier, non_connectes=True)
        except Exception:
            refus = "valeur non vérifiable"
        if refus is None:
            valeurs[nom] = valeur
        else:
            ignores.append({"nom": nom, "raison": refus})
    return valeurs, ignores


def ecrire(dossier: Path, contenu: dict[str, Any]) -> None:
    """Écriture atomique : fichier temporaire dans le même dossier, puis `os.replace`."""
    dossier = Path(dossier)
    dossier.mkdir(parents=True, exist_ok=True)
    fd, temporaire = tempfile.mkstemp(dir=dossier, prefix=".reglages-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(contenu, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
        Path(temporaire).replace(dossier / NOM_FICHIER)  # `os.replace`, atomique
    except BaseException:
        with contextlib.suppress(OSError):
            Path(temporaire).unlink()
        raise
