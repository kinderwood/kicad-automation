"""Native RF library and transition authoring dialog."""

from copy import deepcopy
from datetime import datetime
import json
import math
from pathlib import Path

import pcbnew
import wx
import wx.adv
from wx.lib.wordwrap import wordwrap

from .model import (
    MAX_COPPER_LAYERS, MIN_COPPER_LAYERS, RFError, RFExistsError,
    artifact_path, capability_report, copper_layers, default_recipe, list_library,
    load_artifact, make_artifact, review_recipe, save_artifact,
)
from .pages import ConnectorPage, LayersPage
from .widgets import BrowserTable, STATUS_GLYPH, bold_font, dark_theme, icon_bitmaps, status_colour


class GeometryPreview(wx.Panel):
    def __init__(self, parent):
        super().__init__(parent, size=(460, 360))
        self.payload = None
        self.layer = 3
        self.SetMinSize((320, 260))
        self.Bind(wx.EVT_PAINT, self.paint)

    def paint(self, event):
        dc = wx.PaintDC(self)
        dc.SetBackground(wx.Brush(wx.SystemSettings.GetColour(wx.SYS_COLOUR_WINDOW)))
        dc.Clear()
        if not self.payload:
            dc.DrawText("Complete the recipe to preview native geometry", 10, 12)
            return
        objects = self.payload["objects"]
        points = [o["at"] for o in objects if "at" in o] + [self.payload["anchors"]["handoff"]]
        extent = max([3.0] + [max(abs(v) for v in p) + 1 for p in points])
        width, height = self.GetClientSize()
        scale = min(width, height) / (2 * extent + 1)
        radians = math.radians(self.payload.get("default_clock_deg", 0))
        cosine, sine = math.cos(radians), math.sin(radians)
        def xy(point):
            x, y = point
            return wx.Point(round(width / 2 + (x * cosine - y * sine) * scale),
                            round(height / 2 - (x * sine + y * cosine) * scale))
        dc.SetTextForeground(wx.SystemSettings.GetColour(wx.SYS_COLOUR_WINDOWTEXT))
        dc.DrawText(f"L{self.layer} · clock {self.payload.get('default_clock_deg', 0):g}° · mm", 10, 10)
        # Keepouts first, followed by copper and drilled vias.
        for obj in sorted(objects, key=lambda item: item["type"] != "keepout"):
            if obj["type"] == "track":
                if self.layer == obj["layer"]:
                    dc.SetPen(wx.Pen(wx.Colour(185, 55, 55), max(1, round(obj["width"] * scale))))
                    dc.DrawLine(xy(obj["start"]), xy(obj["end"]))
            elif obj["type"] == "keepout":
                if self.layer not in obj["layers"]:
                    continue
                dc.SetPen(wx.Pen(wx.Colour(180, 135, 40), 1))
                dc.SetBrush(wx.Brush(wx.Colour(255, 239, 190), wx.BRUSHSTYLE_CROSSDIAG_HATCH))
                dc.DrawPolygon([xy(p) for p in obj["points"]])
            else:
                if obj["type"] == "copper" and self.layer != obj["layer"]:
                    continue
                if obj["type"] == "via" and not obj["layers"][0] <= self.layer <= obj["layers"][1]:
                    continue
                color = wx.Colour(185, 55, 55) if obj["net"] == "signal" else wx.Colour(40, 130, 95)
                dc.SetPen(wx.Pen(color, 1))
                dc.SetBrush(wx.Brush(color))
                dc.DrawCircle(xy(obj["at"]), max(1, round(obj["diameter"] * scale / 2)))
        dc.SetPen(wx.Pen(wx.Colour(40, 70, 155), 2))
        dc.DrawLine(xy([0, 0]), xy([extent * 0.85, 0]))
        dc.DrawLine(xy([extent * 0.85, 0]), xy([extent * 0.72, 0.15]))
        dc.DrawLine(xy([extent * 0.85, 0]), xy([extent * 0.72, -0.15]))


class TransitionPage(wx.Panel):
    """The geometry editor and its layer-filtered plan preview."""

    def __init__(self, parent, on_change):
        super().__init__(parent)
        layout = wx.BoxSizer(wx.HORIZONTAL)
        tabs = wx.Notebook(self)
        settings = wx.Panel(tabs)
        left = wx.BoxSizer(wx.VERTICAL)
        left.Add(wx.StaticText(settings, label="Parameters (JSON, mm, local +X exit, +Y up, angles CCW)"),
                 0, wx.ALL, 5)
        self.editor = wx.TextCtrl(settings, style=wx.TE_MULTILINE | wx.TE_DONTWRAP)
        self.editor.SetFont(wx.Font(wx.FontInfo(10).Family(wx.FONTFAMILY_TELETYPE)))
        self.editor.Bind(wx.EVT_TEXT, lambda event: on_change())
        left.Add(self.editor, 1, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 5)
        settings.SetSizer(left)
        tabs.AddPage(settings, "Recipe")
        layout.Add(tabs, 3, wx.EXPAND | wx.RIGHT, 10)
        right = wx.BoxSizer(wx.VERTICAL)
        layer_row = wx.BoxSizer(wx.HORIZONTAL)
        layer_row.Add(wx.StaticText(self, label="Preview layer"), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 8)
        self.layer = wx.Choice(self)
        self.layer.Bind(wx.EVT_CHOICE, self._change_layer)
        layer_row.Add(self.layer, 1)
        right.Add(layer_row, 0, wx.EXPAND | wx.BOTTOM, 5)
        self.preview = GeometryPreview(self)
        right.Add(self.preview, 2, wx.EXPAND)
        self.report = wx.TextCtrl(self, style=wx.TE_MULTILINE | wx.TE_READONLY)
        right.Add(self.report, 1, wx.EXPAND | wx.TOP, 8)
        layout.Add(right, 2, wx.EXPAND)
        outer = wx.BoxSizer(wx.VERTICAL)
        outer.Add(layout, 1, wx.EXPAND | wx.ALL, 10)
        self.SetSizer(outer)

    def set_parameters(self, parameters):
        geometry = {key: value for key, value in parameters.items()
                    if key not in ("copper_layer_count", "signal_layer")}
        self.editor.ChangeValue(json.dumps(geometry, indent=2))
        self.layer.SetSelection(wx.NOT_FOUND)

    def get_parameters(self):
        try:
            geometry = json.loads(self.editor.GetValue())
        except ValueError as error:
            raise RFError(f"Recipe JSON: {error}") from error
        if not isinstance(geometry, dict):
            raise RFError("Recipe JSON requires an object")
        if {"copper_layer_count", "signal_layer"} & geometry.keys():
            raise RFError("Set the copper layer count and signal exit on Layers")
        return geometry

    def use_source_defaults(self, part):
        try:
            geometry = self.get_parameters()
        except RFError:
            return
        initial = default_recipe()["parameters"]
        defaults = default_recipe(part)["parameters"]
        if geometry.get("signal_via") == initial["signal_via"]:
            geometry["signal_via"] = defaults["signal_via"]
        ring = geometry.get("ground_ring")
        if isinstance(ring, dict) and ring.get("radius") == initial["ground_ring"]["radius"]:
            ring["radius"] = defaults["ground_ring"]["radius"]
        self.editor.ChangeValue(json.dumps(geometry, indent=2))

    def show_review(self, count, exit_layer, review=None, error=None):
        layers = [f"L{layer}" for layer in copper_layers(count)] if count is not None else []
        selected = self.layer.GetStringSelection()
        if self.layer.GetItems() != layers:
            self.layer.SetItems(layers)
        if layers:
            self.layer.SetStringSelection(selected if selected in layers else f"L{exit_layer or 1}")
        self.layer.Enable(review is not None)
        self.preview.payload = review["payload"] if review else None
        self._change_layer()
        if review:
            warnings = review["warnings"]
            note = f"{len(review['payload']['objects'])} board objects · {len(warnings)} warnings"
            message = "\n".join([note, *(f"WARNING · {warning['message']}" for warning in warnings)])
        elif error:
            message = f"BLOCKED\n{error}"
        else:
            message = ""
        if self.report.GetValue() != message:
            self.report.ChangeValue(message)

    def _change_layer(self, event=None):
        self.preview.layer = self.layer.GetSelection() + 1
        self.preview.Refresh()

    def focus_finding(self, error):
        self.editor.SetFocus()
        return self.editor


class TransitionsLibraryPage(wx.Panel):
    """Browse the chosen library independently of the open transition."""

    def __init__(self, parent, directory, icons, on_new, on_open, on_duplicate, on_folder):
        super().__init__(parent)
        self.directory = directory
        self.rows = []
        self.active_path = None
        self.on_folder = on_folder
        self.tabs = wx.Notebook(self)
        browser = wx.Panel(self.tabs)
        browser_layout = wx.BoxSizer(wx.VERTICAL)
        toolbar = wx.BoxSizer(wx.HORIZONTAL)
        self.new_button = wx.BitmapButton(browser, bitmap=icons["new_generic"], name="New")
        self.open_button = wx.BitmapButton(browser, bitmap=icons["directory_open"], name="Open")
        self.duplicate_button = wx.BitmapButton(browser, bitmap=icons["duplicate"], name="Duplicate")
        self.action_icons = {
            "new_generic": self.new_button, "directory_open": self.open_button,
            "duplicate": self.duplicate_button,
        }
        for button, description, action in (
            (self.new_button, "Create a transition", on_new),
            (self.open_button, "Open the selected saved transition", lambda: on_open(self.table.selection())),
            (self.duplicate_button, "Duplicate the selected saved transition", lambda: on_duplicate(self.table.selection())),
        ):
            button.SetMinSize(self.FromDIP(wx.Size(32, 32)))
            button.SetToolTip(description)
            button.Bind(wx.EVT_BUTTON, lambda event, run=action: run())
            toolbar.Add(button, 0, wx.RIGHT, 6)
        browser_layout.Add(toolbar, 0, wx.LEFT | wx.RIGHT | wx.TOP, 10)
        self.table = BrowserTable(browser, (
            ("Name", (), 123, 230),
            ("Connector", (), 144, 235),
            ("Signal pin type", ("All types", "SMD", "Through-hole"), 146, 170),
            ("Side", ("All sides", "Front", "Back"), 102, 122),
            ("Copper layers", ("All counts", *(str(n) for n in
                                range(MIN_COPPER_LAYERS, MAX_COPPER_LAYERS + 1))), 107, 130),
            ("Exit layer", ("All exits", *(f"L{n}" for n in range(2, MAX_COPPER_LAYERS))), 95, 116),
            ("Last saved", None, 121, 179),
        ), on_select=self._update_actions, on_open=on_open)
        self.table.filters[1].SetHint("Part ID")
        for control in self.table.filters:
            if control is not None:
                control.Bind(wx.EVT_CHOICE if isinstance(control, wx.Choice) else wx.EVT_TEXT,
                             lambda event: self._filter())
        browser_layout.Add(self.table, 1, wx.EXPAND | wx.ALL, 10)
        browser.SetSizer(browser_layout)
        self.tabs.AddPage(browser, "Transitions")

        self.folder_page = wx.Panel(self.tabs)
        folder_layout = wx.BoxSizer(wx.HORIZONTAL)
        self.folder_button = wx.Button(self.folder_page, label="Choose folder…")
        self.folder_button.Bind(wx.EVT_BUTTON, lambda event: self.choose_folder())
        folder_layout.Add(self.folder_button, 0, wx.RIGHT, 8)
        self.folder_text = wx.StaticText(self.folder_page, label="", style=wx.ST_NO_AUTORESIZE)
        folder_layout.Add(self.folder_text, 1, wx.TOP, 5)
        margin = wx.BoxSizer(wx.VERTICAL)
        margin.Add(folder_layout, 0, wx.EXPAND | wx.ALL, 10)
        self.folder_page.SetSizer(margin)
        self.folder_page.Bind(wx.EVT_SIZE, self._wrap_folder_on_size)
        self.tabs.AddPage(self.folder_page, "Library folder")
        outer = wx.BoxSizer(wx.VERTICAL)
        outer.Add(self.tabs, 1, wx.EXPAND | wx.ALL, 10)
        self.SetSizer(outer)
        self.refresh()

    def set_icons(self, icons):
        for icon, control in self.action_icons.items():
            control.SetBitmap(icons[icon])

    def _wrap_folder(self):
        value = str(self.directory)
        available = max(60, self.folder_page.GetClientSize().width - self.folder_button.GetBestSize().width - 30)
        dc = wx.ClientDC(self.folder_text)
        dc.SetFont(self.folder_text.GetFont())
        label = wordwrap(value, available, dc)
        self.folder_text.SetLabel(label)
        self.folder_text.SetMinSize((1, dc.GetMultiLineTextExtent(label)[1] + 2))
        self.folder_text.SetToolTip(value)
        self.folder_page.Layout()

    def _wrap_folder_on_size(self, event):
        self._wrap_folder()
        event.Skip()

    def choose_folder(self):
        with wx.DirDialog(self, "Choose an RF transition library folder",
                          defaultPath=str(self.directory or "")) as dialog:
            if dialog.ShowModal() != wx.ID_OK:
                return False
            self.set_directory(Path(dialog.GetPath()))
        return True

    def set_directory(self, path):
        self.directory = Path(path).expanduser().resolve()
        self.on_folder(self.directory)

    def refresh(self, active_path=None, select=None):
        self.active_path = active_path
        self.rows = list_library(self.directory)
        self._wrap_folder()
        self._filter()
        if select is not None:
            self.table.select(select)
            self._update_actions(self.table.selection())

    def _filter(self):
        name, part_id = [entry.GetValue().strip().casefold() for entry in self.table.filters[:2]]
        pin_type, side, layer_count, exit_layer = self.table.filters[2:6]
        all_rows, matched = [], []
        for row in self.rows:
            values = (
                row["name"], row["connector"] or "", (row["pin_type"] or "").capitalize()
                if row["pin_type"] == "through-hole" else (row["pin_type"] or ""),
                (row["side"] or "").capitalize(),
                str(row["copper_layer_count"]) if row["copper_layer_count"] else "",
                f"L{row['exit_layer']}" if row["exit_layer"] else "",
                datetime.fromtimestamp(row["last_modified"]).strftime("%Y-%m-%d %H:%M")
                if row["last_modified"] is not None else "",
            )
            item = (Path(row["path"]), values, row["error"])
            all_rows.append(item)
            if name not in values[0].casefold() or part_id not in values[1].casefold():
                continue
            if any(control.GetSelection() > 0 and control.GetStringSelection() != value
                   for control, value in zip((pin_type, side, layer_count, exit_layer), values[2:6])):
                continue
            matched.append(item)
        self.table.set_rows(matched, self.active_path, measure_rows=all_rows)
        self._update_actions(self.table.selection())

    def _update_actions(self, selected):
        self.open_button.Enable(selected is not None)
        self.duplicate_button.Enable(selected is not None)

    def focus_finding(self, error):
        self.tabs.SetSelection(1)
        self.folder_button.SetFocus()
        return self.folder_button


_STEPS = ("Transitions Library", "Connector", "Layers", "Transition")
_GUIDANCE = (
    "Open a saved transition or start one with a new name.",
    "Select the specified footprint and check its signal and ground pads.",
    "Set the board copper count and the physical signal exit layer.",
    "Check the transition geometry against the connector and selected layers.",
)


class StepList(wx.VListBox):
    def __init__(self, parent):
        super().__init__(parent, style=wx.BORDER_SIMPLE | wx.WANTS_CHARS)
        self.statuses = ["optional"] * len(_STEPS)
        self.SetItemCount(len(_STEPS))
        self.SetSelection(0)
        self.SetMinSize((self.FromDIP(218), self.OnMeasureItem(0) * len(_STEPS) + 4))

    def OnMeasureItem(self, index):
        return self.GetCharHeight() + self.FromDIP(13)

    def OnDrawBackground(self, dc, rect, index):
        dc.SetBrush(wx.Brush(wx.SystemSettings.GetColour(wx.SYS_COLOUR_WINDOW)))
        dc.SetPen(wx.TRANSPARENT_PEN)
        dc.DrawRectangle(rect)

    def OnDrawItem(self, dc, rect, index):
        window_text = wx.SystemSettings.GetColour(wx.SYS_COLOUR_WINDOWTEXT)
        status = self.statuses[index]
        offset = self.FromDIP(26)
        y = rect.y + (rect.height - dc.GetCharHeight()) // 2
        dc.SetFont(bold_font(self))
        dc.SetTextForeground(status_colour(status))
        dc.DrawText(STATUS_GLYPH[status], rect.x + self.FromDIP(8), y)
        if self.IsSelected(index):
            dc.SetBrush(wx.Brush(wx.SystemSettings.GetColour(wx.SYS_COLOUR_HIGHLIGHT)))
            dc.SetPen(wx.TRANSPARENT_PEN)
            dc.DrawRectangle(rect.x + offset, rect.y + 1, rect.width - offset - 2, rect.height - 2)
            dc.SetTextForeground(wx.SystemSettings.GetColour(wx.SYS_COLOUR_HIGHLIGHTTEXT))
        else:
            dc.SetTextForeground(window_text)
            dc.SetFont(self.GetFont())
        dc.DrawText(_STEPS[index], rect.x + offset + self.FromDIP(5), y)


class RFDesignerDialog(wx.Dialog):
    """Keep the open transition separate from the library selection."""

    def __init__(self, parent=None, library_directory=None):
        super().__init__(parent, title="GPPO RF Transition Designer",
                         style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        self._loading = False
        self._source_defaults_applied = False
        self._outline = []
        self._outline_timer = None
        self.active_name = None
        self.active_path = None
        self.saved_recipe = None
        self.candidate = None
        self.status = ""
        self.findings = [[] for _ in _STEPS]
        self._shown_guidance = None
        self._config = None
        if library_directory is None:
            self._config = wx.Config("gppo-rf-transition",
                                     style=wx.CONFIG_USE_LOCAL_FILE | wx.CONFIG_USE_XDG)
            default_folder = Path(wx.StandardPaths.Get().GetDocumentsDir()) / "RF Transitions"
            library_directory = self._config.Read("LibraryFolder", str(default_folder))
        library_directory = Path(library_directory).expanduser().resolve()

        icons = icon_bitmaps()
        outer = wx.BoxSizer(wx.VERTICAL)
        toolbar = wx.BoxSizer(wx.HORIZONTAL)
        self.previous_button = wx.BitmapButton(self, bitmap=icons["left"])
        self.previous_button.SetToolTip("Previous step")
        self.previous_button.SetMinSize(self.FromDIP(wx.Size(32, 32)))
        self.next_button = wx.BitmapButton(self, bitmap=icons["right"])
        self.next_button.SetToolTip("Next step")
        self.next_button.SetMinSize(self.FromDIP(wx.Size(32, 32)))
        self.save = wx.Button(self, label="Save")
        self.save.SetBitmap(icons["save"])
        self.save.SetToolTip("Save transition (Ctrl+S)")
        for button, action in (
            (self.previous_button, lambda: self.show_step(self.book.GetSelection() - 1)),
            (self.next_button, lambda: self.show_step(self.book.GetSelection() + 1)),
            (self.save, self.save_transition),
        ):
            button.Bind(wx.EVT_BUTTON, lambda event, run=action: run())
            toolbar.Add(button, 0, wx.RIGHT, 5)
        outer.Add(toolbar, 0, wx.LEFT | wx.RIGHT | wx.TOP, 10)

        body = wx.BoxSizer(wx.HORIZONTAL)
        navigation = wx.Panel(self)
        nav = wx.BoxSizer(wx.VERTICAL)
        identity = wx.Panel(navigation)
        identity_layout = wx.FlexGridSizer(2, 2, 5, 9)
        identity_layout.AddGrowableCol(1)
        self.transition_name = wx.StaticText(identity, label="—",
                                             style=wx.ST_ELLIPSIZE_END | wx.ST_NO_AUTORESIZE)
        name_font = bold_font(self.transition_name)
        name_font.SetPointSize(name_font.GetPointSize() + 2)
        self.transition_name.SetFont(name_font)
        self.file_status = wx.StaticText(identity, label="—")
        self.file_status.SetFont(bold_font(self.file_status))
        for label, value in (("Transition", self.transition_name), ("Status", self.file_status)):
            identity_layout.Add(wx.StaticText(identity, label=label), 0, wx.ALIGN_CENTER_VERTICAL)
            identity_layout.Add(value, 1, wx.EXPAND)
        identity.SetSizer(identity_layout)
        nav.Add(identity, 0, wx.EXPAND | wx.BOTTOM, 10)
        self.step_list = StepList(navigation)
        self.step_list.Bind(wx.EVT_LISTBOX, lambda event: self.show_step(event.GetSelection()))
        nav.Add(self.step_list, 0, wx.EXPAND)
        self.about = wx.Panel(navigation, style=wx.BORDER_SIMPLE)
        self.about.SetSizer(wx.BoxSizer(wx.VERTICAL))
        nav.Add(self.about, 0, wx.EXPAND | wx.TOP, 10)
        navigation.SetMinSize((self.FromDIP(222), -1))
        navigation.SetMaxSize((self.FromDIP(222), -1))
        navigation.SetSizer(nav)
        body.Add(navigation, 0, wx.EXPAND | wx.ALL, 10)

        self.book = wx.Simplebook(self, style=wx.BORDER_SIMPLE)
        self.library = TransitionsLibraryPage(self.book, library_directory, icons, self.new_transition,
                                              self.open_transition, self.duplicate_transition, self._folder_changed)
        self.connector = ConnectorPage(self.book, self.update_document)
        self.layers = LayersPage(self.book, self.update_document)
        self.transition = TransitionPage(self.book, self.update_document)
        self.pages = (self.library, self.connector, self.layers, self.transition)
        for page, name in zip(self.pages, _STEPS):
            self.book.AddPage(page, name)
        body.Add(self.book, 1, wx.EXPAND | wx.RIGHT | wx.TOP | wx.BOTTOM, 10)
        outer.Add(body, 1, wx.EXPAND)
        self.SetSizer(outer)

        self._save_accelerator, self._close_accelerator = wx.NewIdRef(), wx.NewIdRef()
        self.SetEscapeId(wx.ID_NONE)
        self.SetAcceleratorTable(wx.AcceleratorTable([
            (wx.ACCEL_CTRL, ord("S"), self._save_accelerator),
            (wx.ACCEL_NORMAL, wx.WXK_ESCAPE, self._close_accelerator),
        ]))
        self.Bind(wx.EVT_MENU, lambda event: self.save_transition(), id=self._save_accelerator)
        self.Bind(wx.EVT_MENU, self._cancel, id=self._close_accelerator)
        self.Bind(wx.EVT_CLOSE, self._close)
        self.Bind(wx.EVT_SYS_COLOUR_CHANGED, self._theme_changed)
        index = wx.Display.GetFromWindow(parent) if parent else wx.Display.GetFromPoint(wx.GetMousePosition())
        area = wx.Display(0 if index == wx.NOT_FOUND else index).GetClientArea()
        width = min(self.FromDIP(1280), int(area.width * .95))
        height = min(self.FromDIP(800), int(area.height * .92))
        self.SetMinSize((min(self.FromDIP(830), width), min(self.FromDIP(530), height)))
        self.SetSize((width, height))
        self.CentreOnParent() if parent else self.CentreOnScreen()
        self._apply_theme()
        self._activate(None, default_recipe())
        self.show_step(0)

    def _apply_theme(self):
        self.about.SetBackgroundColour(wx.Colour("#263D51" if dark_theme() else "#E4F1FC"))
        self._shown_guidance = None

    def _theme_changed(self, event):
        icons = icon_bitmaps()
        self.previous_button.SetBitmap(icons["left"])
        self.next_button.SetBitmap(icons["right"])
        self.save.SetBitmap(icons["save"])
        self.library.set_icons(icons)
        self._apply_theme()
        self._show_guidance()
        event.Skip()

    def show_step(self, index):
        if not 0 <= index < len(_STEPS):
            return
        changed = index != self.book.GetSelection()
        if changed:
            self._clear_outline()
            self.book.SetSelection(index)
        self.step_list.SetSelection(index)
        self.step_list.Refresh()
        self.previous_button.Enable(index > 0)
        self.next_button.Enable(index < len(_STEPS) - 1)
        if changed and index == 0:
            self.library.refresh(self.active_path)
        if changed and index == 1:
            self.connector.refresh_catalog()
        self._show_guidance()

    def _show_guidance(self):
        index = self.book.GetSelection()
        issues = self.findings[index]
        if self._shown_guidance == (index, issues):
            return
        self._shown_guidance = (index, issues[:])
        layout = self.about.GetSizer()
        layout.Clear(delete_windows=True)
        title = wx.StaticText(self.about, label=_STEPS[index])
        title.SetFont(bold_font(title))
        layout.Add(title, 0, wx.ALL, 8)
        width = self.FromDIP(198)
        summary = wx.StaticText(self.about, label="")
        dc = wx.ClientDC(summary)
        dc.SetFont(summary.GetFont())
        summary.SetLabel(wordwrap(_GUIDANCE[index], width, dc))
        layout.Add(summary, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)
        for state, message, error in issues:
            line = wx.BoxSizer(wx.HORIZONTAL)
            icon = wx.StaticText(self.about, label=STATUS_GLYPH[state], size=(self.FromDIP(15), -1))
            icon.SetForegroundColour(status_colour(state))
            line.Add(icon, 0, wx.RIGHT, 2)
            wrapped = wordwrap(message, width - self.FromDIP(17), dc)
            if error is not None:
                control = wx.adv.HyperlinkCtrl(self.about, label=wrapped, url="")
                color = wx.Colour("#9DD1FF" if dark_theme() else "#105A96")
                control.SetNormalColour(color)
                control.SetVisitedColour(color)
                control.Bind(wx.adv.EVT_HYPERLINK,
                             lambda event, page=index, finding=error: self._focus_finding(page, finding))
            else:
                control = wx.StaticText(self.about, label=wrapped)
            line.Add(control, 1)
            layout.Add(line, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)
        self.about.GetParent().Layout()
        self.about.Layout()

    def _focus_finding(self, index, finding):
        self.show_step(index)
        target = self.pages[index].focus_finding(finding)
        if target is not None:
            self._highlight(target)

    def _clear_outline(self):
        if self._outline_timer:
            self._outline_timer.Stop()
            self._outline_timer = None
        for strip in self._outline:
            if strip:
                strip.Destroy()
        self._outline.clear()

    def _highlight(self, target):
        self._clear_outline()
        rect = target.GetRect().Inflate(3, 3)
        colour = wx.SystemSettings.GetColour(wx.SYS_COLOUR_HIGHLIGHT)
        parent = target.GetParent()
        for x, y, width, height in (
            (rect.x, rect.y, rect.width, 2), (rect.x, rect.bottom, rect.width, 2),
            (rect.x, rect.y, 2, rect.height), (rect.right, rect.y, 2, rect.height),
        ):
            strip = wx.Window(parent, pos=(x, y), size=(width, height))
            strip.SetBackgroundColour(colour)
            strip.Raise()
            self._outline.append(strip)
        self._outline_timer = wx.CallLater(1000, self._clear_outline)

    def _activate(self, name, recipe, path=None):
        self._loading = True
        try:
            self.active_name, self.active_path = name, path
            self.saved_recipe = deepcopy(recipe) if path is not None else None
            part = recipe["dependencies"]["base_part"]
            self._source_defaults_applied = part is not None
            self.connector.set_part(part)
            self.layers.set_layers(recipe["parameters"]["copper_layer_count"], recipe["parameters"]["signal_layer"])
            self.transition.set_parameters(recipe["parameters"])
            for page in self.pages[1:]:
                page.Enable(name is not None)
        finally:
            self._loading = False
        self.transition_name.SetLabel(name or "—")
        self.transition_name.SetToolTip(name or "")
        self.update_document()

    def update_document(self):
        if self._loading:
            return
        self.candidate = None
        self.findings = [[] for _ in _STEPS]
        self.findings[0].append(("done", "Library folder selected", None))
        if self.active_name is None:
            self.transition.show_review(None, None)
            self._update_status()
            return

        connector_error, layers_error, geometry_error = None, None, None
        part, review = None, None
        try:
            part = self.connector.get_part()
            if part is None:
                raise RFError("Select an approved connector footprint")
        except (OSError, RFError, RuntimeError) as error:
            connector_error = error
        self.layers.set_connector(part, self.connector.get_side())
        if part is not None and not self._source_defaults_applied:
            self.transition.use_source_defaults(part)
            self._source_defaults_applied = True

        count, exit_layer = self.layers.get_layers()
        try:
            layers = copper_layers(count)
            if type(exit_layer) is not int or exit_layer not in layers[1:-1]:
                layers_error = RFError("Choose a signal exit layer")
        except RFError as error:
            count, layers_error = None, error

        try:
            geometry = self.transition.get_parameters()
            if not capability_report(pcbnew.Version())["supported"]:
                raise RFError("This KiCad runtime is outside the supported range")
            if connector_error is None and layers_error is None:
                recipe = default_recipe(part, count, exit_layer)
                recipe["parameters"] = {**geometry, "copper_layer_count": count, "signal_layer": exit_layer}
                review = review_recipe(recipe)
                self.candidate = make_artifact(recipe, self.active_name)
        except (RFError, ValueError, KeyError, TypeError, OverflowError) as error:
            geometry_error = error

        self.transition.show_review(count, exit_layer, review, geometry_error or connector_error or layers_error)
        self.findings[1] = ([("error", str(connector_error), connector_error)] if connector_error else
                            [("done", f"{part['part_id']} checked", None)])
        self.findings[2] = ([("error", str(layers_error), layers_error)] if layers_error else
                            [("done", f"{count} copper layers · exit L{exit_layer}", None)])
        if geometry_error:
            self.findings[3] = [("error", str(geometry_error), geometry_error)]
        elif review:
            warning_count = len(review["warnings"])
            if warning_count:
                label = "Geometry warning" if warning_count == 1 else f"{warning_count} geometry warnings"
                self.findings[3] = [("warning", label, None)]
            else:
                self.findings[3] = [("done", "Geometry checked", None)]
        else:
            self.findings[3] = [("optional", "Geometry review needs a connector and exit layer", None)]
        self._update_status()

    def _update_status(self):
        if self.active_name is None:
            self.status = ""
        elif self.saved_recipe is None:
            self.status = "New · unsaved"
        elif self.candidate and self.candidate["recipe"] == self.saved_recipe:
            self.status = "Saved"
        else:
            self.status = "Modified"
        self.file_status.SetLabel(self.status or "—")
        self.save.Enable(self.candidate is not None and self.status != "Saved")
        self.step_list.statuses = [
            next((status for status in ("error", "warning", "done", "optional")
                  if any(item[0] == status for item in issues)), "optional") for issues in self.findings
        ]
        self.step_list.Refresh()
        self.file_status.GetParent().Layout()
        self._show_guidance()

    def _folder_changed(self, path):
        if self._config is not None:
            self._config.Write("LibraryFolder", str(path))
            self._config.Flush()
        self.library.refresh(self.active_path)
        self.update_document()

    def _message(self, message, title):
        wx.MessageBox(str(message), title, wx.OK | wx.ICON_ERROR, self)

    def _name_dialog(self, title, initial=""):
        while True:
            with wx.TextEntryDialog(self, "Name", title, value=initial) as dialog:
                if dialog.ShowModal() != wx.ID_OK:
                    return None
                initial = dialog.GetValue().strip()
            try:
                artifact_path(Path(), initial)
            except RFError as error:
                self._message(error, title)
            else:
                return initial

    def _can_switch(self):
        if self.status not in ("New · unsaved", "Modified"):
            return True
        if self.save.IsEnabled():
            with wx.MessageDialog(self, f"Save the edits to {self.active_name}?",
                                  "Unsaved transition",
                                  wx.YES_NO | wx.CANCEL | wx.CANCEL_DEFAULT | wx.ICON_QUESTION) as dialog:
                dialog.SetYesNoLabels("Save", "Discard")
                choice = dialog.ShowModal()
            return choice == wx.ID_NO or (choice == wx.ID_YES and self.save_transition())
        with wx.MessageDialog(self, f"Discard the edits to {self.active_name}?",
                              "Unsaved transition",
                              wx.YES_NO | wx.NO_DEFAULT | wx.ICON_QUESTION) as dialog:
            dialog.SetYesNoLabels("Discard", "Keep editing")
            return dialog.ShowModal() == wx.ID_YES

    def _end_dialog(self):
        self._clear_outline()
        if self.IsModal():
            self.EndModal(wx.ID_CANCEL)
        else:
            self.Hide()

    def _cancel(self, event):
        if self._can_switch():
            self._end_dialog()

    def _close(self, event):
        if not event.CanVeto() or self._can_switch():
            self._end_dialog()
        else:
            event.Veto()

    def new_transition(self):
        name = self._name_dialog("New transition")
        if name and self._can_switch():
            self._activate(name, default_recipe())
            self.library.refresh(self.active_path)
            self.show_step(1)

    def _read_selected(self, path):
        artifact = load_artifact(path, reopen=True)
        if artifact_path(path.parent, artifact["name"]) != path:
            raise RFError(f"The file holds the transition {artifact['name']}")
        return artifact

    def open_transition(self, path):
        if path is None:
            return
        try:
            artifact = self._read_selected(path)
        except (OSError, RFError) as error:
            self._message(f"{path}\n\n{error}", "Open transition")
            return
        if self.status in ("New · unsaved", "Modified"):
            if not self._can_switch():
                return
            try:
                artifact = self._read_selected(path)
            except (OSError, RFError) as error:
                self._message(f"{path}\n\n{error}", "Open transition")
                return
        self._activate(artifact["name"], artifact["recipe"], path)
        self.library.refresh(self.active_path, select=path)

    def duplicate_transition(self, path):
        if path is None:
            return
        try:
            self._read_selected(path)
        except (OSError, RFError) as error:
            self._message(f"{path}\n\n{error}", "Duplicate transition")
            return
        name = self._name_dialog("Duplicate transition")
        if not name:
            return
        target = artifact_path(path.parent, name)
        if target.exists():
            self._message(f"A transition is already saved at {target}", "Duplicate transition")
            return
        if not self._can_switch():
            return
        try:
            source = self._read_selected(path)
            artifact = make_artifact(source["recipe"], name)
            duplicate = save_artifact(path.parent, artifact)
        except (OSError, RFError, ValueError) as error:
            self._message(f"{target}\n\n{error}", "Duplicate transition")
            return
        self._activate(name, artifact["recipe"], duplicate)
        self.library.refresh(self.active_path, select=duplicate)

    def save_transition(self):
        if not self.save.IsEnabled():
            return False
        artifact = self.candidate
        directory = self.library.directory
        target = artifact_path(directory, self.active_name)
        try:
            self.connector.recheck_source()
            try:
                path = save_artifact(directory, artifact)
            except RFExistsError:
                confirm = wx.MessageBox(f"Replace the saved transition at {target}?",
                                        "Replace transition",
                                        wx.YES_NO | wx.NO_DEFAULT | wx.ICON_QUESTION, self)
                if confirm != wx.YES:
                    return False
                path = save_artifact(directory, artifact, overwrite=True)
        except (OSError, RFError, RuntimeError, ValueError) as error:
            self._message(f"{target}\n\n{error}", "Save transition")
            return False
        selection = self.library.table.selection()
        old_path = self.active_path
        self.active_path = path
        self.saved_recipe = deepcopy(artifact["recipe"])
        self.library.refresh(self.active_path, select=path if selection in (None, old_path) else selection)
        self._update_status()
        return True
