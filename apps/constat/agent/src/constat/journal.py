"""Spec 32 : journal local des corrections d'un projet (`journal.jsonl`).

Une ligne JSON par événement, ajoutée en fin de fichier : `{quand, type, fil, details}`. Le
journal ne porte aucune donnée du projet (ni valeur de cellule, ni SQL, ni texte de support, ni
message de l'utilisateur) : des identifiants, des codes, des chemins de textes et des comptes.
Seule exception : le `motif` d'un avis, écrit par l'utilisateur (300 caractères au plus).

Il n'entre jamais dans le contexte du modèle : aucune section de la tête ni de la queue ne le
lit. Un échec d'écriture est ignoré (`noter` ne lève jamais). Au-delà de `MAX_JOURNAL_MO`, le
fichier devient `journal.1.jsonl` (un seul ancien fichier gardé) et un nouveau commence.

Le `fil` d'un événement est celui de la conversation quand l'appel en vient : les outils du
modèle le lisent dans la configuration de l'exécution (`fil_courant`) et l'ouvrent pour la
durée de l'appel (`dans_le_fil`) ; hors d'un fil, il vaut `None`.
"""

import contextlib
import json
import re
import threading
from collections.abc import Iterator, Mapping, Sequence
from contextvars import ContextVar
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from langgraph.config import get_config

from constat import config

FICHIER = "journal.jsonl"
ANCIEN = "journal.1.jsonl"
FORMAT_QUAND = "%Y-%m-%dT%H:%M:%SZ"
FENETRE_JOURS = 30
MAX_DERNIERS = 50
MAX_MOTIF_AVIS = 300
AVIS = ("haut", "bas")
CIBLES = ("reponse", "support")
# Identifiant d'un message ou d'un fil (UUID, `run-…`, `lc_run--…`) : jamais un texte libre.
RE_IDENTIFIANT = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}")
# Événements dont on peut faire un cas témoin (un avis seulement s'il est bas).
TYPES_CAS = ("refus_support", "texte_reecrit", "avis")

_FIL: ContextVar[str | None] = ContextVar("constat_journal_fil", default=None)


# --- Écrire ------------------------------------------------------------------------------------


def fil_courant() -> str | None:
    """Le `thread_id` de l'exécution en cours (`get_config`), `None` hors d'un fil."""
    try:
        configurable = get_config().get("configurable") or {}
    except RuntimeError:
        return None
    fil = configurable.get("thread_id")
    return str(fil) if isinstance(fil, str | int) and str(fil) else None


@contextlib.contextmanager
def dans_le_fil(fil: str | None) -> Iterator[None]:
    """Les événements notés pendant le bloc (sans `fil` explicite) portent `fil`."""
    jeton = _FIL.set(fil)
    try:
        yield
    finally:
        _FIL.reset(jeton)


def _maintenant() -> datetime:
    return datetime.now(UTC)


_VERROU_ROTATION = threading.Lock()


def tourner(chemin: Path, ancien: str, seuil_mo: float) -> None:
    """Au-delà de `seuil_mo` Mo, `chemin` devient l'ancien fichier `ancien` (même dossier, un
    seul gardé). Taille relue sous un verrou du processus juste avant le remplacement : de deux
    écrivains qui ont vu le fichier au-dessus du seuil, le second trouve le nouveau fichier et
    n'écrase pas l'archive. Sert aussi à `usage.jsonl` (`modeles.noter_usage`). Ne lève pas."""
    with contextlib.suppress(OSError), _VERROU_ROTATION:
        if chemin.is_file() and chemin.stat().st_size > seuil_mo * 1024 * 1024:
            chemin.replace(chemin.with_name(ancien))


def _tourner(chemin: Path) -> None:
    """Au-delà de `MAX_JOURNAL_MO` (lu à l'appel), le journal devient l'ancien fichier."""
    tourner(chemin, ANCIEN, config.MAX_JOURNAL_MO)


def noter(dossier: Path, type: str, details: Mapping[str, Any], fil: str | None = None) -> None:
    """Ajoute l'événement `type` au journal du projet `dossier`. Ne lève jamais : un journal
    inécrivable (dossier, lecture seule, disque plein) ne change rien à l'action qui note."""
    try:
        evenement = {
            "quand": _maintenant().strftime(FORMAT_QUAND),
            "type": type,
            "fil": fil if fil is not None else _FIL.get(),
            "details": dict(details),
        }
        ligne = json.dumps(evenement, ensure_ascii=False)
        chemin = Path(dossier) / FICHIER
        _tourner(chemin)
        with chemin.open("a", encoding="utf-8") as f:
            f.write(ligne + "\n")
    except Exception:
        return


def noter_decision(racine: Path, id_projet: str, decision: str) -> None:
    """La décision de l'utilisateur sur `memoriser` (`approuvee` ou `refusee`), avec le fil de
    l'exécution ; jamais le texte de la note. Projet inconnu : rien."""
    from constat.projets import ErreurProjet, projet_existant

    try:
        dossier = projet_existant(racine, id_projet)
    except (ErreurProjet, OSError):
        return
    noter(dossier, "note", {"decision": decision}, fil=fil_courant())


# --- Lire --------------------------------------------------------------------------------------


def _lignes(chemin: Path) -> list[str]:
    try:
        return chemin.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:  # absent, ou un dossier à sa place
        return []


def _evenement(ligne: str) -> dict[str, Any] | None:
    """L'événement d'une ligne, ou `None` pour une ligne illisible (écriture coupée)."""
    try:
        brut = json.loads(ligne)
    except ValueError:
        return None
    if not isinstance(brut, dict) or not isinstance(brut.get("type"), str):
        return None
    details = brut.get("details")
    fil = brut.get("fil")
    return {
        "quand": brut.get("quand") if isinstance(brut.get("quand"), str) else "",
        "type": brut["type"],
        "fil": fil if isinstance(fil, str) else None,
        "details": details if isinstance(details, dict) else {},
    }


def evenements(dossier: Path) -> list[dict[str, Any]]:
    """Les événements de l'ancien fichier puis du journal, dans l'ordre du fichier (le plus
    ancien d'abord) ; une ligne illisible est sautée."""
    lus = []
    for nom in (ANCIEN, FICHIER):
        for ligne in _lignes(Path(dossier) / nom):
            if ligne.strip() and (evenement := _evenement(ligne)) is not None:
                lus.append(evenement)
    return lus


def _date(evenement: Mapping[str, Any]) -> datetime | None:
    try:
        return datetime.strptime(evenement["quand"], FORMAT_QUAND).replace(tzinfo=UTC)
    except (KeyError, TypeError, ValueError):
        return None


def _entier(valeur: Any) -> int:
    return valeur if isinstance(valeur, int) and not isinstance(valeur, bool) else 0


def _part(numerateur: int, denominateur: int) -> float:
    return numerateur / denominateur if denominateur else 0


def compteurs(liste: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Les compteurs de la rubrique « Journal » sur `liste` (dans l'ordre du fichier).

    Refus au premier essai : un `refus_support` suivi, dans le même fil (connu), d'un `support` ;
    chaque support publié compte une fois chacun des motifs refusés depuis le support précédent
    de son fil. Part rapportée aux supports publiés. Une part sans dénominateur vaut 0."""
    par_type: dict[str, list[Mapping[str, Any]]] = {}
    for e in liste:
        par_type.setdefault(e["type"], []).append(e)
    reussies = len(par_type.get("requete", []))
    refusees = len(par_type.get("refus_requete", []))
    publies = par_type.get("support", [])
    en_attente: dict[str, set[str]] = {}
    premiers: dict[str, int] = {}
    for e in liste:
        fil = e.get("fil")
        if not isinstance(fil, str):
            continue
        if e["type"] == "refus_support":
            motif = e["details"].get("motif")
            if isinstance(motif, str) and motif:
                en_attente.setdefault(fil, set()).add(motif)
        elif e["type"] == "support":
            for motif in sorted(en_attente.pop(fil, set())):
                premiers[motif] = premiers.get(motif, 0) + 1
    textes = sum(
        len(e["details"]["chemins"])
        for e in par_type.get("texte_reecrit", [])
        if isinstance(e["details"].get("chemins"), list)
    )
    certifies = sum(1 for e in publies if _entier(e["details"].get("certifiees")) > 0)
    avis = [e["details"].get("avis") for e in par_type.get("avis", [])]
    return {
        "requetes": reussies + refusees,
        "refus_requetes": refusees,
        "part_refus_requetes": _part(refusees, reussies + refusees),
        "supports": len(publies),
        "part_refus_premier_essai": {m: _part(n, len(publies)) for m, n in premiers.items()},
        "textes_reecrits": textes,
        "textes_reecrits_par_support": _part(textes, len(publies)),
        "part_supports_certifies": _part(certifies, len(publies)),
        "avis_hauts": avis.count("haut"),
        "avis_bas": avis.count("bas"),
    }


def lire(racine: Path, id_projet: str) -> dict[str, Any]:
    """`{trente_jours, depuis_le_debut, derniers}` : les compteurs, calculés à la lecture sur
    les deux fichiers, et les 50 derniers événements, du plus récent au plus ancien."""
    from constat.projets import projet_existant  # import différé : `projets` importe ce module

    tous = evenements(projet_existant(racine, id_projet))
    depuis = _maintenant() - timedelta(days=FENETRE_JOURS)
    recents = [e for e in tous if (d := _date(e)) is not None and d >= depuis]
    return {
        "trente_jours": compteurs(recents),
        "depuis_le_debut": compteurs(tous),
        "derniers": list(reversed(tous[-MAX_DERNIERS:])),
    }


# Spec 42 : les six décisions des batteries Jev, plus la composition d'un graphique (spec 56) et
# le gabarit d'une diapositive (spec 78), la trame d'un tableau de bord (spec 112), et le plus
# d'écarts rendus par décision.
DECISIONS_JEV = (
    "nature",
    "a_enregistrer",
    "doublon",  # spec 114
    "skill",
    "sensible",
    "role",
    "additivite",
    "composition",
    "gabarit",
    "composition_demandee",
    "repetition_demandee",
    "trame",
)
MAX_ECARTS_JEV = 200


def _accord_jev(decision: str, details: dict[str, Any]) -> bool:
    """`reponse` dit ce que le code a fait. Pour `nature`, le code ne distingue que « ouvre le
    support » (`code` vaut `support`) de « n'y touche pas » (`autre`) : l'accord est binaire,
    support et retouche d'un côté, le reste de l'autre."""
    reponse, code = details.get("reponse"), details.get("code")
    if decision == "nature":
        return (reponse in ("support", "retouche")) == (code == "support")
    return reponse == code


def lire_decisions_jev(racine: Path, id_projet: str) -> dict[str, dict[str, Any]]:
    """Par décision Jev, `{reponses, part_accords, ecarts}` : le nombre de réponses journalisées
    (événements `jev`), la part de celles qui disent ce que le code a fait (`reponse` égale à
    `code`, 0 sans réponse) et les écarts, du plus récent au plus ancien, `{cible, reponse,
    probabilite}` (jamais une valeur : `cible` est un nom de colonne ou `message`)."""
    from constat.projets import projet_existant  # import différé : `projets` importe ce module

    sortie: dict[str, dict[str, Any]] = {
        d: {"reponses": 0, "part_accords": 0, "ecarts": []} for d in DECISIONS_JEV
    }
    accords: dict[str, int] = dict.fromkeys(DECISIONS_JEV, 0)
    for evenement in evenements(projet_existant(racine, id_projet)):
        details = evenement["details"]
        decision = details.get("decision")
        if evenement["type"] != "jev" or not isinstance(decision, str) or decision not in sortie:
            continue
        sortie[decision]["reponses"] += 1
        if _accord_jev(decision, details):
            accords[decision] += 1
        else:
            sortie[decision]["ecarts"].append(
                {
                    "cible": details.get("cible"),
                    "reponse": details.get("reponse"),
                    "probabilite": details.get("probabilite"),
                }
            )
    for decision, entree in sortie.items():
        if entree["reponses"]:
            entree["part_accords"] = accords[decision] / entree["reponses"]
        entree["ecarts"] = list(reversed(entree["ecarts"][-MAX_ECARTS_JEV:]))
    return sortie


# --- Avis de l'utilisateur ---------------------------------------------------------------------


def _identifiant(valeur: Any, nom: str, requis: bool) -> str | None:
    from constat.projets import ErreurProjet

    if valeur is None or valeur == "":
        if requis:
            raise ErreurProjet(f"Avis refusé : {nom} manquant.")
        return None
    if not isinstance(valeur, str) or not RE_IDENTIFIANT.fullmatch(valeur):
        raise ErreurProjet(f"Avis refusé : {nom} invalide (un identifiant est attendu).")
    return valeur


def donner_avis(
    racine: Path,
    id_projet: str,
    fil: Any,
    message: Any,
    avis: Any,
    motif: Any,
    cible: Any,
    support: Any = None,
    version: Any = None,
) -> dict[str, Any]:
    """Note un avis de l'utilisateur (`haut` ou `bas`) sur une réponse (`message` : son
    identifiant) ou sur une version de support (`support`, `version`). Un avis `bas` exige un
    motif ; un motif ne dépasse pas 300 caractères. Un refus lève `ErreurProjet` et n'écrit rien.
    Rend les `details` notés."""
    from constat.projets import RE_PROJET, ErreurProjet, projet_existant

    dossier = projet_existant(racine, id_projet)
    if avis not in AVIS:
        raise ErreurProjet("Avis refusé : l'avis vaut haut ou bas.")
    if cible not in CIBLES:
        raise ErreurProjet("Avis refusé : la cible vaut reponse ou support.")
    motif = "" if motif is None else motif
    if not isinstance(motif, str):
        raise ErreurProjet("Avis refusé : le motif doit être un texte.")
    if len(motif) > MAX_MOTIF_AVIS:
        raise ErreurProjet(f"Avis refusé : le motif tient en {MAX_MOTIF_AVIS} caractères au plus.")
    if avis == "bas" and not motif.strip():
        raise ErreurProjet("Avis refusé : un avis bas demande un motif.")
    fil = _identifiant(fil, "fil", requis=False)
    message = _identifiant(message, "message", requis=cible == "reponse")
    details: dict[str, Any] = {"avis": avis, "motif": motif, "message": message, "cible": cible}
    if cible == "support":
        if not isinstance(support, str) or not RE_PROJET.fullmatch(support):
            raise ErreurProjet("Avis refusé : support manquant ou invalide.")
        if not isinstance(version, int) or isinstance(version, bool) or version < 1:
            raise ErreurProjet("Avis refusé : version du support manquante ou invalide.")
        if not (dossier / "supports" / support / f"v{version}").is_dir():
            raise ErreurProjet(f"Avis refusé : version inconnue ({support}, v{version}).")
        details |= {"support": support, "version": version}
    noter(dossier, "avis", details, fil=fil)
    return details


# --- Cas témoin --------------------------------------------------------------------------------


def peut_en_faire_un_cas(evenement: Any) -> bool:
    """Un refus de support, un texte réécrit ou un avis bas."""
    if not isinstance(evenement, dict) or not isinstance(evenement.get("details"), dict):
        return False
    type_ = evenement.get("type")
    if type_ == "avis":
        return evenement["details"].get("avis") == "bas"
    return type_ in TYPES_CAS


def _chemin_libre(dossier_cas: Path, jour: str) -> Path:
    n = 1
    while (dossier_cas / f"{jour}-{n}.json").exists():
        n += 1
    return dossier_cas / f"{jour}-{n}.json"


def exporter_cas(racine: Path, id_projet: str, evenement: Any) -> str:
    """Écrit `cas/<AAAA-MM-JJ>-<n>.json` (n à partir de 1, jamais un cas écrasé) : ce qu'il faut
    pour rejouer l'événement (sources et empreintes, motif, demande de la version pour un texte
    réécrit ou un avis sur un support). Rend le chemin relatif au projet. Un événement d'un
    autre type est refusé (`ErreurProjet`) avant toute écriture.

    Le cas contient des textes du projet (la demande) : il reste dans le projet, c'est
    l'utilisateur qui le relit et le porte vers les evals."""
    from constat import projets, supports
    from constat.projets import ErreurProjet

    dossier = projets.projet_existant(racine, id_projet)
    if not peut_en_faire_un_cas(evenement):
        raise ErreurProjet(
            "Cas témoin refusé : seuls un refus de support, un texte réécrit ou un avis bas "
            "en font un."
        )
    details: dict[str, Any] = evenement["details"]
    type_ = evenement["type"]
    sources = {
        table: profil.get("empreinte")
        for table, profil in projets.profils_des_sources(dossier).items()
        if isinstance(profil, dict)
    }
    cas: dict[str, Any] = {
        "type": type_,
        "quand": evenement.get("quand"),
        "fil": evenement.get("fil"),
        "motif": details.get("motif") if type_ != "texte_reecrit" else "texte_reecrit",
        "sources": sources,
        "details": details,
    }
    # `lire_rejeu` valide l'id du support et la version (venus de l'interface) avant tout chemin.
    support: Any = details.get("support")
    version: Any = details.get("version")
    if type_ == "texte_reecrit":
        # Sans la demande de la version, le cas n'est pas rejouable : refusé.
        _, rejeu = supports.lire_rejeu(racine, id_projet, support, version)
        cas["demande"] = rejeu.get("demande")
    elif details.get("cible") == "support":
        # Avis sur un support : la demande s'il y en a une (version sans `rejeu.json` : sans).
        with contextlib.suppress(ErreurProjet):
            _, rejeu = supports.lire_rejeu(racine, id_projet, support, version)
            cas["demande"] = rejeu.get("demande")
    dossier_cas = dossier / "cas"
    dossier_cas.mkdir(exist_ok=True)
    jour = _maintenant().date().isoformat()
    while True:
        chemin = _chemin_libre(dossier_cas, jour)
        try:
            with chemin.open("x", encoding="utf-8") as f:
                json.dump(cas, f, ensure_ascii=False, indent=2)
            break
        except FileExistsError:
            continue
    return f"cas/{chemin.name}"
