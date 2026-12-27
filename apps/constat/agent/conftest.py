"""Chargé avant `evals/` et `tests/` (qui font `from constat import config` dès la collecte).

Spec 62 : `config` lit `$CONSTAT_DATA_DIR/reglages.json` à l'import. Sans variable, ce serait le
vrai `~/.constat` de l'utilisateur : un dossier temporaire neuf, avant le premier import.
Conséquence : les evals n'appliquent pas les réglages enregistrés dans l'app, seulement les
variables `CONSTAT_<NOM>`.
"""

import atexit
import os
import shutil
import tempfile

if not os.environ.get("CONSTAT_DATA_DIR"):
    _donnees_de_test = tempfile.mkdtemp(prefix="constat-tests-")
    os.environ["CONSTAT_DATA_DIR"] = _donnees_de_test
    atexit.register(shutil.rmtree, _donnees_de_test, ignore_errors=True)
