"""Numeric entries and native grid cells for the Transition definition."""

from dataclasses import dataclass
from decimal import Decimal
import math
import re

import wx
import wx.grid as grid

from .kicad_ui.appearance import _overflow_tooltip, draw_status_icon, ui_palette
from .kicad_ui.status import MISSING
from .model import MIL_MM


DASH = "—"
USE_BASE = "Use base"
UNITS_MM = {"mil": MIL_MM, "mm": 1.0, "in": 25.4, "µm": 0.001}
UNIT_ALIASES = {
    "mil": "mil", "mils": "mil", "thou": "mil",
    "mm": "mm", "millimeter": "mm", "millimeters": "mm",
    "millimetre": "mm", "millimetres": "mm",
    "in": "in", "inch": "in", "inches": "in", '"': "in",
    "um": "µm", "μm": "µm", "micron": "µm", "microns": "µm",
}
NUMBER = re.compile(r"\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)\s*([^\d\s].*?)?\s*")
INTEGER = re.compile(r"\s*[+-]?\d+\s*")


def dimension_label(value, unit):
    if value is None:
        return DASH
    return f"{value / UNITS_MM[unit]:.12g} {unit}"


@dataclass(frozen=True)
class NumericEntry:
    label: str
    kind: str
    value: float | int | None
    raw: str
    unit: str = "mil"
    optional: bool = False
    invalid: bool = False

    @classmethod
    def from_value(cls, label, kind, value, unit="mil", optional=False):
        if value is None:
            raw = USE_BASE if optional else ""
        elif kind == "length":
            raw = dimension_label(value, unit)
        elif kind == "angle":
            raw = f"{value:.12g}°"
        else:
            raw = str(value)
        return cls(label, kind, value, raw, unit, optional)

    def with_text(self, raw):
        if raw == self.raw:
            return self
        unit = self.unit
        try:
            if self.optional and raw.strip().casefold() == USE_BASE.casefold():
                value = None
            elif self.kind == "integer":
                if not INTEGER.fullmatch(raw):
                    raise ValueError
                value = int(raw)
            else:
                match = NUMBER.fullmatch(raw)
                if match is None:
                    raise ValueError
                numeric, suffix = match.groups()
                if self.kind == "length" and suffix:
                    unit = UNIT_ALIASES.get(suffix.casefold())
                    if unit is None:
                        raise ValueError
                if self.kind == "angle" and suffix not in (None, "°", "deg"):
                    raise ValueError
                # Convert the typed decimal once when it enters canonical storage.
                # Formatting and changing units never reparse the displayed value.
                scale = UNITS_MM[unit] if self.kind == "length" else 1
                value = float(Decimal(numeric) * Decimal(str(scale)))
                if not math.isfinite(value):
                    raise ValueError
        except (ArithmeticError, ValueError):
            return NumericEntry(self.label, self.kind, None, raw, self.unit, self.optional, True)
        return NumericEntry(self.label, self.kind, value, raw, unit, self.optional)

    def finding(self, path):
        action = {"length": "enter a dimension, optionally followed by a unit",
                  "angle": "enter an angle in degrees", "integer": "enter an integer"}[self.kind]
        if self.optional:
            action = "enter a diameter or Use base"
        return {"code": "field-entry", "message": f"{self.label}: {action}.", "targets": (path,)}


class FieldMarker(wx.Panel):
    """Reserve room for the red X beside a field before a finding appears."""

    def __init__(self, parent):
        super().__init__(parent)
        self.SetMinSize(self.FromDIP((16, 16)))
        self.problem = False
        self.Bind(wx.EVT_PAINT, self.paint)

    def paint(self, _event):
        dc = wx.PaintDC(self)
        if self.problem:
            draw_status_icon(dc, MISSING, 0, max(0, (self.GetClientSize().height - 14) // 2))

    def set_problem(self, problem):
        if problem != self.problem:
            self.problem = problem
            self.Refresh()


class LayerCellRenderer(grid.GridCellStringRenderer):
    """The layer marker, flat readouts and outlined entry cells of the layer table."""

    def Clone(self):
        return LayerCellRenderer()

    def Draw(self, table, attr, dc, rect, row, column, _selected):
        palette = table.palette
        active = column == 0 and table.selected_layer == row + 1
        editable = not table.IsReadOnly(row, column)
        value = table.GetCellValue(row, column)
        background = palette.highlight if active else palette.window if editable else palette.panel
        dc.SetPen(wx.Pen(background))
        dc.SetBrush(wx.Brush(background))
        dc.DrawRectangle(rect)
        target = table.target(row, column)
        if editable:
            border = palette.status[MISSING] if target in table.problems else palette.highlight
            dc.SetPen(wx.Pen(border, table.FromDIP(2)))
            dc.SetBrush(wx.TRANSPARENT_BRUSH)
            dc.DrawRectangle(rect.x + 1, rect.y + 1, rect.width - 1, rect.height - 1)
        dc.SetFont(attr.GetFont())
        dc.SetTextForeground(palette.highlight_text if active else palette.text)
        compact = table.GetClientSize().width < table.FromDIP(400)
        padding = table.FromDIP(3 if column == 0 or compact else 8)
        unit = table.cell_units.get(target) if editable else None
        unit_width = 0
        text_x, text_y = rect.x + padding, rect.y + (rect.height - dc.GetCharHeight()) // 2
        if unit and value.endswith(f" {unit}"):
            value = value[:-(len(unit) + 1)]
            unit_text = f"{unit} ▾"
            unit_width = dc.GetTextExtent(unit_text).width + padding
            dc.DrawText(unit_text, rect.GetRight() - unit_width, text_y)
        text = wx.Control.Ellipsize(value, dc, wx.ELLIPSIZE_END,
                                   max(0, rect.width - 2 * padding - unit_width))
        dc.DrawText(text, text_x, text_y)


class LayerTable(grid.Grid):
    """Keep physical layers in a compact, independently scrolling table."""

    HEADINGS = ("Layer", "Base copper", "Tuned copper ⌀", "Antipad ⌀")
    WIDTHS = (88, 118, 126, 96)
    MIN_WIDTHS = (38, 82, 115, 81)
    TARGET_COLUMNS = {2: "tuned_target", 3: "antipad_target"}
    VISIBLE_ROWS = 8

    def __init__(self, parent, on_layer, on_edit, on_typing, on_unit, on_end):
        super().__init__(parent, style=wx.BORDER_SIMPLE)
        self.on_layer = on_layer
        self.on_edit, self.on_typing, self.on_unit, self.on_end = on_edit, on_typing, on_unit, on_end
        self.rows, self.cell_units, self.problems = [], {}, {}
        self.selected_layer = None
        self.edit_position = None
        self.following_layer = False
        self.CreateGrid(0, len(self.HEADINGS))
        self.SetRowLabelSize(0)
        self.SetColLabelSize(self.FromDIP(34))
        self.SetColLabelAlignment(wx.ALIGN_LEFT, wx.ALIGN_CENTER_VERTICAL)
        self.SetDefaultRowSize(self.FromDIP(30), True)
        self.SetDefaultCellAlignment(wx.ALIGN_LEFT, wx.ALIGN_CENTER_VERTICAL)
        self.SetDefaultRenderer(LayerCellRenderer())
        self.SetCellHighlightPenWidth(0)
        self.SetCellHighlightROPenWidth(0)
        self.DisableDragColSize()
        self.DisableDragRowSize()
        self.DisableDragGridSize()
        for col, heading in enumerate(self.HEADINGS):
            self.SetColLabelValue(col, heading)
        self.SetLabelFont(self.GetLabelFont().Bold())
        self.apply_theme()
        self.Bind(wx.EVT_SIZE, self.resized)
        self.Bind(grid.EVT_GRID_CELL_LEFT_CLICK, self.clicked)
        self.Bind(grid.EVT_GRID_SELECT_CELL, self.cursor_moved)
        self.Bind(grid.EVT_GRID_CELL_CHANGED, self.edited)
        self.Bind(grid.EVT_GRID_EDITOR_CREATED, self.edit_created)
        self.Bind(grid.EVT_GRID_EDITOR_SHOWN, self.edit_shown)
        self.Bind(grid.EVT_GRID_EDITOR_HIDDEN, self.edit_hidden)
        self.GetGridWindow().Bind(wx.EVT_MOTION, self.hovered)

    def apply_theme(self):
        self.palette = palette = ui_palette()
        self.SetDefaultCellBackgroundColour(palette.panel)
        self.SetDefaultCellTextColour(palette.text)
        self.SetLabelBackgroundColour(palette.heading)
        self.SetLabelTextColour(palette.text)
        self.SetGridLineColour(palette.muted)
        self.SetSelectionBackground(palette.highlight)
        self.SetSelectionForeground(palette.highlight_text)
        self.ForceRefresh()

    def set_rows(self, rows, values, units, problems):
        row_delta = len(rows) - self.GetNumberRows()
        self.rows, self.cell_units, self.problems = rows, units, problems
        self.BeginBatch()
        if row_delta > 0:
            self.AppendRows(row_delta)
        elif row_delta < 0:
            self.DeleteRows(len(rows), -row_delta)
        for row, row_values in enumerate(values):
            for col, value in enumerate(row_values):
                if (row, col) != self.edit_position and self.GetCellValue(row, col) != value:
                    self.SetCellValue(row, col, value)
                read_only = self.target(row, col) is None
                if self.IsReadOnly(row, col) != read_only:
                    self.SetReadOnly(row, col, read_only)
        self.EndBatch()
        if row_delta or not self.GetMinSize().IsFullySpecified():
            row_height = self.GetDefaultRowSize()
            height = self.GetColLabelSize() + row_height * min(len(rows), self.VISIBLE_ROWS) + 2
            self.SetMinSize((self.FromDIP(sum(self.MIN_WIDTHS)), height))
            scroll_width = 18 if len(rows) > self.VISIBLE_ROWS else 0
            self.SetMaxSize((self.FromDIP(sum(self.WIDTHS) + scroll_width + 2), height))
        self.ForceRefresh()

    def resized(self, event):
        event.Skip()
        wx.CallAfter(self.fit_columns)

    def fit_columns(self):
        if not self or self.IsBeingDeleted():
            return
        available = self.GetClientSize().width
        if self.GetNumberRows() > self.VISIBLE_ROWS:
            available -= max(12, wx.SystemSettings.GetMetric(wx.SYS_VSCROLL_X, self))
        desired = [self.FromDIP(width) for width in self.WIDTHS]
        limits = [self.FromDIP(width) for width in self.MIN_WIDTHS]
        total = sum(desired)
        available = max(sum(limits), min(available, total))
        extra = available - sum(limits)
        flex = total - sum(limits)
        for col, (width, minimum) in enumerate(zip(desired, limits)):
            self.SetColSize(col, minimum + extra * (width - minimum) // flex)

    def target(self, row, col):
        key = self.TARGET_COLUMNS.get(col)
        return self.rows[row].get(key) if key and 0 <= row < len(self.rows) else None

    def select_layer(self, layer, *, reveal=False):
        if layer != self.selected_layer:
            self.selected_layer = layer
            self.ForceRefresh()
        if reveal and layer is not None and 0 <= layer - 1 < len(self.rows):
            if self.GetGridCursorRow() != layer - 1 and not self.IsCellEditControlShown():
                self.following_layer = True
                self.SetGridCursor(layer - 1, 0)
                self.following_layer = False
            self.MakeCellVisible(layer - 1, 0)

    def cursor_moved(self, event):
        if not self.following_layer and 0 <= event.GetRow() < len(self.rows):
            self.on_layer(event.GetRow() + 1)
        event.Skip()

    def clicked(self, event):
        row, col = event.GetRow(), event.GetCol()
        self.on_layer(row + 1)
        if self.IsReadOnly(row, col):
            event.Skip()
            return
        unit = self.cell_units.get(self.target(row, col))
        rect = self.CellToRect(row, col)
        x, _ = self.CalcUnscrolledPosition(event.GetPosition())
        unit_hit = unit and rect.GetRight() - x < self.FromDIP(38)
        if unit_hit:
            wx.CallAfter(self.choose_unit, row, col, unit)
        else:
            wx.CallAfter(self.edit_cell, row, col)
        event.Skip()

    def choose_unit(self, row, col, unit):
        path = self.target(row, col)
        if not path:
            return
        menu = wx.Menu()
        for name in UNITS_MM:
            item = menu.AppendRadioItem(wx.ID_ANY, name)
            item.Check(name == unit)
            menu.Bind(wx.EVT_MENU, lambda _event, target=path, selected=name:
                      self.on_unit(target, selected), item)
        if col == 2:
            menu.AppendSeparator()
            base = menu.Append(wx.ID_ANY, USE_BASE)
            menu.Bind(wx.EVT_MENU, lambda _event: self.on_edit(path, USE_BASE), base)
        self.PopupMenu(menu)
        menu.Destroy()

    def edit_cell(self, row, col):
        if self.IsBeingDeleted() or not self.target(row, col):
            return
        if (row, col) != (self.GetGridCursorRow(), self.GetGridCursorCol()):
            self.DisableCellEditControl()
            self.SetGridCursor(row, col)
        self.EnableCellEditControl()
        self.ShowCellEditControl()

    def edited(self, event):
        row, col = event.GetRow(), event.GetCol()
        path = self.target(row, col)
        if path:
            self.on_edit(path, self.GetCellValue(row, col))
        event.Skip()

    def edit_created(self, event):
        event.GetControl().Bind(wx.EVT_TEXT, self.edit_typing)
        event.Skip()

    def edit_shown(self, event):
        self.edit_position = event.GetRow(), event.GetCol()
        event.Skip()

    def edit_typing(self, event):
        if self.edit_position is not None:
            self.on_typing(*self.edit_position, event.GetString())
        event.Skip()

    def edit_hidden(self, event):
        self.edit_position = None
        path = self.target(event.GetRow(), event.GetCol())
        if path:
            wx.CallAfter(self.on_end, path)
        event.Skip()

    def hovered(self, event):
        x, y = self.CalcUnscrolledPosition(event.GetPosition())
        row, col = self.YToRow(y), self.XToCol(x)
        tooltip = ""
        if row >= 0 and col >= 0:
            value = self.GetCellValue(row, col)
            tooltip = self.problems.get(self.target(row, col), "") or _overflow_tooltip(
                self.GetGridWindow(), value, padding=16, available_width=self.GetColSize(col))
        window = self.GetGridWindow()
        if window.GetToolTipText() != tooltip:
            window.SetToolTip(tooltip)
        event.Skip()
