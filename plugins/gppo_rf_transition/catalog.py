"""Read-only browsing of the active KiCad footprint libraries."""

import json
import os
from pathlib import Path
import re

import pcbnew

from .model import RFError
from .native import _child, _sexpr


PIN_TYPE_LABELS = {"SMD": "SMD", "PTH": "Through-hole"}
_DEFAULT_SIGNAL = re.compile(r'\(pad\s+(?:"1"|1)\s')


def default_pin_type(path):
    """Index a footprint by the unique origin pad with the default signal ID."""
    try:
        text = path.read_text(encoding="utf-8-sig")
        if not _DEFAULT_SIGNAL.search(text):
            return None
        root = _sexpr(text)
        pins = [node for node in root if isinstance(node, list) and len(node) > 2
                and node[0] == "pad" and node[1] == "1"]
        if len(pins) != 1:
            return None
        pad = pins[0]
        at = _child(pad, "at")
        if at is None or len(at) < 3 or float(at[1]) != 0 or float(at[2]) != 0:
            return None
        return {"smd": "SMD", "thru_hole": "PTH"}.get(pad[2])
    except (OSError, TypeError, ValueError):
        return None


def _field(row, name):
    value = _child(row, name)
    return value[1] if value and len(value) > 1 else ""


def _library_table(table, scope, expand, overrides, visited, findings):
    table = table.resolve()
    if table in visited or not table.is_file():
        return {}
    visited.add(table)
    try:
        root = _sexpr(table.read_text(encoding="utf-8-sig"))
        if not root or root[0] != "fp_lib_table":
            raise RFError("expected a footprint library table")
    except (OSError, ValueError) as error:
        findings.append(f"{table}: {error}")
        return {}

    libraries = {}
    states = overrides.get(str(table), {})
    if not isinstance(states, dict):
        states = {}
    for row in root[1:]:
        if not isinstance(row, list) or not row or row[0] != "lib":
            continue
        nickname, kind, uri = (_field(row, key) for key in ("name", "type", "uri"))
        if not nickname or not kind or not uri:
            continue
        state = states.get(nickname, {})
        if any(_child(row, flag) is not None for flag in ("disabled", "hidden")) or (
            isinstance(state, dict) and (state.get("disabled") or state.get("hidden"))
        ):
            continue
        path = Path(expand(uri))
        if not path.is_absolute():
            path = table.parent / path
        if kind.casefold() == "table":
            libraries.update(_library_table(path, scope, expand, overrides, visited, findings))
        elif kind.casefold() == "kicad" and path.suffix.casefold() == ".pretty":
            libraries[nickname] = path, scope
    return libraries


def connector_catalog():
    """Return {(KiCad library ID, path): scope} and any unreadable table findings."""
    settings = Path(pcbnew.SETTINGS_MANAGER.GetUserSettingsPath())
    board = pcbnew.GetBoard()
    project = board.GetProject() if board else None
    board_file = board.GetFileName() if board else ""
    project_dir = Path(board_file).resolve().parent if board_file else None

    try:
        config = json.loads((settings / "kicad_common.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        config = {}
    overrides = config.get("libraries", {}).get("overrides", {})
    variables = {**config.get("environment", {}).get("vars", {}), **os.environ}
    if project_dir is not None:
        variables["KIPRJMOD"] = str(project_dir)

    def expand(uri):
        if project is not None:
            return str(pcbnew.ResolveUriByEnvVars(uri, project))
        # ResolveUriByEnvVars requires a live PROJECT in KiCad's Python binding.
        return re.sub(r"\$\{([^}]+)\}", lambda match: variables.get(match[1], match[0]), uri)

    findings = []
    libraries = _library_table(settings / "fp-lib-table", "Global", expand, overrides, set(), findings)
    if project_dir is not None:
        project_table = project_dir / "fp-lib-table"
        libraries.update(_library_table(project_table, "Project", expand, overrides, set(), findings))

    parts = {}
    for nickname, (directory, scope) in libraries.items():
        for source in directory.glob("*.kicad_mod"):
            if source.is_file():
                parts[(f"{nickname}:{source.stem}", source)] = scope
    return parts, findings
