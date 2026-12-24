"""`evh run import`, many times in one process: the same operation body the command runs (`ops.registry.OPS`), without
a process start for each. `python tests/_foreign_import.py spec.json` in the project's environment (EVAL_HOME, EVAL_STORE);
spec.json is a list of the command's inputs. Used by `_foreign.py`, which makes a few of its runs with the command itself."""

import contextlib
import functools
import io
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from evaluation_harness import _events, _fingerprint
from evaluation_harness.model.entity import Problem
from evaluation_harness.ops.registry import OPS

# The hash of the harness code is the same for every call of this process, and takes 0.4 s to work out each time.
_fingerprint.harness_code_sha256 = functools.cache(_fingerprint.harness_code_sha256)

# run-import is a typed job: its core answers a dict, and refuses with a Problem (`Op.run_job`)
for spec in json.loads(Path(sys.argv[1]).read_text(encoding="utf-8")):
    try:
        with contextlib.redirect_stdout(io.StringIO()), _events.to(io.StringIO()):
            OPS["run-import"].run_job(spec)
    except Problem as exc:
        sys.exit(f"import-run {spec.get('run_id')}: {exc.kind}: {exc}")
