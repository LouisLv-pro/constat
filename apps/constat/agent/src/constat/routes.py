"""Routes des clés d'API (spec 59, décision 0018), montées par `http.app` de `langgraph.json`.

`PUT /constat/cles/{nom}` (corps `{"valeur": "…"}`) enregistre une clé, `DELETE` la retire. Elles
rendent `{presente, source, fin}`. Un refus rend `{"erreur": "<message fixe>"}` : jamais la valeur
reçue. La clé ne passe par aucun run, aucun état, aucune trace. Tout le reste reste dans les
graphes. Spec 72 : la liste blanche est calculée à chaque requête, et
`POST /constat/fournisseurs/essai` teste une clé ou une adresse sans rien garder. Spec 84
(décision 0025) : `GET /constat/exemple-riche/progression` lit la progression de la création de
l'exemple riche, hors de la file des runs. Spec 96 (décision 0030) :
`POST /constat/projet/lecture` sert les lectures du graphe `projet`, hors de la même file. Spec 104
(décision 0034) : `POST /constat/projet/geste` écrit de même les gestes de rangement. Spec 108
(décision 0035) : `/constat/langsmith/…` choisit la région du compte et vérifie la clé.
"""

import asyncio
import contextlib
import os
import re
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from constat import (
    catalogue,
    cles,
    config,
    connexions,
    envoi_traces,
    file_reactive,
    fournisseurs,
    graphe_projet,
    projets,
    requetes,
)

# Même règle que le CORS de `langgraph.json` : une page de ce poste, port libre.
ORIGINE_LOCALE = re.compile(r"http://(localhost|127\.0\.0\.1)(:\d+)?")

ORIGINE_REFUSEE = "Origine refusée : seule l'interface de ce poste peut gérer les clés."
CORPS_INVALIDE = 'Corps invalide : un objet JSON {"valeur": "…"} est attendu.'
CORPS_ESSAI_INVALIDE = (
    'Corps invalide : un objet JSON {"fournisseur": "…"} ou {"adresse": "…"}, et "valeur" '
    "facultative, est attendu."
)
LECTURE_INVALIDE = "Demande invalide : une action de lecture du projet est attendue."
GESTE_INVALIDE = "Demande invalide : un geste de rangement du projet est attendu."
PAR_LA_FILE = "Cette lecture doit passer par la file des runs."
REGION_NON_ECRITE = "Région non enregistrée : le disque a refusé l'écriture."
TAILLE_MAX_CORPS = 4096  # une clé fait 512 caractères au plus
TAILLE_MAX_LECTURE = 64 * 1024  # spec 112 : une longue sélection dans un filtre
CODES = {
    cles.NOM_INCONNU: 404,
    cles.VALEUR_REFUSEE: 422,
    cles.TROUSSEAU_INDISPONIBLE: 503,
}


def _refus(message: str, code: int) -> JSONResponse:
    return JSONResponse({"erreur": message}, status_code=code)


def _origine_refusee(request: Request) -> bool:
    origine = request.headers.get("origin")
    return origine is not None and ORIGINE_LOCALE.fullmatch(origine) is None


async def _nom_connu(nom: str) -> bool:
    """Liste blanche calculée à chaque requête (spec 72) ; elle lit `fournisseurs.json` : hors
    de la boucle."""
    return nom in await asyncio.to_thread(cles.noms)


async def _poser(request: Request) -> JSONResponse:
    nom = request.path_params["nom"]
    if _origine_refusee(request):
        return _refus(ORIGINE_REFUSEE, 403)
    if not await _nom_connu(nom):
        return _refus(cles.NOM_INCONNU, 404)
    taille = request.headers.get("content-length", "")
    if not taille.isdigit() or int(taille) > TAILLE_MAX_CORPS:
        return _refus(CORPS_INVALIDE, 422)
    try:
        corps: Any = await request.json()
    except Exception:  # le message de l'analyseur JSON peut citer le texte reçu
        corps = None
    if not isinstance(corps, dict) or not isinstance(corps.get("valeur"), str):
        return _refus(CORPS_INVALIDE, 422)
    return await _appeler(cles.enregistrer, nom, corps["valeur"])


async def _retirer(request: Request) -> JSONResponse:
    nom = request.path_params["nom"]
    if _origine_refusee(request):
        return _refus(ORIGINE_REFUSEE, 403)
    if not await _nom_connu(nom):
        return _refus(cles.NOM_INCONNU, 404)
    return await _appeler(cles.retirer, nom)


async def _corps(request: Request, taille_max: int = TAILLE_MAX_CORPS) -> Any:
    """Le corps JSON borné, `None` s'il est absent, trop gros ou illisible."""
    taille = request.headers.get("content-length", "")
    if not taille.isdigit() or int(taille) > taille_max:
        return None
    try:
        return await request.json()
    except Exception:  # le message de l'analyseur JSON peut citer le texte reçu
        return None


# Spec 72 : `POST /constat/fournisseurs/essai`, corps `{"fournisseur": id}` (natif ou préréglage)
# ou `{"adresse": "…"}` (personnalisé), `"valeur"` facultative. Appelle la liste des modèles, sans
# redirection ; rend `{"modeles": n}` ou `{"erreur": classe, "message": phrase fixe}`. Rien n'est
# gardé ; jamais la valeur reçue, ni ici ni dans un journal. Un commentaire, pas une docstring :
# le serveur lit la docstring d'une route comme du YAML (schéma OpenAPI) et journalise l'échec.
async def _essai(request: Request) -> JSONResponse:
    if _origine_refusee(request):
        return _refus(ORIGINE_REFUSEE, 403)
    corps = await _corps(request)
    if not isinstance(corps, dict):
        return _refus(CORPS_ESSAI_INVALIDE, 422)
    valeur, fournisseur = corps.get("valeur"), corps.get("fournisseur")
    adresse = corps.get("adresse")
    if valeur is not None and (not isinstance(valeur, str) or not cles.valeur_valide(valeur)):
        return _refus(cles.VALEUR_REFUSEE, 422)
    if (fournisseur is None) == (adresse is None):
        return _refus(CORPS_ESSAI_INVALIDE, 422)
    if adresse is not None:
        try:
            propre = connexions.valider_adresse(adresse)
        except ValueError:
            return _refus(fournisseurs.REFUS_ADRESSE, 422)
        nombre, classe = await catalogue.essayer("essai", (valeur or "").strip(), propre)
    else:
        entree = fournisseurs.REGISTRE.get(fournisseur) if isinstance(fournisseur, str) else None
        if entree is None:
            return _refus(fournisseurs.REFUS_INCONNU, 404)
        variable = entree["variable_cle"]
        cle = (valeur or "").strip() or (os.environ.get(variable, "").strip() if variable else "")
        if variable and not cle:
            classe, nombre = "cle_absente", None
        elif entree["sorte"] == "natif":
            nombre, classe = await catalogue.essayer(entree["id"], cle)
        else:
            nombre, classe = await catalogue.essayer(entree["id"], cle, entree["adresse"])
    if classe is not None:
        message = catalogue.MESSAGES_ECHEC.get(classe, catalogue.MESSAGE_ILLISIBLE)
        return JSONResponse({"erreur": classe, "message": message})
    return JSONResponse({"modeles": nombre})


# Spec 108, décision 0035 : `PUT /constat/langsmith/region`, corps `{"region": id}`, garde la région
# du compte ; `POST /constat/langsmith/essai` demande à LangSmith s'il accepte la clé en usage, par un
# envoi vide. Les deux rendent `envoi_traces.etat()`. Un commentaire, pas une docstring (voir `_essai`).
async def _region_langsmith(request: Request) -> JSONResponse:
    if _origine_refusee(request):
        return _refus(ORIGINE_REFUSEE, 403)
    corps = await _corps(request)
    region = corps.get("region") if isinstance(corps, dict) else None
    try:
        return JSONResponse(
            await asyncio.to_thread(envoi_traces.definir_region, Path(config.DATA_DIR), region)
        )
    except projets.ErreurProjet as erreur:
        return _refus(str(erreur), 422)
    except OSError:
        return _refus(REGION_NON_ECRITE, 503)


async def _essai_langsmith(request: Request) -> JSONResponse:
    if _origine_refusee(request):
        return _refus(ORIGINE_REFUSEE, 403)
    return JSONResponse(await asyncio.to_thread(envoi_traces.verifier))


async def _appeler(fonction: Any, *args: str) -> JSONResponse:
    """`keyring` est synchrone : hors de la boucle, dans un fil."""
    try:
        return JSONResponse(await asyncio.to_thread(fonction, *args))
    except cles.ErreurCle as erreur:
        return _refus(erreur.message, CODES.get(erreur.message, 422))


# Spec 84, décision 0025 : `{"texte": str | None}`, le dernier texte de progression de la création
# de l'exemple riche. Hors de la file des runs : sous `langgraph dev`, un run de lecture attendrait
# la fin de la création. Un commentaire, pas une docstring (voir `_essai`).
async def _progression(request: Request) -> JSONResponse:
    if _origine_refusee(request):
        return _refus(ORIGINE_REFUSEE, 403)
    lu = await asyncio.to_thread(projets.lire_progression_exemple_riche, Path(config.DATA_DIR))
    return JSONResponse(lu)


def _sources_lues(demande: dict[str, Any]) -> object:
    """Spec 112 : l'état des fichiers que recalcule un tableau de bord. L'ancien contrat avec les
    nouvelles données laisserait sortir une valeur que le nouveau masque."""
    projet = demande.get("projet")
    if demande.get("action") != "lire_tableau_de_bord" or not isinstance(projet, str):
        return None  # un projet mal écrit : l'action le dira
    try:
        dossier = projets.projet_existant(Path(config.DATA_DIR), projet)
    except projets.ErreurProjet:
        return None  # de même
    return requetes._etat_des_sources(dossier)


# Spec 96, décision 0030 : corps `{"action": "…", …}`, une action de `graphe_projet.LECTURES`. Rend
# `{ok, erreur, resultat}` comme le graphe `projet`, sans attendre la file des runs. 409 : la lecture
# devait écrire, un fichier n'a pas pu être lu, ou le résultat n'a pas de forme JSON (`NaN`) ;
# l'interface repasse par la file. Spec 112 : de même si une source a changé pendant qu'un tableau de
# bord se calculait. Un commentaire, pas une docstring (voir `_essai`).
async def _lecture(request: Request) -> JSONResponse:
    if _origine_refusee(request):
        return _refus(ORIGINE_REFUSEE, 403)
    demande = await _corps(request, TAILLE_MAX_LECTURE)
    if not graphe_projet.est_lecture(demande):
        return _refus(LECTURE_INVALIDE, 422)
    # Sans effet si c'est déjà fait : la première lecture peut précéder tout run (spec 59).
    await asyncio.to_thread(cles.charger)
    try:
        avant = await asyncio.to_thread(_sources_lues, demande)
        with projets.lecture_seule():
            sortie = await graphe_projet.executer(Path(config.DATA_DIR), demande)
        if await asyncio.to_thread(_sources_lues, demande) != avant:
            return _refus(PAR_LA_FILE, 409)
        # Fichier absent ou illisible : peut-être lu entre deux fichiers d'une même écriture.
        if sortie["erreur"] == graphe_projet.ERREUR_GENERIQUE:
            return _refus(PAR_LA_FILE, 409)
        return JSONResponse(sortie)
    except (projets.EcritureHorsDeLaFile, TypeError, ValueError):
        return _refus(PAR_LA_FILE, 409)


# Spec 104, décision 0034 : corps `{"action": "…", …}`, une action de `graphe_projet.GESTES`. Même
# réponse que le graphe `projet`. Un commentaire, pas une docstring (voir `_essai`).
async def _geste(request: Request) -> JSONResponse:
    if _origine_refusee(request):
        return _refus(ORIGINE_REFUSEE, 403)
    demande = await _corps(request)
    if not graphe_projet.est_geste(demande):
        return _refus(GESTE_INVALIDE, 422)
    return JSONResponse(await graphe_projet.executer(Path(config.DATA_DIR), demande))


@contextlib.asynccontextmanager
async def lifespan(_: Starlette) -> AsyncIterator[None]:
    """Les clés du trousseau sont posées avant le premier modèle (lecture hors de la boucle). La file
    des runs est branchée avant son premier regard (spec 104). Traçage actif : LangSmith est interrogé
    en arrière-plan, pour que le diagnostic sache avant la première question (spec 108)."""
    await asyncio.to_thread(cles.charger)
    file_reactive.brancher()
    if connexions.tracage_actif():
        envoi_traces.verifier_au_demarrage()
    yield


app = Starlette(
    routes=[
        Route("/constat/cles/{nom}", _poser, methods=["PUT"]),
        Route("/constat/cles/{nom}", _retirer, methods=["DELETE"]),
        Route("/constat/fournisseurs/essai", _essai, methods=["POST"]),
        Route("/constat/langsmith/region", _region_langsmith, methods=["PUT"]),
        Route("/constat/langsmith/essai", _essai_langsmith, methods=["POST"]),
        Route("/constat/exemple-riche/progression", _progression, methods=["GET"]),
        Route("/constat/projet/lecture", _lecture, methods=["POST"]),
        Route("/constat/projet/geste", _geste, methods=["POST"]),
    ],
    lifespan=lifespan,
)
