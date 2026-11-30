"""Locate the shared source in a checkout. PCM bundles that package here."""
from pathlib import Path

__path__ = [str(Path(__file__).resolve().parents[3] / "libraries" / "kicad_ui")]
