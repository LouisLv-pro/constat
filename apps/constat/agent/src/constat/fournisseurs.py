"""Fournisseurs de modèles (spec 72, décision 0021).

Quatre sortes :
- `natif` : Anthropic, OpenRouter, DeepSeek, par leur paquet LangChain (inchangé) ;
- `prereglage` : une adresse compatible avec l'API d'OpenAI et un nom de variable, dans
  `REGISTRE` ; pilote `compatible` (`connexions.creer_modele`) ;
- `personnalise` : déclaré dans l'app, écrit dans `$CONSTAT_DATA_DIR/fournisseurs.json` (sans
  secret) ; sa clé se nomme `CONSTAT_CLE_<IDENTIFIANT>` ;
- `fichier` : une connexion de `connexions.json` (spec 34), en lecture seule.

Configuré : natif ou préréglage distant dont la clé est en usage, préréglage local ajouté,
personnalisé, connexion du fichier. Connecté : configuré, clé en usage quand elle est requise,
dernier test différent de « Refusée ». `connectes` est la seule source du sélecteur et des
modèles permis.

Aucune valeur de clé n'est lue ici, seulement sa présence (`cles.etat`). Les fonctions lisent
des fichiers : elles ne s'appellent pas sur la boucle asynchrone. Les modules de `constat` sont
importés à l'appel (`config` charge `modeles`, qui charge `connexions`, qui charge ce module).
"""

import json
import threading
from pathlib import Path
from typing import Any

from constat import connexions

NOM_FICHIER = "fournisseurs.json"
SORTES = ("natif", "prereglage", "personnalise", "fichier")
PREFIXE_CLE = "CONSTAT_CLE_"
MIN_NOM, MAX_NOM = 2, 32
SERVICES = (("TYPESAFE_API_KEY", "décisions typées"), ("LANGSMITH_API_KEY", "traces"))
ROLE_MODELE = "modèle"

REFUS_RESERVE = "Identifiant réservé à un fournisseur intégré : choisis-en un autre."
REFUS_PRIS = "Identifiant déjà pris par un autre fournisseur."
REFUS_ID = "Identifiant invalide : 2 à 32 caractères, minuscules, chiffres et tirets."
REFUS_NOM = f"Nom invalide : {MIN_NOM} à {MAX_NOM} caractères."
REFUS_CLE_REQUISE = "`cle_requise` : vrai ou faux."
REFUS_ADRESSE = (
    "Adresse refusée : http ou https, avec un hôte, sans identifiants, paramètres ni fragment."
)
REFUS_INCONNU = "Fournisseur inconnu."
REFUS_MODIFIER = "Seule l'adresse d'un fournisseur personnalisé se modifie."
REFUS_RETIRER = "Seuls un fournisseur personnalisé ou un préréglage local se retirent."
FICHIER_ILLISIBLE = (
    "fournisseurs.json est illisible : corrige-le ou retire-le avant d'ajouter un fournisseur."
)
DOUBLON = "Connexion de connexions.json ignorée : son identifiant est déjà celui d'un fournisseur."


def _entree(
    id_: str,
    nom: str,
    sorte: str,
    *,
    adresse: str | None = None,
    variable_cle: str | None = None,
    page_cles: str | None = None,
) -> dict[str, Any]:
    return {
        "id": id_,
        "nom": nom,
        "sorte": sorte,
        "adresse": adresse,
        "variable_cle": variable_cle,
        "page_cles": page_cles,
        # Règle de la spec 34, calculée depuis l'adresse (jamais posée à la main).
        "locale": adresse is not None and connexions.est_locale(adresse),
    }


# Adresses de base compatibles avec l'API d'OpenAI, `GET <base>/models` et page des clés, lus
# dans la documentation officielle le 2026-12-14 :
# - OpenAI : developers.openai.com/api/reference/resources/models/methods/list ;
# - Gemini : aistudio.google.com/docs/openai (les exemples mettent une barre finale ; le SDK
#   d'OpenAI l'ajoute lui-même, et `/models` est concaténé sans doublon) ;
# - Mistral : docs.mistral.ai/api/endpoint/models ;
# - Groq : console.groq.com/docs/openai ;
# - xAI : docs.grok.com/developers/rest-api-reference/inference/models ;
# - Ollama : docs.ollama.com/api/openai-compatibility (la clé exigée par le SDK est ignorée) ;
# - LM Studio : lmstudio.ai/docs/developer/openai-compat (sans clé, sauf si activée).
_ENTREES = (
    _entree(
        "anthropic",
        "Anthropic",
        "natif",
        variable_cle="ANTHROPIC_API_KEY",
        page_cles="https://console.anthropic.com/settings/keys",
    ),
    _entree(
        "openrouter",
        "OpenRouter",
        "natif",
        variable_cle="OPENROUTER_API_KEY",
        page_cles="https://openrouter.ai/settings/keys",
    ),
    _entree(
        "deepseek",
        "DeepSeek",
        "natif",
        variable_cle="DEEPSEEK_API_KEY",
        page_cles="https://platform.deepseek.com/api_keys",
    ),
    _entree(
        "openai",
        "OpenAI",
        "prereglage",
        adresse="https://api.openai.com/v1",
        variable_cle="OPENAI_API_KEY",
        page_cles="https://platform.openai.com/api-keys",
    ),
    _entree(
        "gemini",
        "Google Gemini",
        "prereglage",
        adresse="https://generativelanguage.googleapis.com/v1beta/openai",
        variable_cle="GEMINI_API_KEY",
        page_cles="https://aistudio.google.com/apikey",
    ),
    _entree(
        "mistral",
        "Mistral",
        "prereglage",
        adresse="https://api.mistral.ai/v1",
        variable_cle="MISTRAL_API_KEY",
        page_cles="https://console.mistral.ai/api-keys",
    ),
    _entree(
        "groq",
        "Groq",
        "prereglage",
        adresse="https://api.groq.com/openai/v1",
        variable_cle="GROQ_API_KEY",
        page_cles="https://console.groq.com/keys",
    ),
    _entree(
        "xai",
        "xAI",
        "prereglage",
        adresse="https://api.x.ai/v1",
        variable_cle="XAI_API_KEY",
        page_cles="https://console.x.ai/team/default/api-keys",
    ),
    _entree("ollama", "Ollama", "prereglage", adresse="http://localhost:11434/v1"),
    _entree("lm-studio", "LM Studio", "prereglage", adresse="http://localhost:1234/v1"),
)
REGISTRE: dict[str, dict[str, Any]] = {e["id"]: e for e in _ENTREES}
NATIFS = tuple(i for i, e in REGISTRE.items() if e["sorte"] == "natif")

# Écritures de `fournisseurs.json`, une à la fois.
_VERROU = threading.RLock()


def _config() -> Any:
    from constat import config

    return config


def _racine(racine: Path | None) -> Path:
    return Path(racine if racine is not None else _config().DATA_DIR)


def variable_cle_personnalisee(id_: str) -> str:
    """`mon-proxy` → `CONSTAT_CLE_MON_PROXY` : préfixe réservé, jamais un nom libre."""
    return PREFIXE_CLE + id_.upper().replace("-", "_")


def _local_ajoutable(id_: str) -> bool:
    entree = REGISTRE.get(id_)
    return entree is not None and entree["sorte"] == "prereglage" and not entree["variable_cle"]


# --- fournisseurs.json --------------------------------------------------------------------------


def _valide(brute: object) -> dict[str, Any] | None:
    if not isinstance(brute, dict):
        return None
    id_, nom, adresse = brute.get("id"), brute.get("nom"), brute.get("adresse")
    cle_requise = brute.get("cle_requise")
    if not isinstance(id_, str) or not connexions.RE_NOM.fullmatch(id_):
        return None
    if not isinstance(nom, str) or not isinstance(cle_requise, bool):
        return None
    try:
        connexions.valider_adresse(adresse, id_)
    except ValueError:
        return None
    if id_ in REGISTRE and not _local_ajoutable(id_):
        return None
    return {"id": id_, "nom": nom, "adresse": adresse, "cle_requise": cle_requise}


def lire_fichier(racine: Path | None = None) -> tuple[list[dict[str, Any]], str]:
    """`(entrées, état)` de `fournisseurs.json` : `absent`, `lu` ou `illisible` (alors aucune).
    Une entrée invalide (écrite à la main) est écartée seule."""
    chemin = _racine(racine) / NOM_FICHIER
    if not chemin.is_file():
        return [], "absent"
    try:
        brut = json.loads(chemin.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        return [], "illisible"
    if not isinstance(brut, list):
        return [], "illisible"
    entrees: list[dict[str, Any]] = []
    vus: set[str] = set()
    for brute in brut:
        entree = _valide(brute)
        if entree is not None and entree["id"] not in vus:
            vus.add(entree["id"])
            entrees.append(entree)
    return entrees, "lu"


def _ecrire(racine: Path, entrees: list[dict[str, Any]]) -> None:
    from constat.projets import ecrire_json

    ecrire_json(_racine(racine) / NOM_FICHIER, entrees)


def ids_pris(racine: Path | None = None) -> set[str]:
    """Identifiants qu'une connexion de `connexions.json` ne peut pas reprendre."""
    return set(REGISTRE) | {e["id"] for e in lire_fichier(racine)[0]}


# --- Résolution ---------------------------------------------------------------------------------


def _connexion_de(id_: str, adresse: str, variable: str | None) -> dict[str, Any]:
    """La forme qu'attend le pilote `compatible`."""
    return {"nom": id_, "adresse": adresse, "variable_cle": variable}


def _variable_personnalise(entree: dict[str, Any]) -> str | None:
    """La variable d'un personnalisé : requise, ou facultative mais posée ; sinon aucune."""
    import os

    variable = variable_cle_personnalisee(entree["id"])
    if entree["cle_requise"] or os.environ.get(variable, "").strip():
        return variable
    return None


def connexion(racine: Path | None, fournisseur: str) -> dict[str, Any] | None:
    """La connexion (`nom`, `adresse`, `variable_cle`) d'un fournisseur compatible : préréglage
    (adresse du registre, ou adresse enregistrée d'un local ajouté), personnalisé, puis
    connexion du fichier. `None` pour un natif ou un inconnu."""
    entree = REGISTRE.get(fournisseur)
    if entree is not None and entree["sorte"] == "natif":
        return None
    if entree is not None and entree["variable_cle"]:
        return _connexion_de(fournisseur, entree["adresse"], entree["variable_cle"])
    ajoutes = {e["id"]: e for e in lire_fichier(racine)[0]}
    if fournisseur in ajoutes:
        ajoute = ajoutes[fournisseur]
        variable = None if entree is not None else _variable_personnalise(ajoute)
        return _connexion_de(fournisseur, ajoute["adresse"], variable)
    if entree is not None:  # préréglage local non ajouté : son adresse par défaut
        return _connexion_de(fournisseur, entree["adresse"], None)
    for declaree in connexions.lire(racine)[0]:
        if declaree["nom"] == fournisseur:
            return dict(declaree)
    return None


def trouver_compatible(racine: Path | None, id_: object) -> tuple[dict[str, Any], str] | None:
    """`(connexion, id du modèle)` d'un `<fournisseur>:<modèle>` qui passe par le pilote
    `compatible` ; `None` pour un natif ou un inconnu. Le registre passe avant `connexions.json`
    (un doublon du fichier est ignoré). Une connexion du fichier ne sert que ses modèles déclarés
    (spec 34)."""
    if not isinstance(id_, str):
        return None
    fournisseur, _, id_modele = id_.partition(":")
    if not id_modele:
        return None
    trouve = connexions.trouver(racine, id_)
    if trouve is not None:
        return trouve
    cx = connexion(racine, fournisseur)
    if cx is None or any(c["nom"] == fournisseur for c in connexions.lire(racine)[0]):
        return None
    return cx, id_modele


# --- Cartes -------------------------------------------------------------------------------------


def _test(cle_etat: str) -> dict[str, Any] | None:
    from constat import modeles

    return modeles.dernier_test(cle_etat)


def cle_d_etat(carte: dict[str, Any]) -> str:
    """Le nom sous lequel le dernier test d'un fournisseur est gardé en mémoire : sa variable
    (dérivée pour un personnalisé), sinon `fichier:<nom>`."""
    if carte["sorte"] == "personnalise":
        return variable_cle_personnalisee(carte["id"])
    return carte.get("variable_cle") or f"fournisseur:{carte['id']}"


def _carte(
    base: dict[str, Any], cle_requise: bool, variable: str | None, actifs: dict[str, int]
) -> dict[str, Any]:
    from constat import cles

    sans_cle = {"presente": False, "source": None, "fin": None}
    etat_cle = cles.etat(variable) if variable else sans_cle
    carte = {
        "id": base["id"],
        "nom": base["nom"],
        "sorte": base["sorte"],
        "adresse": base["adresse"],
        "locale": base["adresse"] is not None and connexions.est_locale(base["adresse"]),
        "variable_cle": variable,
        "page_cles": base.get("page_cles"),
        "cle_requise": cle_requise,
        "cle": etat_cle,
        "modeles_actifs": actifs.get(base["id"], 0),
    }
    carte["test"] = _test(cle_d_etat(carte))
    refusee = (carte["test"] or {}).get("etat") == "refusee"
    carte["connecte"] = (etat_cle["presente"] or not cle_requise) and not refusee
    return carte


def _actifs_par_fournisseur(racine: Path) -> dict[str, int]:
    from constat import modeles

    try:
        entrees, _ = modeles.manifeste(racine)
    except (OSError, ValueError):
        return {}
    comptes: dict[str, int] = {}
    for e in entrees:
        if modeles.est_actif(e):
            fournisseur = e["id"].partition(":")[0]
            comptes[fournisseur] = comptes.get(fournisseur, 0) + 1
    return comptes


def _doublons(racine: Path) -> list[str]:
    return [c["nom"] for c in connexions.lire_toutes(racine)[0] if c["nom"] in ids_pris(racine)]


def _cartes(racine: Path, actifs: dict[str, int] | None = None) -> list[dict[str, Any]]:
    """Une carte par fournisseur configuré : natifs, préréglages, personnalisés, fichier."""
    import os

    actifs = _actifs_par_fournisseur(racine) if actifs is None else actifs
    ajoutes, _ = lire_fichier(racine)
    par_id = {e["id"]: e for e in ajoutes}
    cartes: list[dict[str, Any]] = []
    for id_, entree in REGISTRE.items():
        variable = entree["variable_cle"]
        if variable:
            if os.environ.get(variable, "").strip():
                cartes.append(_carte(entree, True, variable, actifs))
        elif id_ in par_id:
            ajoute = {**entree, "adresse": par_id[id_]["adresse"]}
            cartes.append(_carte(ajoute, False, None, actifs))
    for ajoute in ajoutes:
        if ajoute["id"] in REGISTRE:
            continue
        base = {**ajoute, "sorte": "personnalise", "page_cles": None}
        variable = variable_cle_personnalisee(ajoute["id"])
        cartes.append(_carte(base, ajoute["cle_requise"], variable, actifs))
    for declaree in connexions.lire(racine)[0]:
        base = {"id": declaree["nom"], "nom": declaree["nom"], "sorte": "fichier"}
        base["adresse"] = declaree["adresse"]
        variable = declaree["variable_cle"]
        cartes.append(_carte(base, variable is not None, variable, actifs))
    return cartes


def _tuiles(cartes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    configures = {c["id"] for c in cartes}
    return [
        {
            "id": e["id"],
            "nom": e["nom"],
            "sorte": e["sorte"],
            "adresse": e["adresse"],
            "locale": e["locale"],
            "cle_requise": bool(e["variable_cle"]),
            "variable_cle": e["variable_cle"],
            "page_cles": e["page_cles"],
        }
        for e in REGISTRE.values()
        if e["id"] not in configures
    ]


def lister(racine: Path | None = None) -> dict[str, Any]:
    """Rubrique « Fournisseurs » : `{fournisseurs, tuiles, ignores, fichier}`. `ignores` : les
    connexions de `connexions.json` écartées parce que leur identifiant est déjà pris."""
    racine = _racine(racine)
    cartes = _cartes(racine)
    _, etat = lire_fichier(racine)
    return {
        "fournisseurs": cartes,
        "tuiles": _tuiles(cartes),
        "ignores": [{"id": i, "raison": DOUBLON} for i in _doublons(racine)],
        "fichier": etat,
    }


def connectes(racine: Path | None = None) -> list[dict[str, Any]]:
    """Les cartes des fournisseurs connectés. Seule source du sélecteur et des modèles permis."""
    return [c for c in _cartes(_racine(racine), actifs={}) if c["connecte"]]


def ids_connectes(racine: Path | None = None) -> set[str]:
    return {c["id"] for c in connectes(racine)}


def configure(racine: Path | None, fournisseur: object) -> dict[str, Any] | None:
    """La carte d'un fournisseur configuré, `None` sinon."""
    if not isinstance(fournisseur, str):
        return None
    return next((c for c in _cartes(_racine(racine), actifs={}) if c["id"] == fournisseur), None)


def noms_cles(racine: Path | None = None) -> tuple[str, ...]:
    """Liste blanche de la route des clés, calculée à chaque appel : natifs, préréglages,
    services, et `CONSTAT_CLE_<ID>` de chaque personnalisé existant."""
    noms = [
        *(REGISTRE[i]["variable_cle"] for i in ("openrouter", "anthropic", "deepseek")),
        *(n for n, _ in SERVICES),
        *(e["variable_cle"] for e in REGISTRE.values() if e["sorte"] == "prereglage"),
        *(
            variable_cle_personnalisee(e["id"])
            for e in lire_fichier(racine)[0]
            if e["id"] not in REGISTRE
        ),
    ]
    return tuple(dict.fromkeys(n for n in noms if n))


def role(nom: str) -> str:
    return dict(SERVICES).get(nom, ROLE_MODELE)


# --- Actions du graphe `projet` -----------------------------------------------------------------


def _erreur(message: str) -> Exception:
    from constat.projets import ErreurProjet

    return ErreurProjet(message)


def _adresse(adresse: object) -> str:
    try:
        return connexions.valider_adresse(adresse)
    except ValueError:
        raise _erreur(REFUS_ADRESSE) from None


def _apres_changement(fournisseur: str) -> None:
    """Modèles créés oubliés (ils portent l'ancienne adresse), dernier test effacé."""
    from constat import cles, modeles

    cles.oublier_modeles()
    modeles.oublier_etat_cle(variable_cle_personnalisee(fournisseur))
    modeles.oublier_etat_cle(f"fournisseur:{fournisseur}")


def ajouter(
    racine: Path, id_: object, nom: object, adresse: object, cle_requise: object
) -> dict[str, Any]:
    """Action `ajouter_fournisseur` : un personnalisé, ou un préréglage local. Refuse un
    identifiant invalide, réservé ou pris, une adresse invalide (spec 34), un nom hors bornes,
    plus de `MAX_CONNEXIONS` personnalisés. Rien n'est écrit en cas de refus."""
    racine = _racine(racine)
    if not isinstance(id_, str) or not connexions.RE_NOM.fullmatch(id_):
        raise _erreur(REFUS_ID)
    local = _local_ajoutable(id_)
    if id_ in REGISTRE and not local:
        raise _erreur(REFUS_RESERVE)
    if local:
        nom, cle_requise = REGISTRE[id_]["nom"], False
    if not isinstance(nom, str) or not MIN_NOM <= len(" ".join(nom.split())) <= MAX_NOM:
        raise _erreur(REFUS_NOM)
    if not isinstance(cle_requise, bool):
        raise _erreur(REFUS_CLE_REQUISE)
    propre = _adresse(adresse)
    with _VERROU:
        ajoutes, etat = lire_fichier(racine)
        if etat == "illisible":
            raise _erreur(FICHIER_ILLISIBLE)
        declarees = {c["nom"] for c in connexions.lire_toutes(racine)[0]}
        if id_ in {e["id"] for e in ajoutes} or id_ in declarees:
            raise _erreur(REFUS_PRIS)
        personnalises = [e for e in ajoutes if e["id"] not in REGISTRE]
        maximum = _config().MAX_CONNEXIONS
        if not local and len(personnalises) >= maximum:
            raise _erreur(f"{maximum} fournisseurs personnalisés au plus.")
        entree = {
            "id": id_,
            "nom": " ".join(nom.split()),
            "adresse": propre,
            "cle_requise": cle_requise,
        }
        _ecrire(racine, [*ajoutes, entree])
    _apres_changement(id_)
    return lister(racine)


def modifier_adresse(racine: Path, id_: object, adresse: object) -> dict[str, Any]:
    """Action `modifier_adresse` : personnalisé seulement. Les modèles créés sont oubliés."""
    racine = _racine(racine)
    propre = _adresse(adresse)
    with _VERROU:
        ajoutes, _ = lire_fichier(racine)
        cible = next((e for e in ajoutes if e["id"] == id_ and e["id"] not in REGISTRE), None)
        if cible is None:
            raise _erreur(REFUS_MODIFIER)
        cible["adresse"] = propre
        _ecrire(racine, ajoutes)
    _apres_changement(str(id_))
    return lister(racine)


def retirer(racine: Path, id_: object) -> dict[str, Any]:
    """Action `retirer_fournisseur` : personnalisé ou préréglage local ajouté. Ses modèles
    passent à `actif: false` dans `modeles.json`, son catalogue est effacé. La clé du trousseau
    est retirée par l'interface, par la route des clés."""
    from constat import catalogue

    racine = _racine(racine)
    with _VERROU:
        ajoutes, _ = lire_fichier(racine)
        if not isinstance(id_, str) or id_ not in {e["id"] for e in ajoutes}:
            raise _erreur(REFUS_RETIRER)
        catalogue.oublier_fournisseur(racine, id_)
        _ecrire(racine, [e for e in ajoutes if e["id"] != id_])
    _apres_changement(id_)
    return lister(racine)
