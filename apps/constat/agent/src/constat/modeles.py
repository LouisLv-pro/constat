"""Modèles et coût (spec 33) : manifeste, gardes, choix du modèle, usage, journal, clés.

- Manifeste : `constat/modeles.json` (livré, validé au chargement : une entrée invalide lève avec
  son nom) et `$CONSTAT_DATA_DIR/modeles.json` (fichier de l'utilisateur, même forme ; une entrée
  de même `id` remplace celle du harnais, une autre s'ajoute ; illisible ou invalide, il est
  ignoré en bloc et `lister` le dit).
- Capacités : le profil que LangChain installe avec chaque paquet d'intégration
  (`langchain_<fournisseur>/data/_profiles.py`, lu sans créer de modèle). Aucun profil : modèle
  accepté, « capacités inconnues ».
- Choix : agent de l'utilisateur, fil, projet, défaut (`retenu`). Aucune création de modèle ici,
  sauf `tester_cle` (un appel minuscule, au clic).
- Usage d'un appel : quatre cases et un coût `rapporte`, `estime` ou `inconnu` ; journal
  `$CONSTAT_DATA_DIR/usage.jsonl`, une ligne par appel, sans aucun contenu.

`config` charge ce module à son import (liste des modèles permis) : les modules de `constat` sont
donc importés ici à l'appel, jamais en tête.
"""

import contextlib
import functools
import importlib
import json
import logging
import math
import os
import re
from collections.abc import Callable
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, TypeGuard

import langsmith
from langchain.chat_models import init_chat_model
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage

_journal = logging.getLogger(__name__)

CHEMIN_LIVRE = Path(__file__).with_name("modeles.json")
# Spec 82 : fiches relevées des modèles directs (prix, fenêtre, sortie, niveaux).
CHEMIN_FICHES = CHEMIN_LIVRE.with_name("fiches_modeles.json")
NOM_FICHIER = "modeles.json"
JOURNAL = "usage.jsonl"
JOURNAL_ANCIEN = "usage.1.jsonl"
STATUTS = ("courant", "ancien")
CACHES = ("explicite", "automatique", "aucun")
CHAMPS_PRIX = ("entree", "cache_lu", "sortie")
CASES = ("entree", "cache_lu", "cache_ecrit", "sortie")
# Écriture de cache rangée par durée de vie dans `input_token_details` (`langchain-anthropic`).
ECRITURES_PAR_DUREE = ("ephemeral_5m_input_tokens", "ephemeral_1h_input_tokens")
SURCOUT_ECRITURE_ANTHROPIC = 1.25
RE_ID = re.compile(r"[a-z][a-z0-9_-]*:\S{1,200}")
RE_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
RE_FOURNISSEUR = re.compile(r"[a-z][a-z0-9_]*")
RE_NIVEAU = re.compile(r"[a-z]{1,20}")
MAX_NOM = 80
PAR_MILLION = 1_000_000

# Réponse fixe d'un tour dont le modèle choisi est refusé : elle ne répète pas l'`id` reçu.
MODELE_INDISPONIBLE = (
    "Le modèle choisi n'est pas disponible. Choisis-en un autre dans les Paramètres, "
    "ou garde celui par défaut."
)

# Spec 61 : les cinq niveaux de réflexion que l'interface peut poser sur une conversation.
NIVEAUX_REFLEXION = ("low", "medium", "high", "xhigh", "max")
NIVEAU_REFUSE = (
    "Le niveau de réflexion choisi n'existe pas. Choisis-en un autre, ou laisse « Auto »."
)

# `tester_cle` : un message minuscule, une sortie d'un token, des réponses fixes par classe
# d'échec (le message d'un fournisseur peut répéter la clé, même coupée : il n'est jamais repris).
MESSAGE_TEST = "Réponds ok."
CIBLE_REFUSEE = "Cible refusée : seules les clés attendues par le harnais se testent."
NON_TESTEE = "Cette clé ne sert pas à un modèle : elle ne se teste pas ici."
CLE_ABSENTE = "Clé absente de l'environnement du serveur."
SANS_MODELE = "Aucun modèle de ce fournisseur dans modeles.json : rien à appeler."
CLE_PRETE = "Clé acceptée par le fournisseur."
CONNEXION_PRETE = "Connexion joignable : le modèle a répondu."
MESSAGES_ECHEC = {
    "cle_refusee": "Clé refusée par le fournisseur.",
    "cle_absente": CLE_ABSENTE,
    "quota": "Quota atteint chez le fournisseur : la clé répond, réessaie plus tard.",
    "reseau": "Fournisseur injoignable : vérifie la connexion, puis réessaie.",
    "fournisseur": "Le fournisseur est en panne : réessaie plus tard.",
    "validation": "Le fournisseur a refusé l'appel de test (requête invalide).",
}
ECHEC_INCONNU = "Le test n'a pas abouti : erreur inattendue du fournisseur."
# État d'une clé, en mémoire du serveur seulement (jamais sur disque).
_ETAT_CLES: dict[str, dict[str, Any]] = {}
# Spec 72 : classe d'erreur du dernier test (`None` s'il a réussi), à part pour ne pas changer
# la sortie de `tester_cle`.
_CLASSES_TEST: dict[str, str | None] = {}


def _config() -> Any:
    from constat import config  # import différé : `config` importe ce module

    return config


# --- Fiches des modèles directs (spec 82) -------------------------------------------------------


@functools.cache
def fiches() -> tuple[str | None, dict[str, dict[str, Any]]]:
    """`(date de relevé AAAA-MM-JJ, fiches par id)` du fichier livré `fiches_modeles.json`.
    Absent ou illisible : `(None, {})`, sans exception."""
    try:
        brut = json.loads(CHEMIN_FICHES.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        return None, {}
    if not isinstance(brut, dict):
        return None, {}
    date_ = None
    for cle in ("releve", *brut):
        valeur = brut.get(cle)
        if isinstance(valeur, str) and RE_DATE.match(valeur):
            try:
                date_ = date.fromisoformat(valeur[:10]).isoformat()
            except ValueError:
                continue
            break
    liste = brut.get("modeles")
    if not isinstance(liste, list):
        return None, {}
    par_id = {f["id"]: f for f in liste if isinstance(f, dict) and isinstance(f.get("id"), str)}
    return date_, par_id


def date_releve() -> str | None:
    """La date de relevé des fiches (`AAAA-MM-JJ`), `None` si le fichier manque ou est illisible."""
    return fiches()[0]


def fiche(id_: object) -> dict[str, Any] | None:
    """La fiche relevée du modèle `id_`, `None` s'il n'en a pas."""
    if not isinstance(id_, str):
        return None
    return fiches()[1].get(id_)


# --- Manifeste ----------------------------------------------------------------------------------


def _nombre(valeur: object) -> TypeGuard[int | float]:
    """Un nombre fini, positif ou nul (pas un booléen)."""
    return (
        isinstance(valeur, int | float)
        and not isinstance(valeur, bool)
        and math.isfinite(valeur)
        and valeur >= 0
    )


def _une_ligne(texte: object, limite: int = MAX_NOM) -> str:
    return " ".join(str(texte).split())[:limite]


def _entree(brute: object, rang: int) -> dict[str, Any]:
    if not isinstance(brute, dict):
        raise ValueError(f"Entrée n° {rang} de modeles.json : un objet est attendu.")
    nom, id_ = brute.get("nom"), brute.get("id")
    if isinstance(nom, str) and nom.strip():
        libelle = _une_ligne(nom)
    else:
        libelle = _une_ligne(id_) if isinstance(id_, str) else f"n° {rang}"

    def refus(raison: str) -> ValueError:
        return ValueError(f"Entrée « {libelle} » de modeles.json : {raison}.")

    if not isinstance(id_, str) or not RE_ID.fullmatch(id_):
        raise refus("`id` manquant ou invalide (attendu : fournisseur:modèle)")
    if not isinstance(nom, str) or not nom.strip():
        raise refus("`nom` manquant")
    statut, cache = brute.get("statut"), brute.get("cache")
    if statut not in STATUTS:
        raise refus(f"`statut` inconnu (valeurs : {', '.join(STATUTS)})")
    if cache not in CACHES:
        raise refus(f"`cache` inconnu (valeurs : {', '.join(CACHES)})")
    # Spec 58 : le modèle accepte le réglage de liaison de la réflexion (`drop_block`).
    liee = brute.get("reflexion_liee", False)
    if not isinstance(liee, bool):
        raise refus("`reflexion_liee` : vrai ou faux attendu")
    entree: dict[str, Any] = {
        "id": id_,
        "nom": _une_ligne(nom),
        "statut": statut,
        "cache": cache,
        "reflexion_liee": liee,
    }
    # Spec 60 : modèle activé ou désactivé depuis le catalogue ; niveaux de réflexion du
    # fournisseur ; choix d'outil refusé (Claude) ; d'où vient l'entrée.
    actif = brute.get("actif", True)
    if not isinstance(actif, bool):
        raise refus("`actif` : vrai ou faux attendu")
    if not actif:  # absent = actif : le manifeste livré garde sa forme
        entree["actif"] = False
    if "choix_outil" in brute:
        if not isinstance(brute["choix_outil"], bool):
            raise refus("`choix_outil` : vrai ou faux attendu")
        entree["choix_outil"] = brute["choix_outil"]
    niveaux = brute.get("niveaux_reflexion")
    if niveaux is not None:
        if not isinstance(niveaux, list) or not all(
            isinstance(n, str) and RE_NIVEAU.fullmatch(n) for n in niveaux
        ):
            raise refus("`niveaux_reflexion` : une liste de niveaux (low, medium…) attendue")
        entree["niveaux_reflexion"] = list(niveaux)
    defaut = brute.get("reflexion_defaut")
    if defaut is not None:
        if not isinstance(defaut, str) or not RE_NIVEAU.fullmatch(defaut):
            raise refus("`reflexion_defaut` : un niveau (low, medium…) attendu")
        entree["reflexion_defaut"] = defaut
    # Spec 82 : fenêtre et sortie maximale déclarées (entiers positifs) ; elles passent avant la
    # fiche relevée et le profil.
    for cle in ("contexte", "sortie_max"):
        valeur = brute.get(cle)
        if valeur is not None:
            if isinstance(valeur, bool) or not isinstance(valeur, int) or valeur <= 0:
                raise refus(f"`{cle}` : un nombre entier de tokens, positif, attendu")
            entree[cle] = valeur
    origine = brute.get("origine")
    if origine is not None:
        if not isinstance(origine, str) or not origine.strip():
            raise refus("`origine` : un texte attendu")
        entree["origine"] = _une_ligne(origine, 40)
    prix = brute.get("prix")
    if prix is not None:
        if (
            not isinstance(prix, dict)
            or set(prix) - set(CHAMPS_PRIX)
            or "entree" not in prix
            or "sortie" not in prix
        ):
            raise refus("`prix` : `entree` et `sortie` attendus, `cache_lu` facultatif")
        if not all(_nombre(v) for v in prix.values()):
            raise refus("`prix` : des nombres positifs ou nuls, en dollars par million de tokens")
        entree["prix"] = {k: float(prix[k]) for k in CHAMPS_PRIX if k in prix}
    return entree


def valider(entrees: object) -> list[dict[str, Any]]:
    """Les entrées validées, dans l'ordre ; la première invalide lève `ValueError` avec son nom.
    Les champs inconnus d'une entrée sont écartés."""
    if not isinstance(entrees, list):
        raise ValueError("modeles.json : une liste d'entrées est attendue.")
    valides: list[dict[str, Any]] = []
    vus: set[str] = set()
    for rang, brute in enumerate(entrees, start=1):
        entree = _entree(brute, rang)
        if entree["id"] in vus:
            raise ValueError(f"Entrée « {entree['nom']} » de modeles.json : `id` en double.")
        vus.add(entree["id"])
        valides.append(entree)
    return valides


def _livre() -> list[dict[str, Any]]:
    """Le manifeste livré, validé à chaque lecture (petit fichier) : invalide, il lève."""
    return valider(json.loads(CHEMIN_LIVRE.read_text(encoding="utf-8")))


def livrees() -> list[dict[str, Any]]:
    """Les entrées du manifeste livré (spec 60 : leurs prix servent au catalogue d'Anthropic)."""
    return _livre()


def fichier(dossier: Path | None = None) -> tuple[list[dict[str, Any]], str]:
    """`(entrées, état du fichier de l'utilisateur)` : `absent`, `lu` ou `illisible`. Un fichier
    illisible ou dont une entrée est invalide est ignoré en bloc (pas de demi-lecture)."""
    livres = _livre()
    chemin = Path(dossier if dossier is not None else _config().DATA_DIR) / NOM_FICHIER
    if not chemin.is_file():
        return livres, "absent"
    try:
        utilisateur = valider(json.loads(chemin.read_text(encoding="utf-8")))
    except (OSError, ValueError, RecursionError):
        return livres, "illisible"
    par_id = {e["id"]: e for e in livres}
    for entree in utilisateur:
        par_id[entree["id"]] = entree
    return list(par_id.values()), "lu"


def _entree_du_defaut(id_: object) -> dict[str, Any] | None:
    """Spec 82 : le modèle par défaut (`config.MODEL`), absent du manifeste mais connu d'une
    fiche, y entre. Prix, niveaux, fenêtre et sortie ne sont pas recopiés : `capacites`,
    `lister` et `cout_estime` les lisent dans la fiche."""
    f = fiche(id_)
    if f is None or not isinstance(id_, str):
        return None
    claude = id_.startswith("anthropic:")
    entree: dict[str, Any] = {
        "id": id_,
        "nom": _une_ligne(f.get("nom") or id_),
        "statut": "courant",
        "cache": "explicite" if claude else "automatique",
        "reflexion_liee": claude,
        "origine": "fiche",
    }
    if claude:  # comme une activation depuis le catalogue (`catalogue._entree_activee`)
        entree["choix_outil"] = False
    return entree


def manifeste(dossier: Path | None = None) -> tuple[list[dict[str, Any]], str]:
    """Le manifeste de `fichier()` et, après lui, les modèles des connexions (spec 34) : sans
    prix, sans cache. L'état rendu reste celui de `modeles.json`. Spec 82 : puis le modèle par
    défaut, s'il n'y est pas et qu'une fiche le connaît (`_entree_du_defaut`)."""
    from constat import connexions

    entrees, etat = fichier(dossier)
    connus = {e["id"] for e in entrees}
    racine = dossier if dossier is not None else _config().DATA_DIR
    complet = [
        *entrees,
        *(e for e in connexions.entrees_du_manifeste(racine) if e["id"] not in connus),
    ]
    defaut = _config().MODEL
    if defaut not in {e["id"] for e in complet}:
        du_defaut = _entree_du_defaut(defaut)
        if du_defaut is not None:
            complet.append(du_defaut)
    return complet, etat


def entree_du_manifeste(id_: object, dossier: Path | None = None) -> dict[str, Any] | None:
    if not isinstance(id_, str):
        return None
    try:
        entrees, _ = manifeste(dossier)
    except (OSError, ValueError):
        return None
    return next((e for e in entrees if e["id"] == id_), None)


# --- Profil et gardes ---------------------------------------------------------------------------


def profil(id_: object) -> dict[str, Any] | None:
    """Le profil que le paquet d'intégration du fournisseur installe pour ce modèle
    (`model.profile` d'un modèle créé), lu sans créer de modèle ; `None` s'il n'y en a pas."""
    if not isinstance(id_, str):
        return None
    from constat import connexions

    # Spec 34 : un modèle de connexion n'a pas de profil installé, sa déclaration en tient lieu.
    declare = connexions.profil_declare(_config().DATA_DIR, id_)
    if declare is not None:
        return declare
    fournisseur, _, nom = id_.partition(":")
    if not nom or not RE_FOURNISSEUR.fullmatch(fournisseur):
        return None
    try:
        registre = importlib.import_module(f"langchain_{fournisseur}.data._profiles")._PROFILES
    except (ImportError, AttributeError):
        return None
    trouve = registre.get(nom) if isinstance(registre, dict) else None
    return dict(trouve) if isinstance(trouve, dict) else None


def _chiffre_positif(valeur: object) -> int | None:
    """Un entier strictement positif (pas un booléen), sinon `None`."""
    return (
        valeur if isinstance(valeur, int) and not isinstance(valeur, bool) and valeur > 0 else None
    )


def plafond_sortie(reglage: int, fenetre: object, sortie_max: object) -> int:
    """Spec 81 : le plus petit de `reglage`, de la sortie maximale du modèle et de la moitié de sa
    fenêtre, quand elles sont connues. Une valeur inconnue (absente, booléen, non entier
    positif) ne borne pas."""
    plafond = reglage
    connue_sortie = _chiffre_positif(sortie_max)
    if connue_sortie is not None:
        plafond = min(plafond, connue_sortie)
    connue_fenetre = _chiffre_positif(fenetre)
    if connue_fenetre is not None:
        plafond = min(plafond, connue_fenetre // 2)
    return plafond


def plafond_sortie_du_modele(id_: object, reglage: int) -> int:
    """Spec 81 : `plafond_sortie` du modèle `id_` : sa fenêtre et sa sortie maximale lues par
    `capacites` (spec 82 : entrée du manifeste, puis fiche relevée, puis profil)."""
    c = capacites(id_)
    return plafond_sortie(reglage, c["fenetre"], c["sortie_max"])


def est_actif(entree: dict[str, Any]) -> bool:
    """Spec 60 : `courant` et pas désactivé (`actif: false`) : l'entrée peut être permise."""
    return entree["statut"] == "courant" and entree.get("actif", True) is not False


def permis_fixes() -> bool:
    """Vrai si la liste des modèles permis est imposée : variable `CONSTAT_MODELES_PERMIS` posée,
    ou `config.MODELES_PERMIS` remplacée par un autre objet que celui de l'import."""
    config = _config()
    return bool(config.MODELES_PERMIS_FIXES) or (
        config.MODELES_PERMIS is not config._MODELES_PERMIS_IMPORT
    )


def permis(dossier: Path | None = None, *, non_connectes: bool = False) -> list[str]:
    """Spec 60 : les modèles permis, relus à chaque contrôle (activer ou désactiver n'attend
    pas un redémarrage). Liste fixée (`permis_fixes`) : celle de `config`. Sinon, les `id`
    courants et actifs du manifeste (livré, fichier de l'utilisateur, connexions).
    `non_connectes` (spec 94) : garde aussi ceux d'un fournisseur non connecté."""
    from constat import fournisseurs

    config = _config()
    # Spec 72 : un modèle d'un fournisseur non connecté n'est jamais permis, liste fixée comprise.
    connectes = set() if non_connectes else fournisseurs.ids_connectes(dossier)

    def connecte(id_: str) -> bool:
        return non_connectes or id_.partition(":")[0] in connectes

    if permis_fixes():
        return [m for m in config.MODELES_PERMIS if connecte(m)]
    try:
        entrees, _ = manifeste(dossier)
    except (OSError, ValueError):
        return [m for m in config.MODELES_PERMIS if connecte(m)]
    return [e["id"] for e in entrees if est_actif(e) and connecte(e["id"])]


def _niveaux_declares(
    id_: object, entree: dict[str, Any], f: dict[str, Any], p: dict[str, Any]
) -> object:
    """Spec 82 : les niveaux de l'entrée du manifeste, même vides (l'utilisateur l'emporte), puis
    ceux de la fiche, même vides, puis ceux du profil. Seule exception : la liste vide qu'une
    activation depuis le catalogue (`origine: "catalogue"`) a écrite avant les fiches cède à la
    fiche, sauf chez Anthropic, dont les niveaux viennent de son API et font foi même vides."""
    declares = entree.get("niveaux_reflexion")
    vide_d_activation = (
        declares == []
        and entree.get("origine") == "catalogue"
        and not str(id_).startswith("anthropic:")
    )
    if declares is not None and not (vide_d_activation and "niveaux_reflexion" in f):
        return declares
    if "niveaux_reflexion" in f:
        return f["niveaux_reflexion"]
    return p.get("reasoning_effort_levels")


def capacites(id_: object) -> dict[str, Any]:
    """Ce que l'interface montre du profil ; tout à `None` (liste vide) sans profil. Spec 60 :
    `niveaux_reflexion` et `choix_outil` de l'entrée du manifeste passent avant le profil.
    Spec 82 : une fiche relevée passe entre l'entrée et le profil (`_niveaux_declares`).
    Fenêtre et sortie maximale : `contexte` et `sortie_max` de l'entrée, puis de la fiche,
    puis le profil."""
    p = profil(id_) or {}
    entree = entree_du_manifeste(id_) or {}
    f = fiche(id_) or {}
    niveaux = _niveaux_declares(id_, entree, f, p)
    appel_outils = f.get("outils") if f.get("outils") is not None else p.get("tool_calling")
    fenetre = next(
        (v for v in (entree.get("contexte"), f.get("contexte")) if v is not None),
        p.get("max_input_tokens"),
    )
    sortie = next(
        (v for v in (entree.get("sortie_max"), f.get("sortie_max")) if v is not None),
        p.get("max_output_tokens"),
    )
    return {
        "appel_outils": appel_outils,
        "choix_outil": entree.get("choix_outil", p.get("tool_choice")),
        "niveaux_raisonnement": [n for n in niveaux if isinstance(n, str)]
        if isinstance(niveaux, list)
        else [],
        "fenetre": fenetre,
        "sortie_max": sortie,
    }


def controler(id_: object, *, non_connectes: bool = False) -> str:
    """L'`id` s'il peut servir à la conversation ou à un agent ; sinon `ErreurProjet` avec la
    raison : hors `MODELES_PERMIS`, statut `ancien`, ou profil sans appel d'outils. Un modèle
    sans profil est accepté (capacités inconnues). `non_connectes` : voir `permis`."""
    from constat.projets import ErreurProjet

    if not isinstance(id_, str) or id_ not in permis(non_connectes=non_connectes):
        raise ErreurProjet(f"Modèle non permis : {_une_ligne(id_, 100)!r}. Voir MODELES_PERMIS.")
    entree = entree_du_manifeste(id_)
    if entree is not None and entree["statut"] == "ancien":
        raise ErreurProjet("Modèle ancien : il n'est plus proposé (statut « ancien »).")
    if (profil(id_) or {}).get("tool_calling") is False:
        raise ErreurProjet(
            "Modèle refusé : d'après son profil, il n'appelle pas d'outils, et la conversation "
            "en a besoin pour interroger les données."
        )
    return id_


def acceptable(id_: object) -> bool:
    from constat.projets import ErreurProjet

    try:
        controler(id_)
    except ErreurProjet:
        return False
    return True


def _raison_carte(carte: dict[str, Any] | None) -> str | None:
    """Spec 73 : pourquoi un fournisseur n'est pas connecté (`None` s'il l'est). Lit la carte de
    la spec 72 (`connecte`), sans seconde règle de connexion."""
    if carte is None:
        return "fournisseur retiré"
    if carte["connecte"]:
        return None
    if carte["cle_requise"] and not carte["cle"]["presente"]:
        return "clé absente"
    return "clé refusée"


def _disponibilites(racine: Path) -> tuple[Callable[[str], dict[str, Any]], list[str]]:
    """Spec 73 : par fournisseur, `{id, nom}` et la raison de l'indisponibilité ; et l'ordre
    des cartes de la rubrique Fournisseurs. Un natif ou un préréglage à clé sans clé n'a pas de
    carte : il est « clé absente », pas « fournisseur retiré »."""
    from constat import fournisseurs

    cartes = {c["id"]: c for c in fournisseurs._cartes(racine, actifs={})}

    def infos(fournisseur: str) -> dict[str, Any]:
        carte = cartes.get(fournisseur)
        registre = fournisseurs.REGISTRE.get(fournisseur)
        nom = (carte or registre or {}).get("nom") or fournisseur
        if carte is None and registre is not None and registre["variable_cle"]:
            raison: str | None = "clé absente"
        else:
            raison = _raison_carte(carte)
        return {"fournisseur": {"id": fournisseur, "nom": nom}, "raison": raison}

    return infos, list(cartes)


def defaut_choisi() -> bool:
    """Spec 94 : `config.MODEL` vient de l'utilisateur ou de l'environnement. La valeur de repli du
    code n'est un choix que si l'utilisateur l'a enregistrée."""
    from constat import reglages_defs

    config = _config()
    return (
        reglages_defs.fixe_par_l_environnement("MODEL")
        or "MODEL" in config.REGLAGES_UTILISATEUR
        or reglages_defs.PAR_NOM["MODEL"].defaut != config.MODEL
    )


def etat_du_defaut(racine: Path) -> dict[str, Any]:
    """Spec 94 : `{etat, raison, fixe}` du modèle par défaut, sans créer de modèle.

    - `pret` : choisi (réglage de l'utilisateur ou `CONSTAT_MODEL`) et utilisable ;
    - `aucun_fournisseur`, `aucun_modele` : rien ne peut répondre ;
    - `indisponible` : choisi mais inutilisable (`raison`), un autre modèle l'est ;
    - `a_choisir` : jamais choisi. La valeur de repli du code n'est pas un choix."""
    from constat import fournisseurs, reglages_defs

    config = _config()
    fixe = reglages_defs.fixe_par_l_environnement("MODEL")
    choisi = defaut_choisi()
    raison: str | None = None
    connectes = fournisseurs.ids_connectes(racine)
    # `CONSTAT_MODEL` peut nommer un modèle hors de la liste des permis : sa clé suffit.
    impose = fixe and config.MODEL.partition(":")[0] in connectes
    if choisi and (impose or acceptable(config.MODEL)):
        etat = "pret"
    elif not connectes:
        etat = "aucun_fournisseur"
    elif not any(acceptable(m) for m in permis(racine)):
        etat = "aucun_modele"
    elif choisi:
        etat = "indisponible"
        infos, _ = _disponibilites(racine)
        raison = infos(config.MODEL.partition(":")[0])["raison"] or "modèle désactivé"
    else:
        etat = "a_choisir"
    return {"etat": etat, "raison": raison, "fixe": fixe}


def lister(racine: Path) -> dict[str, Any]:
    """Rubrique « Modèles » : chaque entrée du manifeste avec son profil, le modèle par défaut,
    le niveau de raisonnement réglé, l'état du fichier de l'utilisateur et celui des clés.
    Spec 73 : chaque modèle porte `fournisseur` et `disponible` (`raison` sinon), rangés par
    fournisseur dans l'ordre des cartes ; les indisponibles restent listés."""
    from constat import connexions

    config = _config()
    entrees, etat = manifeste(racine)
    infos, ordre = _disponibilites(racine)
    modeles = []
    for entree in entrees:
        fournisseur = infos(entree["id"].partition(":")[0])
        raison = fournisseur["raison"] or (None if est_actif(entree) else "modèle désactivé")
        fiche_modele = fiche(entree["id"])
        prix_entree = entree.get("prix")
        prix = prix_entree or (fiche_modele or {}).get("prix")
        capacites_modele = capacites(entree["id"])
        # Le défaut de la fiche ne vaut que s'il fait partie des niveaux retenus pour ce modèle.
        defaut_fiche = (fiche_modele or {}).get("reflexion_defaut")
        if defaut_fiche not in capacites_modele["niveaux_raisonnement"]:
            defaut_fiche = None
        modeles.append(
            {
                **entree,
                "fournisseur": fournisseur["fournisseur"],
                "disponible": raison is None,
                "raison": raison,
                "actif": entree.get("actif", True),
                # Spec 61 ; `None` : inconnu. Spec 82 : la fiche complète l'entrée.
                "reflexion_defaut": entree.get("reflexion_defaut") or defaut_fiche,
                # Spec 34 : le sélecteur d'un projet sensible ne garde que les modèles locaux.
                "locale": connexions.modele_local(racine, entree["id"]),
                "prix": prix,
                "prix_releve": date_releve()
                if (not prix_entree and (fiche_modele or {}).get("prix"))
                else None,
                "capacites_inconnues": profil(entree["id"]) is None and fiche_modele is None,
                # Spec 82 : niveaux, fenêtre et sortie résolus comme `capacites` (entrée, fiche,
                # profil), pas la valeur brute de l'entrée (un `[]` d'activation d'avant les fiches).
                "niveaux_reflexion": capacites_modele["niveaux_raisonnement"],
                "contexte": capacites_modele["fenetre"],
                "sortie_max": capacites_modele["sortie_max"],
                "capacites": capacites_modele,
                "permis": acceptable(entree["id"]),
                "raisonnement": niveau_retenu(entree["id"], config.NIVEAU_RAISONNEMENT),
            }
        )
    # Un bloc par fournisseur : cartes d'abord (ordre de la rubrique), puis les autres dans
    # leur ordre d'apparition. Le tri est stable : l'ordre du manifeste tient dans un bloc.
    rangs = {f: i for i, f in enumerate(ordre)}
    for m in modeles:
        rangs.setdefault(m["fournisseur"]["id"], len(rangs))
    modeles.sort(key=lambda m: rangs[m["fournisseur"]["id"]])
    return {
        "modeles": modeles,
        "fichier_utilisateur": etat,
        "permis_fixes": permis_fixes(),  # spec 60 : liste imposée par l'environnement
        "defaut": config.MODEL,
        "defaut_etat": etat_du_defaut(racine),  # spec 94
        "niveau_raisonnement": config.NIVEAU_RAISONNEMENT or None,
        "budget_cout_par_fil": config.BUDGET_COUT_PAR_FIL,
        "seuil_relais_tokens": config.SEUIL_RELAIS_TOKENS,  # spec 54
        "cles": etat_des_cles(racine),
    }


# --- Choix du modèle ----------------------------------------------------------------------------


def modele_du_projet(racine: Path, projet: object) -> str | None:
    from constat.projets import ErreurProjet, lire_json, projet_existant

    if not isinstance(projet, str):
        return None
    with contextlib.suppress(ErreurProjet, OSError, ValueError, AttributeError):
        modele = lire_json(projet_existant(racine, projet) / "projet.json").get("modele")
        if isinstance(modele, str) and modele:
            return modele
    return None


def agent_de_l_utilisateur(racine: Path, projet: object, nom: object) -> dict[str, Any] | None:
    from constat import agents
    from constat.projets import ErreurProjet

    if not isinstance(nom, str) or not nom or not isinstance(projet, str):
        return None
    with contextlib.suppress(ErreurProjet, OSError, ValueError):
        return agents.lire(racine, projet, nom)
    return None


def retenu(
    racine: Path,
    projet: object,
    modele_fil: object = None,
    agent_utilisateur: object = None,
) -> dict[str, str]:
    """`{modele, origine}` : agent de l'utilisateur (s'il porte un modèle), fil, projet, défaut
    (`config.MODEL`). La permission se contrôle à part (`controler`)."""
    agent = agent_de_l_utilisateur(racine, projet, agent_utilisateur)
    if agent is not None and agent.get("modele"):
        return {"modele": agent["modele"], "origine": "agent"}
    if isinstance(modele_fil, str) and modele_fil:
        return {"modele": modele_fil, "origine": "fil"}
    du_projet = modele_du_projet(racine, projet)
    if du_projet is not None:
        return {"modele": du_projet, "origine": "projet"}
    return {"modele": _config().MODEL, "origine": "defaut"}


def definir_modele_projet(racine: Path, projet: str, modele: object) -> dict[str, Any]:
    """Écrit `modele` dans `projet.json` (un `id` accepté par `controler`) ; `""` ou `None`
    l'efface. Les autres champs sont gardés ; un refus n'écrit rien."""
    from constat.projets import fiche_a_ecrire

    with fiche_a_ecrire(racine, projet) as fiche:
        if modele is None or modele == "":
            fiche.pop("modele", None)
        else:
            fiche["modele"] = controler(modele)
    return {"projet": projet, "modele": fiche.get("modele")}


# --- Niveau de raisonnement ---------------------------------------------------------------------


def niveau_valide(niveau: object) -> bool:
    """Spec 61 : `None` et `""` (« Auto ») ou l'un des cinq niveaux."""
    return niveau is None or niveau == "" or niveau in NIVEAUX_REFLEXION


def niveau_demande(agent: dict[str, Any] | None, state: Any) -> object:
    """Spec 61 : niveau demandé, par priorité : agent de l'utilisateur, conversation (état),
    harnais (`config.NIVEAU_RAISONNEMENT`). Vide : rien demandé."""
    return (
        (agent or {}).get("raisonnement")
        or state.get("raisonnement")
        or _config().NIVEAU_RAISONNEMENT
    )


def niveau_retenu(id_: object, niveau: object) -> dict[str, Any]:
    """`{niveau, ignore}` : le niveau s'il figure dans le profil du modèle ; sinon `None`, et
    `ignore` vrai (niveau demandé mais inconnu du modèle, ou modèle sans profil). Sans niveau
    demandé : défaut du fournisseur, rien d'ignoré."""
    if not niveau:
        return {"niveau": None, "ignore": False}
    if isinstance(niveau, str) and niveau in capacites(id_)["niveaux_raisonnement"]:
        return {"niveau": niveau, "ignore": False}
    return {"niveau": None, "ignore": True}


def parametres_raisonnement(id_: str, niveau: str) -> dict[str, Any]:
    """Le paramètre d'appel du fournisseur (code installé : `ChatOpenRouter.reasoning`,
    `{"effort": …}` ; `BaseChatOpenAI.reasoning_effort` pour OpenAI et DeepSeek)."""
    if id_.startswith("openrouter:"):
        return {"reasoning": {"effort": niveau}}
    return {"reasoning_effort": niveau}


# --- Usage et coût ------------------------------------------------------------------------------


def _entier(valeur: object) -> int:
    return int(valeur) if _nombre(valeur) else 0


def cases(message: BaseMessage) -> dict[str, int] | None:
    """Les quatre cases d'un appel, `None` sans usage rapporté. `input_tokens` compte toute
    l'entrée, cache compris : l'entrée hors cache en retire lecture et écriture de cache.
    `langchain-anthropic` range l'écriture par durée de vie et met alors `cache_creation` à 0."""
    usage = message.usage_metadata if isinstance(message, AIMessage) else None
    if not usage:
        return None
    details: Any = usage.get("input_token_details") or {}
    lu = _entier(details.get("cache_read"))
    par_duree = sum(_entier(details.get(champ)) for champ in ECRITURES_PAR_DUREE)
    ecrit = max(_entier(details.get("cache_creation")), par_duree)  # jamais les deux ensemble
    return {
        "entree": max(0, _entier(usage.get("input_tokens")) - lu - ecrit),
        "cache_lu": lu,
        "cache_ecrit": ecrit,
        "sortie": _entier(usage.get("output_tokens")),
    }


def cout_estime(id_: object, c: dict[str, int], dossier: Path | None = None) -> float | None:
    """Prix du manifeste, en dollars par million. Cache lu sans prix propre et écriture de
    cache : au prix de l'entrée ; chez Anthropic en direct, l'écriture (cinq minutes, la seule
    que pose constat) vaut 1,25 fois l'entrée. Sans prix : `None`. Un prix de 0 est un prix connu.
    Spec 82 : à défaut de prix dans le manifeste, celui de la fiche relevée s'applique."""
    entree = entree_du_manifeste(id_, dossier)
    prix = entree.get("prix") if entree else None
    if not prix:
        prix = (fiche(id_) or {}).get("prix")
    if not prix:
        return None
    lu = prix.get("cache_lu", prix["entree"])
    direct = isinstance(id_, str) and id_.startswith("anthropic:")
    ecrit = c["cache_ecrit"] * (SURCOUT_ECRITURE_ANTHROPIC if direct else 1)
    total = (
        (c["entree"] + ecrit) * prix["entree"] + c["cache_lu"] * lu + c["sortie"] * prix["sortie"]
    )
    return total / PAR_MILLION


def _combiner(origines: list[str], cout: float | None) -> str:
    """Origine d'un cumul : `inconnu` sans aucun coût connu ; `rapporte` si tout est rapporté ;
    `estime` sinon (estimation, ou coût rapporté mêlé à des appels sans coût)."""
    if cout is None:
        return "inconnu"
    return "rapporte" if set(origines) == {"rapporte"} else "estime"


def usage_appel(
    id_: object, messages: list[BaseMessage], dossier: Path | None = None
) -> dict[str, Any]:
    """Usage d'un appel au modèle : les quatre cases, `cout` et `origine` (`rapporte` quand le
    fournisseur le donne dans `response_metadata["cost"]`, sinon `estime` par le prix du
    manifeste, sinon `inconnu`, coût `None`)."""
    total = dict.fromkeys(CASES, 0)
    couts: list[float] = []
    origines: list[str] = []
    for message in messages:
        if not isinstance(message, AIMessage):
            continue
        c = cases(message)
        for case in CASES:
            total[case] += (c or {}).get(case, 0)
        rapporte = message.response_metadata.get("cost")
        if _nombre(rapporte):
            couts.append(float(rapporte))
            origines.append("rapporte")
            continue
        estime = cout_estime(id_, c, dossier) if c is not None else None
        if estime is None:
            origines.append("inconnu")
        else:
            couts.append(estime)
            origines.append("estime")
    cout = sum(couts) if couts else None
    return {**total, "cout": cout, "origine": _combiner(origines, cout)}


def _tokens_sans_prix(usage: dict[str, Any]) -> int:
    """Tokens des appels sans prix d'un usage : sa clé `tokens_sans_prix` s'il la porte (cumul) ;
    sinon (usage d'un appel, ou cumul d'avant cette clé) ses quatre cases quand son coût est
    `inconnu`, 0 sinon."""
    if "tokens_sans_prix" in usage:
        return _entier(usage.get("tokens_sans_prix"))
    return sum(_entier(usage.get(c)) for c in CASES) if usage.get("origine") == "inconnu" else 0


def cumuler(precedent: object, appel: dict[str, Any]) -> dict[str, Any]:
    """Cumul du fil : cases additionnées ; un coût inconnu ne s'additionne pas.

    Spec 54 : `tokens_sans_prix` compte à part les tokens des appels sans prix. Un fil qui passe
    d'un modèle avec prix à un modèle sans prix garde un coût connu (`estime`) qui ne bouge
    plus : le budget en tokens de ces appels-là joue encore (`middleware`). `cout` et `origine`
    gardent leur forme (l'interface les lit)."""
    if not isinstance(precedent, dict) or not precedent:
        return {**appel, "tokens_sans_prix": _tokens_sans_prix(appel)}
    somme = {c: _entier(precedent.get(c)) + appel[c] for c in CASES}
    connus = [c for c in (precedent.get("cout"), appel["cout"]) if _nombre(c)]
    cout = sum(connus) if connus else None
    origines = [str(precedent.get("origine")), str(appel["origine"])]
    sans_prix = _tokens_sans_prix(precedent) + _tokens_sans_prix(appel)
    return {
        **somme,
        "cout": cout,
        "origine": _combiner(origines, cout),
        "tokens_sans_prix": sans_prix,
    }


# --- Journal d'usage ----------------------------------------------------------------------------


def ligne_usage(
    projet: object,
    fil: object,
    graphe: str,
    modele: object,
    usage: dict[str, Any],
    support: object = None,
) -> dict[str, Any]:
    """Une ligne du journal : ni question, ni réponse, ni SQL, ni proposition."""
    return {
        "date": datetime.now(UTC).isoformat(),
        "projet": projet if isinstance(projet, str) else None,
        "fil": fil if isinstance(fil, str) else None,
        "graphe": graphe,
        "modele": modele if isinstance(modele, str) else None,
        **{c: usage[c] for c in CASES},
        "cout": usage["cout"],
        "origine": usage["origine"],
        "support": support if isinstance(support, str) else None,
    }


def noter_usage(dossier: Path, ligne: dict[str, Any]) -> None:
    """Ajoute la ligne à `usage.jsonl` ; au-delà de `MAX_JOURNAL_USAGE_MO`, le fichier devient
    `usage.1.jsonl` (l'ancien est remplacé). Un journal inécrivable ne change rien au tour."""
    from constat import journal  # import différé : `config` importe ce module à son import

    try:
        chemin = Path(dossier) / JOURNAL
        journal.tourner(chemin, JOURNAL_ANCIEN, _config().MAX_JOURNAL_USAGE_MO)
        with chemin.open("a", encoding="utf-8") as fichier:
            fichier.write(json.dumps(ligne, ensure_ascii=False) + "\n")
    except (OSError, TypeError, ValueError) as erreur:
        _journal.warning("Journal d'usage inécrivable (%s).", type(erreur).__name__)


def _date(valeur: object) -> date:
    from constat.projets import ErreurProjet

    try:
        if not isinstance(valeur, str) or len(valeur) != 10:
            raise ValueError
        return date.fromisoformat(valeur)
    except ValueError:
        raise ErreurProjet(
            f"Date invalide : {_une_ligne(valeur, 40)!r}, AAAA-MM-JJ attendu."
        ) from None


def _jour(texte: object) -> date | None:
    """Le jour local d'une date ISO du journal (UTC à l'écriture), `None` si illisible."""
    try:
        instant = datetime.fromisoformat(str(texte))
    except ValueError:
        return None
    return (instant.astimezone() if instant.tzinfo else instant).date()


def _groupe() -> dict[str, Any]:
    return {**dict.fromkeys(CASES, 0), "cout": None, "appels": 0}


def _ajouter(groupe: dict[str, Any], ligne: dict[str, Any]) -> None:
    for case in CASES:
        groupe[case] += _entier(ligne.get(case))
    cout = ligne.get("cout")
    if _nombre(cout):
        groupe["cout"] = (groupe["cout"] or 0) + float(cout)
    groupe["appels"] += 1


def _lignes(dossier: Path) -> list[dict[str, Any]]:
    """Les lignes lisibles de l'ancien journal puis du courant ; une ligne coupée est sautée."""
    lues: list[dict[str, Any]] = []
    for nom in (JOURNAL_ANCIEN, JOURNAL):
        chemin = Path(dossier) / nom
        if not chemin.is_file():
            continue
        with chemin.open(encoding="utf-8", errors="replace") as fichier:
            for texte in fichier:
                with contextlib.suppress(ValueError, RecursionError):
                    ligne = json.loads(texte)
                    if isinstance(ligne, dict):
                        lues.append(ligne)
    return lues


def lire_usage(dossier: Path, depuis: object, jusqu_a: object) -> dict[str, Any]:
    """Totaux du journal entre deux jours inclus (`AAAA-MM-JJ`, jour local) : en tout, par jour,
    par modèle, par projet, par support ; part de l'entrée lue en cache (sur entrée, cache lu et
    cache écrit) ; `estime` : au moins un coût de la période est estimé."""
    from constat.projets import ErreurProjet

    debut, fin = _date(depuis), _date(jusqu_a)
    if debut > fin:
        raise ErreurProjet("Période invalide : la date de début suit celle de fin.")
    total = _groupe()
    groupes: dict[str, dict[str, dict[str, Any]]] = {
        "par_jour": {},
        "par_modele": {},
        "par_projet": {},
        "par_support": {},
    }
    estime = False
    for ligne in _lignes(dossier):
        jour = _jour(ligne.get("date"))
        if jour is None or not debut <= jour <= fin:
            continue
        _ajouter(total, ligne)
        cles = {
            "par_jour": jour.isoformat(),
            "par_modele": ligne.get("modele"),
            "par_projet": ligne.get("projet"),
            "par_support": ligne.get("support"),
        }
        for groupe, cle in cles.items():
            if isinstance(cle, str) and cle:
                _ajouter(groupes[groupe].setdefault(cle, _groupe()), ligne)
        estime = estime or ligne.get("origine") == "estime"
    entree = total["entree"] + total["cache_lu"] + total["cache_ecrit"]
    return {
        "total": total,
        **groupes,
        "part_cache": total["cache_lu"] / entree if entree else 0,
        "estime": estime,
    }


# --- État des clés : `tester_cle` (graphe `assistant`, décision 0014) ----------------------------


def etat_des_cles(racine: Path | None = None) -> dict[str, dict[str, Any]]:
    """`{clé: {etat, teste_le, message}}` pour chaque clé de la liste blanche calculée (spec
    72) ; en mémoire du serveur seulement, jamais la valeur d'une clé."""
    from constat import fournisseurs

    return {
        nom: dict(_ETAT_CLES.get(nom, {"etat": "non_testee", "teste_le": None, "message": ""}))
        for nom in fournisseurs.noms_cles(racine)
    }


def oublier_etat_cle(nom: str) -> None:
    """Spec 59 : la clé a changé, le résultat de son dernier test ne la décrit plus."""
    _ETAT_CLES.pop(nom, None)
    _CLASSES_TEST.pop(nom, None)


def noter_test(nom: str, etat: str, message: str, classe: str | None) -> None:
    """Spec 72 : le dernier test d'un fournisseur compatible (liste de ses modèles)."""
    _ETAT_CLES[nom] = {"etat": etat, "teste_le": datetime.now(UTC).isoformat(), "message": message}
    _CLASSES_TEST[nom] = classe


def dernier_test(nom: str) -> dict[str, Any] | None:
    """Spec 72 : `{etat, teste_le, message, classe}` du dernier test, `None` s'il n'y en a pas
    eu depuis le démarrage."""
    if nom not in _ETAT_CLES:
        return None
    return {**_ETAT_CLES[nom], "classe": _CLASSES_TEST.get(nom)}


def moins_cher(fournisseur: str, dossier: Path | None = None) -> str | None:
    """Le modèle courant du manifeste le moins cher du fournisseur (entrée plus sortie) ; à
    défaut de prix connu, son premier modèle courant ; `None` s'il n'en a aucun. Un modèle
    `ancien` n'est jamais retenu : le fournisseur a pu le retirer (relecture du lot 3)."""
    entrees, _ = manifeste(dossier)
    # Spec 60 : seulement un modèle actif ; un prix nul (`:free`) n'est pas préféré pour un test.
    courants = [e for e in entrees if e["id"].startswith(f"{fournisseur}:") and est_actif(e)]
    avec_prix = [
        e for e in courants if e.get("prix") and e["prix"]["entree"] + e["prix"]["sortie"] > 0
    ]
    if avec_prix:
        return min(avec_prix, key=lambda e: e["prix"]["entree"] + e["prix"]["sortie"])["id"]
    return courants[0]["id"] if courants else None


def _tester_connexion(connexion: dict[str, Any], dossier: Path) -> dict[str, Any]:
    """Un appel d'un token au premier modèle d'une connexion déclarée (spec 34), hors traçage,
    sans outil ni donnée. Même sortie que `tester_cle`."""
    from constat import connexions, erreurs

    teste_le = datetime.now(UTC).isoformat()
    id_ = f"{connexion['nom']}:{connexion['modeles'][0]['id']}"
    try:
        modele = connexions.creer_modele(connexion, connexion["modeles"][0]["id"], max_tokens=1)
        with langsmith.tracing_context(enabled=False):
            reponse = modele.invoke([HumanMessage(content=MESSAGE_TEST)], config={"callbacks": []})
    except Exception as exception:  # toute panne devient un état, jamais un message brut
        classe = erreurs.classer(exception)["classe"]
        etat = "refusee" if classe == "cle_refusee" else "erreur"
        message = MESSAGES_ECHEC.get(classe, ECHEC_INCONNU)
    else:
        etat, message = "prete", CONNEXION_PRETE
        noter_usage(
            dossier, ligne_usage(None, None, "assistant", id_, usage_appel(id_, [reponse], dossier))
        )
    return {"etat": etat, "teste_le": teste_le, "message": message, "rejets": []}


def tester_cle(cible: object, dossier: Path) -> dict[str, Any]:
    """Un seul appel minuscule (un token, sans outil ni donnée) au modèle le moins cher du
    fournisseur de la clé. Rend `{etat, teste_le, message, rejets}` ; la clé n'apparaît ni dans
    la sortie, ni dans un journal, ni dans une trace (appel hors traçage)."""
    from constat import connexions, diagnostic, erreurs, reglages

    if isinstance(cible, str) and cible not in {nom for nom, _ in reglages.CLES}:
        declarees = {c["nom"]: c for c in connexions.lire(dossier)[0]}
        if cible in declarees:  # spec 34 : « Tester » une connexion déclarée
            return _tester_connexion(declarees[cible], dossier)
    if not isinstance(cible, str) or cible not in {nom for nom, _ in reglages.CLES}:
        return {
            "etat": "refuse",
            "teste_le": None,
            "message": CIBLE_REFUSEE,
            "rejets": [CIBLE_REFUSEE],
        }
    fournisseurs = {cle: fournisseur for fournisseur, cle in diagnostic.CLES_FOURNISSEUR.items()}
    if cible not in fournisseurs:
        return {"etat": "non_testee", "teste_le": None, "message": NON_TESTEE, "rejets": []}
    teste_le = datetime.now(UTC).isoformat()
    id_ = moins_cher(fournisseurs[cible], dossier)
    classe: str | None = None
    if not os.environ.get(cible, "").strip():
        etat, message, classe = "erreur", CLE_ABSENTE, "cle_absente"
    elif id_ is None:
        etat, message = "erreur", SANS_MODELE  # aucun modèle à appeler : sans classe
    else:
        try:
            modele = init_chat_model(id_, max_tokens=1)
            # Hors traçage : l'échec d'un appel part sinon dans LangSmith avec le message brut.
            with langsmith.tracing_context(enabled=False):
                reponse = modele.invoke(
                    [HumanMessage(content=MESSAGE_TEST)], config={"callbacks": []}
                )
        except Exception as exception:  # toute panne devient un état, jamais un message brut
            classe = str(erreurs.classer(exception)["classe"])
            etat = "refusee" if classe == "cle_refusee" else "erreur"
            message = MESSAGES_ECHEC.get(classe, ECHEC_INCONNU)
        else:
            etat, message = "prete", CLE_PRETE
            usage = usage_appel(id_, [reponse], dossier)
            noter_usage(dossier, ligne_usage(None, None, "assistant", id_, usage))
    _ETAT_CLES[cible] = {"etat": etat, "teste_le": teste_le, "message": message}
    _CLASSES_TEST[cible] = classe
    return {**_ETAT_CLES[cible], "rejets": []}
