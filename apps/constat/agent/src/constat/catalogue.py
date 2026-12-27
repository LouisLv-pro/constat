"""Catalogue de modèles (spec 60) : ce que chaque fournisseur propose, et lesquels sont actifs.

- Trois fournisseurs (Anthropic, OpenRouter, DeepSeek). Le catalogue d'un fournisseur ne se
  demande que si sa clé est dans l'environnement ; elle est lue au moment de l'appel et n'est
  écrite nulle part (ni entrée, ni `catalogue.json`, ni message d'erreur, ni trace).
- L'interrogation est asynchrone et hors traçage. Le résultat est gardé par fournisseur, avec sa
  date, dans `$CONSTAT_DATA_DIR/catalogue.json` (écriture atomique). Une panne ne touche pas au
  fichier : le dernier catalogue reste rendu, avec une erreur classée (`erreurs.classer`) dont le
  message est fixe (celui d'un fournisseur peut répéter la clé).
- Activer un modèle écrit son entrée dans `$CONSTAT_DATA_DIR/modeles.json` (le fichier de
  l'utilisateur de la spec 33) ; désactiver y écrit `actif: false`. `modeles.permis` relit le
  manifeste à chaque contrôle : aucun redémarrage.
"""

import asyncio
import json
import math
import os
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import anthropic
import httpx
import langsmith

from constat import config, connexions, erreurs, modeles
from constat.projets import ErreurProjet, ecrire_json, lire_json

NOM_FICHIER = "catalogue.json"
VARIABLES_CLE = {
    "anthropic": "ANTHROPIC_API_KEY",
    "openrouter": "OPENROUTER_API_KEY",
    "deepseek": "DEEPSEEK_API_KEY",
}
ADRESSES = {
    "openrouter": "https://openrouter.ai/api/v1/models",
    "deepseek": "https://api.deepseek.com/models",
}
DELAI_S = 20.0
MAX_MODELES = 2000
MAX_OCTETS = 8 * 1024 * 1024  # la réponse d'OpenRouter pèse environ 1 Mo
# Niveaux de réflexion, du plus léger au plus poussé. `none` n'en est pas un.
NIVEAUX = ("low", "medium", "high", "xhigh", "max")
NIVEAUX_PAR_DEFAUT = ("low", "medium", "high")
PAR_MILLION = 1_000_000
MESSAGE_ILLISIBLE = "Le fournisseur a rendu une réponse que le catalogue ne sait pas lire."
MESSAGES_ECHEC = {**modeles.MESSAGES_ECHEC, "inconnue": MESSAGE_ILLISIBLE}
SANS_OUTILS = "Ce modèle n'appelle pas d'outils : la conversation en a besoin, il ne s'active pas."

# Lectures et écritures de `catalogue.json` et de `modeles.json` par ce module, une à la fois.
_VERROU = threading.Lock()


class ReponseIllisibleError(Exception):
    """Réponse du fournisseur qui n'a pas la forme attendue (classée « inconnue »)."""


def _verifier(racine: Path, fournisseur: object) -> tuple[str, dict[str, Any] | None]:
    """`(id, connexion)` d'un fournisseur natif (connexion `None`) ou configuré compatible
    (spec 72). Lit `fournisseurs.json` et `connexions.json` : hors de la boucle."""
    from constat import fournisseurs

    if isinstance(fournisseur, str) and fournisseur in VARIABLES_CLE:
        return fournisseur, None
    carte = fournisseurs.configure(racine, fournisseur)
    cx = fournisseurs.connexion(racine, carte["id"]) if carte is not None else None
    if carte is None or cx is None:
        raise ErreurProjet("Fournisseur inconnu ou non configuré : ajoute-le dans Fournisseurs.")
    return carte["id"], {**cx, "cle_d_etat": fournisseurs.cle_d_etat(carte)}


# --- Normalisation (pure) -----------------------------------------------------------------------


def _niveaux(valeurs: object) -> list[str]:
    """Les niveaux reconnus, rangés de `low` à `max` (sans doublon, sans `none`)."""
    if not isinstance(valeurs, list):
        return []
    return [n for n in NIVEAUX if n in valeurs]


def _nom(valeur: object, defaut: str) -> str:
    texte = " ".join(valeur.split()) if isinstance(valeur, str) else ""
    return (texte or " ".join(defaut.split()))[: modeles.MAX_NOM]


def _contexte(valeur: object) -> int | None:
    if isinstance(valeur, bool) or not isinstance(valeur, int | float):
        return None
    return int(valeur) if math.isfinite(valeur) and valeur > 0 else None


def _entree(id_: str, nom: str, **champs: Any) -> dict[str, Any] | None:
    """Une entrée de catalogue ; `None` si l'`id` ne passerait pas la validation du manifeste."""
    if not modeles.RE_ID.fullmatch(id_):
        return None
    entree: dict[str, Any] = {
        "id": id_,
        "nom": nom,
        "contexte": None,
        "outils": None,
        "niveaux_reflexion": [],
        "reflexion_defaut": None,
    }
    for cle, valeur in champs.items():
        if valeur is not None:
            entree[cle] = valeur
    return entree


def _prix_livre(id_: str) -> dict[str, float] | None:
    livre = next((e for e in modeles.livrees() if e["id"] == id_), None)
    return dict(livre["prix"]) if livre and livre.get("prix") else None


def _completer(entree: dict[str, Any], *, niveaux_figes: bool = False) -> dict[str, Any]:
    """Spec 82 : complète une entrée de catalogue par sa fiche relevée, par `id` exact. Ce que
    rend l'API (ou le manifeste livré pour le prix) l'emporte ; un prix venu de la fiche porte
    `prix_releve`. `niveaux_figes` : les niveaux de l'API font foi même vides (Anthropic)."""
    date_, par_id = modeles.fiches()
    fiche = par_id.get(entree["id"])
    if fiche is None:
        return entree
    if entree.get("prix") is None and fiche.get("prix"):
        entree["prix"] = dict(fiche["prix"])
        if date_:
            entree["prix_releve"] = date_
    for cle in ("contexte", "sortie_max", "outils"):
        if entree.get(cle) is None and fiche.get(cle) is not None:
            entree[cle] = fiche[cle]
    if not niveaux_figes and not entree.get("niveaux_reflexion") and fiche.get("niveaux_reflexion"):
        entree["niveaux_reflexion"] = list(fiche["niveaux_reflexion"])
    defaut = fiche.get("reflexion_defaut")
    niveaux = entree.get("niveaux_reflexion") or []
    if entree.get("reflexion_defaut") is None and defaut in niveaux:
        entree["reflexion_defaut"] = defaut
    return entree


def normaliser_anthropic(modeles_api: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """`capabilities.effort` : un niveau de plus par `supported` vrai. `prix` du manifeste livré."""
    sortie: list[dict[str, Any]] = []
    for brut in modeles_api:
        id_ = brut.get("id")
        if not isinstance(id_, str):
            continue
        effort = (brut.get("capabilities") or {}).get("effort")
        niveaux = [
            n
            for n in NIVEAUX
            if isinstance(effort, dict)
            and isinstance(effort.get(n), dict)
            and effort[n].get("supported") is True
        ]
        complet = f"anthropic:{id_}"
        entree = _entree(
            complet,
            _nom(brut.get("display_name"), id_),
            contexte=_contexte(brut.get("max_input_tokens")),
            outils=True,
            niveaux_reflexion=niveaux,
            prix=_prix_livre(complet),
        )
        if entree is not None:
            sortie.append(_completer(entree, niveaux_figes=True))
    return sortie


def _par_million(valeur: object) -> float | None:
    """Prix par token (texte ou nombre) en dollars par million ; négatif ou illisible : `None`
    (certains routeurs d'OpenRouter rendent « -1 »)."""
    if isinstance(valeur, bool) or not isinstance(valeur, str | int | float):
        return None
    try:
        nombre = float(valeur)
    except ValueError:
        return None
    if not math.isfinite(nombre) or nombre < 0:
        return None
    return round(nombre * PAR_MILLION, 6)


def _prix_openrouter(brut: object) -> dict[str, float] | None:
    if not isinstance(brut, dict):
        return None
    entree, sortie = _par_million(brut.get("prompt")), _par_million(brut.get("completion"))
    if entree is None or sortie is None:
        return None
    prix = {"entree": entree, "sortie": sortie}
    cache = _par_million(brut.get("input_cache_read"))
    if cache is not None:
        prix["cache_lu"] = cache
    return prix


def normaliser_openrouter(modeles_api: list[dict[str, Any]]) -> list[dict[str, Any]]:
    sortie: list[dict[str, Any]] = []
    for brut in modeles_api:
        id_ = brut.get("id")
        if not isinstance(id_, str):
            continue
        parametres = brut.get("supported_parameters")
        raisonnement = brut.get("reasoning")
        efforts = raisonnement.get("supported_efforts") if isinstance(raisonnement, dict) else None
        defaut = raisonnement.get("default_effort") if isinstance(raisonnement, dict) else None
        if isinstance(efforts, list):
            niveaux = _niveaux(efforts)
        elif isinstance(parametres, list) and "reasoning" in parametres:
            niveaux = list(NIVEAUX_PAR_DEFAUT)
        else:
            niveaux = []
        entree = _entree(
            f"openrouter:{id_}",
            _nom(brut.get("name"), id_),
            contexte=_contexte(brut.get("context_length")),
            outils=("tools" in parametres) if isinstance(parametres, list) else None,
            niveaux_reflexion=niveaux,
            reflexion_defaut=defaut if defaut in NIVEAUX else None,
            prix=_prix_openrouter(brut.get("pricing")),
        )
        if entree is not None:
            sortie.append(entree)
    return sortie


def normaliser_deepseek(modeles_api: list[dict[str, Any]]) -> list[dict[str, Any]]:
    sortie: list[dict[str, Any]] = []
    for brut in modeles_api:
        id_ = brut.get("id")
        entree = _entree(f"deepseek:{id_}", _nom(id_, "")) if isinstance(id_, str) else None
        if entree is not None:
            sortie.append(_completer(entree))
    return sortie


NORMALISEURS = {
    "anthropic": normaliser_anthropic,
    "openrouter": normaliser_openrouter,
    "deepseek": normaliser_deepseek,
}


def normaliser_compatible(fournisseur: str, modeles_api: list[dict[str, Any]]) -> list[dict]:
    """Spec 72 : `/models` au format d'OpenAI (`data[].id`) ne rend que des identifiants.
    Spec 82 : une fiche relevée complète le modèle ; sans fiche, ni prix ni niveaux."""
    sortie: list[dict[str, Any]] = []
    for brut in modeles_api:
        id_ = brut.get("id")
        if isinstance(id_, str):
            entree = _entree(f"{fournisseur}:{id_}", _nom(id_, ""))
            if entree is not None:
                sortie.append(_completer(entree))
    return sortie


# --- Interrogation (asynchrone) -----------------------------------------------------------------


async def _liste_anthropic(cle: str) -> list[dict[str, Any]]:
    # Redirections refusées : `X-Api-Key` ne suit jamais un renvoi vers un autre hôte.
    client = anthropic.AsyncAnthropic(
        api_key=cle,
        max_retries=0,
        timeout=DELAI_S,
        http_client=anthropic.DefaultAsyncHttpxClient(follow_redirects=False),
    )
    try:
        trouves: list[dict[str, Any]] = []
        async for modele in client.models.list(limit=1000):
            trouves.append(modele.model_dump(mode="json", warnings=False))
            if len(trouves) >= MAX_MODELES:
                break
        return trouves
    finally:
        await client.close()


async def _liste_http(
    fournisseur: str, cle: str, adresse: str | None = None, nom: str | None = None
) -> list[dict[str, Any]]:
    """`GET` de la liste des modèles, lecture bornée. `adresse` (spec 72) : `<adresse>/models`
    d'un fournisseur compatible, par le transport gardé du pilote `compatible` (aucune
    redirection suivie, serveur éteint classé `reseau`) ; sans clé, aucun en-tête."""
    morceaux: list[bytes] = []
    lus = 0
    if adresse is None:
        url, transport = ADRESSES[fournisseur], None
    else:
        url = adresse.rstrip("/") + "/models"
        local = connexions.est_locale(adresse)
        transport = connexions.garde_async(httpx.AsyncHTTPTransport(), local, nom or fournisseur)
    entetes = {"Authorization": f"Bearer {cle}"} if cle else {}
    async with (
        httpx.AsyncClient(follow_redirects=False, timeout=DELAI_S, transport=transport) as client,
        client.stream("GET", url, headers=entetes) as reponse,
    ):
        reponse.raise_for_status()
        async for morceau in reponse.aiter_bytes():
            lus += len(morceau)
            if lus > MAX_OCTETS:  # lecture bornée : une réponse démesurée n'est pas gardée
                raise ReponseIllisibleError
            morceaux.append(morceau)
    try:
        corps = json.loads(b"".join(morceaux))
    except ValueError as exception:
        raise ReponseIllisibleError from exception
    # Format d'OpenAI : `{"data": [...]}`. Un compatible peut rendre le tableau seul (l'exemple
    # de réponse de Mistral, lu le 2026-12-14, contredit son propre schéma) : accepté aussi.
    if adresse is not None and isinstance(corps, list):
        donnees: object = corps
    else:
        donnees = corps.get("data") if isinstance(corps, dict) else None
    if not isinstance(donnees, list):
        raise ReponseIllisibleError
    return [d for d in donnees[:MAX_MODELES] if isinstance(d, dict)]


async def interroger(
    fournisseur: str, cle: str, adresse: str | None = None
) -> list[dict[str, Any]]:
    """Le catalogue normalisé d'un fournisseur ; lève la panne (réseau, clé refusée, réponse).
    `adresse` : celle d'un fournisseur compatible (spec 72)."""
    # Hors traçage : l'échec d'un appel partirait sinon dans LangSmith avec son message brut.
    with langsmith.tracing_context(enabled=False):
        if adresse is not None:
            brut = await _liste_http(fournisseur, cle, adresse)
        elif fournisseur == "anthropic":
            brut = await _liste_anthropic(cle)
        else:
            brut = await _liste_http(fournisseur, cle)
    if adresse is not None:
        # Hors de la boucle : la normalisation lit les fiches relevées (un fichier).
        return await asyncio.to_thread(normaliser_compatible, fournisseur, brut)
    # Hors de la boucle : la normalisation lit le manifeste livré et les fiches (des fichiers).
    return await asyncio.to_thread(NORMALISEURS[fournisseur], brut)


# --- Fichier `catalogue.json` -------------------------------------------------------------------


def lire(racine: Path) -> dict[str, dict[str, Any]]:
    """`{fournisseur: {mis_a_jour, modeles}}` ; vide si le fichier manque ou est illisible."""
    chemin = Path(racine) / NOM_FICHIER
    try:
        brut = lire_json(chemin)
    except (OSError, ValueError, RecursionError):
        return {}
    if not isinstance(brut, dict):
        return {}
    return {
        f: s
        for f, s in brut.items()
        if isinstance(f, str)
        and connexions.RE_NOM.fullmatch(f)  # spec 72 : tout fournisseur, pas seulement les natifs
        and isinstance(s, dict)
        and isinstance(s.get("mis_a_jour"), str)
        and isinstance(s.get("modeles"), list)
    }


def _garder(racine: Path, fournisseur: str, entrees: list[dict[str, Any]], date: str) -> None:
    with _VERROU:
        contenu = lire(racine)
        contenu[fournisseur] = {"mis_a_jour": date, "modeles": entrees}
        ecrire_json(Path(racine) / NOM_FICHIER, contenu)


def _vue(racine: Path, fournisseur: str, echec: dict[str, Any] | None) -> dict[str, Any]:
    """Le rendu de l'action : le catalogue gardé, chaque entrée avec sa case `actif`."""
    garde = lire(racine).get(fournisseur)
    # Le manifeste entier, connexions déclarées et modèle par défaut compris : les cases disent la
    # même chose que le compte de la carte et les sélecteurs.
    actifs = {e["id"] for e in modeles.manifeste(racine)[0] if modeles.est_actif(e)}
    return {
        "fournisseur": fournisseur,
        "mis_a_jour": garde["mis_a_jour"] if garde else None,
        # Spec 82 : un catalogue gardé avant les fiches est complété à la lecture.
        "modeles": [
            {
                **_completer(dict(e), niveaux_figes=fournisseur == "anthropic"),
                "actif": e["id"] in actifs,
            }
            for e in garde["modeles"]
        ]
        if garde
        else [],
        "erreur": echec,
    }


def _echec(classe: str) -> dict[str, Any]:
    return erreurs.erreur(classe, MESSAGES_ECHEC.get(classe, MESSAGE_ILLISIBLE))


def _rendre_apres_echec(racine: Path, fournisseur: str, exception: BaseException) -> dict[str, Any]:
    return _vue(racine, fournisseur, _echec(erreurs.classer(exception)["classe"]))


async def catalogue_fournisseur(
    racine: Path, fournisseur: object, actualiser: object = False
) -> dict[str, Any]:
    """Action `catalogue_fournisseur` : rend `{fournisseur, mis_a_jour, modeles, erreur}`.
    Sans `actualiser`, lit `catalogue.json` sans réseau. Les lectures et écritures de fichiers
    se font hors de la boucle."""
    nom, cx = await asyncio.to_thread(_verifier, racine, fournisseur)
    if actualiser is not True:
        return await asyncio.to_thread(_vue, racine, nom, None)
    variable = VARIABLES_CLE[nom] if cx is None else cx["variable_cle"]
    cle = os.environ.get(variable, "").strip() if variable else ""
    if variable and not cle:
        if cx is not None:
            _noter(cx, "cle_absente")
        return await asyncio.to_thread(lambda: _vue(racine, nom, _echec("cle_absente")))
    try:
        entrees = await interroger(nom, cle, None if cx is None else cx["adresse"])
    except Exception as exception:  # toute panne devient une erreur classée, jamais un message brut
        if cx is None:
            return await asyncio.to_thread(_rendre_apres_echec, racine, nom, exception)
        classe = (await asyncio.to_thread(erreurs.classer, exception))["classe"]
        _noter(cx, classe)
        # `_echec` résout des chemins (`erreurs.erreur`) : hors de la boucle, comme `_vue`.
        return await asyncio.to_thread(lambda: _vue(racine, nom, _echec(classe)))
    if cx is not None:
        _noter(cx, None)
    date = await asyncio.to_thread(_maintenant)
    await asyncio.to_thread(_garder, racine, nom, entrees, date)
    return await asyncio.to_thread(_vue, racine, nom, None)


def _noter(cx: dict[str, Any], classe: str | None) -> None:
    """Spec 72 : la liste des modèles est le test d'un fournisseur compatible (aucun coût)."""
    if classe is None:
        modeles.noter_test(cx["cle_d_etat"], "prete", modeles.CONNEXION_PRETE, None)
        return
    etat = "refusee" if classe == "cle_refusee" else "erreur"
    message = MESSAGES_ECHEC.get(classe, MESSAGE_ILLISIBLE)
    modeles.noter_test(cx["cle_d_etat"], etat, message, classe)


async def essayer(
    fournisseur: str, cle: str, adresse: str | None = None
) -> tuple[int | None, str | None]:
    """Spec 72 : l'essai avant d'enregistrer. `(nombre de modèles, None)` ou `(None, classe)` ;
    rien n'est gardé. La classe se calcule hors de la boucle (`erreurs.classer` lit un fichier)."""
    try:
        entrees = await interroger(fournisseur, cle, adresse)
    except Exception as exception:  # jamais le message brut : il peut répéter la clé
        return None, (await asyncio.to_thread(erreurs.classer, exception))["classe"]
    return len(entrees), None


def oublier_fournisseur(racine: Path, fournisseur: str) -> None:
    """Spec 72 (retrait d'un fournisseur) : son catalogue est effacé, ses modèles de
    `modeles.json` passent à `actif: false`. Un fichier illisible : refus, rien n'est écrit."""
    prefixe = f"{fournisseur}:"
    with _VERROU:
        ecrites = _lire_fichier_utilisateur(racine)
        nouvelles = [
            {**e, "actif": False} if str(e.get("id", "")).startswith(prefixe) else e
            for e in ecrites
        ]
        contenu = lire(racine)
        if nouvelles != ecrites:
            ecrire_json(Path(racine) / modeles.NOM_FICHIER, nouvelles)
        if fournisseur in contenu:
            del contenu[fournisseur]
            ecrire_json(Path(racine) / NOM_FICHIER, contenu)


def _maintenant() -> str:
    return datetime.now(UTC).isoformat()


# --- Activer et désactiver ----------------------------------------------------------------------


def _est_claude(id_: str) -> bool:
    return id_.startswith(("anthropic:", "openrouter:anthropic/"))


def _entree_activee(modele: dict[str, Any]) -> dict[str, Any]:
    """L'entrée de `modeles.json` d'un modèle du catalogue que l'on active."""
    id_ = modele["id"]
    claude = _est_claude(id_)
    entree: dict[str, Any] = {
        "id": id_,
        "nom": modele["nom"],
        "statut": "courant",
        "actif": True,
        "cache": "explicite" if claude else "automatique",
        "reflexion_liee": id_.startswith("anthropic:"),
        "niveaux_reflexion": list(modele.get("niveaux_reflexion") or []),
        "origine": "catalogue",
    }
    if claude:  # Opus 5.5, Sonnet 5.5 et Fable refusent un choix d'outil forcé
        entree["choix_outil"] = False
    if modele.get("reflexion_defaut"):
        entree["reflexion_defaut"] = modele["reflexion_defaut"]
    # Spec 82 : un prix venu de la fiche n'est pas recopié : la fiche s'applique à la lecture du
    # manifeste, une copie figée masquerait la mise à jour du fichier livré.
    if not modele.get("prix_releve"):
        prix = modele.get("prix")
        if isinstance(prix, dict) and "entree" in prix and "sortie" in prix:
            entree["prix"] = dict(prix)
    return entree


def _lire_fichier_utilisateur(racine: Path) -> list[dict[str, Any]]:
    """Les entrées brutes de `modeles.json`, telles qu'écrites. Illisible : refus (on ne
    réécrit pas un fichier que l'utilisateur doit corriger)."""
    chemin = Path(racine) / modeles.NOM_FICHIER
    if not chemin.is_file():
        return []
    try:
        brut = lire_json(chemin)
        modeles.valider(brut)
    except (OSError, ValueError, RecursionError):
        raise ErreurProjet(
            "modeles.json est illisible ou invalide : corrige-le avant de changer les modèles actifs."
        ) from None
    return brut


def _copie_figee(racine: Path, brute: dict[str, Any]) -> bool:
    """Vrai si l'entrée de l'utilisateur ne diffère que par `actif` de celle de même `id` du
    manifeste livré, ou si son `id` est déclaré dans `connexions.json` : la déclaration fait foi,
    même changée depuis la copie."""
    if any(e["id"] == brute["id"] for e in connexions.entrees_du_manifeste(racine)):
        return True
    origine = next((e for e in modeles.livrees() if e["id"] == brute["id"]), None)
    if origine is None:
        return False
    entree = modeles.valider([brute])[0]
    entree.pop("actif", None)
    return entree == {k: v for k, v in origine.items() if k != "actif"}


def definir_modeles_actifs(racine: Path, fournisseur: object, actifs: object) -> dict[str, Any]:
    """Action `definir_modeles_actifs` : `actifs` est la liste complète des `id` actifs de ce
    fournisseur. Écrit dans `modeles.json` ; un refus n'écrit rien. Rend `modeles.lister`."""
    nom, _ = _verifier(racine, fournisseur)
    if not isinstance(actifs, list) or not all(isinstance(a, str) for a in actifs):
        raise ErreurProjet("`actifs` : une liste d'identifiants de modèles est attendue.")
    voulus = list(dict.fromkeys(actifs))
    prefixe = f"{nom}:"
    with _VERROU:
        du_catalogue = {m["id"]: m for m in lire(racine).get(nom, {}).get("modeles", [])}
        # Le défaut que seule sa fiche connaît n'est pas déclaré : coché, il s'écrit comme les autres,
        # sinon changer de modèle par défaut le désactiverait.
        entrees, _ = modeles.manifeste(racine)
        manifeste = {e["id"]: e for e in entrees if e.get("origine") != "fiche"}
        for id_ in voulus:
            if not id_.startswith(prefixe) or (id_ not in du_catalogue and id_ not in manifeste):
                raise ErreurProjet("Modèle inconnu du catalogue et du manifeste de ce fournisseur.")
            if du_catalogue.get(id_, {}).get("outils") is False:
                raise ErreurProjet(SANS_OUTILS)
        # Seuls les modèles que la rubrique montre se désactivent : ceux du catalogue gardé (sans
        # catalogue gardé, les modèles livrés du fournisseur). Une entrée écrite à la main, un
        # livré que l'API ne liste pas ou le modèle par défaut hors catalogue ne sont jamais touchés.
        perimetre = set(du_catalogue) or {
            e["id"] for e in modeles.livrees() if e["id"].startswith(prefixe)
        }
        defaut = config.MODEL
        if defaut in perimetre and defaut not in voulus:
            raise ErreurProjet("Le modèle par défaut du harnais ne se désactive pas.")

        ecrites = _lire_fichier_utilisateur(racine)
        nouvelles = [dict(e) for e in ecrites]
        index = {e["id"]: e for e in nouvelles}
        for id_ in voulus:
            if id_ in index:
                if index[id_].get("actif", True) is False:
                    if _copie_figee(racine, index[id_]):
                        # Elle masquerait les mises à jour du manifeste livré ou de la déclaration.
                        nouvelles.remove(index[id_])
                    else:
                        index[id_]["actif"] = True
            elif id_ not in manifeste:
                nouvelles.append(_entree_activee(du_catalogue[id_]))
        for id_, entree in manifeste.items():
            if id_ in perimetre and id_ not in voulus and modeles.est_actif(entree):
                if id_ in index:
                    index[id_]["actif"] = False
                else:
                    nouvelles.append({**entree, "actif": False})
        modeles.valider(nouvelles)
        if nouvelles != ecrites:
            ecrire_json(Path(racine) / modeles.NOM_FICHIER, nouvelles)
    return modeles.lister(racine)
