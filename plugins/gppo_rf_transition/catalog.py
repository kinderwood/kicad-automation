"""Read-only browsing of the active KiCad footprint libraries."""

from dataclasses import dataclass
from functools import lru_cache, partial
import json
import logging
import os
from pathlib import Path
import re

import pcbnew

from .model import RFError
from .native import _child, _sexpr


@dataclass(frozen=True)
class ConnectorPart:
    path: Path
    library: str
    name: str
    pin_type: str
    pads: tuple

    @property
    def library_id(self):
        return f"{self.library}:{self.name}"


@lru_cache(maxsize=32768)
def _pad_summary(path, mtime_ns, size):
    """Use file metadata for cache invalidation. Selection rechecks the source."""
    root = _sexpr(path.read_text(encoding="utf-8-sig"))
    numbers = {}
    center = []
    for node in root:
        if not isinstance(node, list) or len(node) < 4 or node[0] != "pad":
            continue
        number, kind = node[1:3]
        if not number or kind not in ("thru_hole", "smd", "connect"):
            continue
        numbers.setdefault(number, None)
        at = _child(node, "at")
        if at and len(at) >= 3 and float(at[1]) == 0 and float(at[2]) == 0:
            center.append((number, kind))
    # A conventional pin 1 can disambiguate coincident pad anchors. This
    # readout never changes the user's signal or ground assignment.
    signal = [kind for number, kind in center if number == "1"]
    if len(signal) != 1:
        signal = [kind for _, kind in center]
    kind = {"smd": "SMD", "thru_hole": "Through-hole"}.get(signal[0]) if len(signal) == 1 else None
    return kind or "—", tuple(numbers)


def _parts(nickname, directory, cancelled):
    parts = []
    for source in directory.glob("*.kicad_mod"):
        if cancelled.is_set():
            break
        if not source.is_file():
            continue
        try:
            stat = source.stat()
            pin_type, pads = _pad_summary(source, stat.st_mtime_ns, stat.st_size)
        except (OSError, ValueError, TypeError):
            pin_type, pads = "—", ()
        parts.append(ConnectorPart(source, nickname, source.stem, pin_type, pads))
    return sorted(parts, key=lambda part: (part.name.casefold(), part.library.casefold(), part.library_id))


def _field(row, name):
    value = _child(row, name)
    return value[1] if value and len(value) > 1 else ""


def _library_table(table, expand, overrides, visited, findings):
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
            libraries.update(_library_table(path, expand, overrides, visited, findings))
        elif kind.casefold() == "kicad" and path.suffix.casefold() == ".pretty":
            libraries[nickname] = path
    return libraries


def connector_libraries():
    """Resolve KiCad URIs on the UI thread; defer reading footprints until a library is chosen."""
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
    libraries = _library_table(settings / "fp-lib-table", expand, overrides, set(), findings)
    if project_dir is not None:
        project_table = project_dir / "fp-lib-table"
        libraries.update(_library_table(project_table, expand, overrides, set(), findings))

    for message in findings:
        logging.getLogger(__name__).warning("%s", message)
    return {name: partial(_parts, name, path) for name, path in libraries.items()}
