"""Presentation states and the values painted on a checklist row."""
from dataclasses import dataclass

DONE, MISSING, CAUTION, OPTIONAL = 'done', 'missing', 'caution', 'optional'


@dataclass(frozen=True)
class Line:
    status: str
    label: str
    count: str = ''
    detail: str = ''
