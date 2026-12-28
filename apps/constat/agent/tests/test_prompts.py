"""Prompt système de l'agent : ce que les specs lui imposent d'y dire ou de ne pas y dire."""

import re

from constat.prompts import SYSTEM_PROMPT

# Spec 23 : le prompt nomme les deux blocs de données, sans s'allonger (2429). Spec 80 : le bloc
# « Forme du support » l'allonge ; le plafond suit, la garde du contexte fixe suit la décision 0036.
# Spec 92 : le paragraphe « Enregistrer » remplace « Mémoire » (3217), plafond relevé à 3250.
# Spec 109 : montrer avec `afficher`, un seul graphique, et quand s'en abstenir (3569), plafond
# relevé à 3600.
# Spec 112 : la section « Tableau de bord » (4117), plafond relevé à 4150.
# Spec 115 : lire une analyse avec `relire` (4247), plafond relevé à 4250.
_PLAFOND_LONGUEUR_PROMPT = 4250
_PHRASE_DES_DEUX_BLOCS = "Les blocs contexte_projet et contexte_tour"
_ANCIENNE_PHRASE = "Le bloc contexte_projet (en tête des messages, mémoire comprise)"


def test_le_prompt_nomme_les_deux_blocs_sans_s_allonger():
    # Bug attrapé : le prompt qui ne parle que de contexte_projet (la queue ne serait pas lue
    # comme une donnée), ou une phrase ajoutée au lieu d'être remplacée.
    assert _PHRASE_DES_DEUX_BLOCS in SYSTEM_PROMPT
    assert _ANCIENNE_PHRASE not in SYSTEM_PROMPT
    assert len(SYSTEM_PROMPT) <= _PLAFOND_LONGUEUR_PROMPT


def test_le_prompt_demande_d_ecrire_les_nombres_en_chiffres():
    # Relecture R5 : une même phrase (sans point ni saut de ligne) associe « nombres » et
    # « en chiffres ».
    phrases = re.split(r"[.\n]", SYSTEM_PROMPT)

    assert any(
        re.search(r"\bnombres\b", phrase, re.IGNORECASE)
        and re.search(r"\ben chiffres\b", phrase, re.IGNORECASE)
        for phrase in phrases
    ), SYSTEM_PROMPT


def test_le_prompt_systeme_ne_dit_rien_de_la_decomposition():
    # Spec 37. Bug attrapé : consigne de décomposition ajoutée au prompt système au lieu du
    # skill et de la queue.
    assert "pourquoi" not in SYSTEM_PROMPT.lower()
    assert "décomposition" not in SYSTEM_PROMPT.lower()
