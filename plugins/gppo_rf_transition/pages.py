"""Connector selection, pin mapping and physical stackup authoring."""

from copy import deepcopy
import hashlib
from pathlib import Path
from queue import Empty, Queue
from threading import Event, Thread

import wx

from .catalog import PIN_TYPE_LABELS, connector_catalog, default_pin_type
from .model import MAX_COPPER_LAYERS, MIN_COPPER_LAYERS, RFError, copper_layers
from .native import PinoutError, read_base_part
from .widgets import BrowserTable, STATUS_GLYPH, status_colour


def _blend(first, second, fraction):
    return wx.Colour(*(round(a + (b - a) * fraction) for a, b in zip(first.Get()[:3], second.Get()[:3])))


def _drawing_colours():
    return tuple(wx.SystemSettings.GetColour(role) for role in (
        wx.SYS_COLOUR_WINDOW, wx.SYS_COLOUR_WINDOWTEXT, wx.SYS_COLOUR_HIGHLIGHT,
    ))


def _draw_connector(dc, x, face, side, background, text, unit):
    """Draw the conceptual connector body against the selected face."""
    direction = -1 if side == "front" else 1
    height = unit(28)
    half_width = unit(27)
    edge = face if direction == 1 else face - height
    dc.SetPen(wx.Pen(text, unit(1)))
    dc.SetBrush(wx.Brush(_blend(background, text, .15)))
    dc.DrawRoundedRectangle(x - half_width, edge, 2 * half_width, height, unit(4))
    dc.DrawLine(x - half_width, face + direction * unit(7),
                x + half_width, face + direction * unit(7))


def _index_pin_types(paths, stop, results):
    for path in paths:
        if stop.is_set():
            return
        results.put((path, default_pin_type(path)))
    results.put(None)


class MountingPreview(wx.Panel):
    def __init__(self, parent):
        super().__init__(parent)
        self.side = "front"
        self.SetName("Connector mounting orientation")
        self.SetBackgroundStyle(wx.BG_STYLE_PAINT)
        self.SetMinSize(self.FromDIP(wx.Size(168, 132)))
        self.Bind(wx.EVT_PAINT, self._paint)

    def show_side(self, side):
        self.side = side
        self.Refresh()

    def _paint(self, event):
        dc = wx.AutoBufferedPaintDC(self)
        background, text, accent = _drawing_colours()
        dc.SetBackground(wx.Brush(background))
        dc.Clear()
        dc.SetTextForeground(text)
        unit = self.FromDIP
        width, height = self.GetClientSize()
        center = width // 2
        left = max(unit(8), center - unit(75))
        right = min(width - unit(8), center + unit(75))
        top, bottom = height // 2 - unit(8), height // 2 + unit(8)
        dc.SetPen(wx.Pen(accent, unit(1)))
        dc.SetBrush(wx.Brush(_blend(background, accent, .16)))
        dc.DrawRectangle(left, top, max(1, right - left), bottom - top)
        for label, y in (("Front", top - unit(20)), ("Back", bottom + unit(4))):
            dc.DrawText(label, left, y)
        face = top if self.side == "front" else bottom
        _draw_connector(dc, center + unit(20), face, self.side, background, text, unit)


class ConnectorPage(wx.Panel):
    def __init__(self, parent, on_change):
        super().__init__(parent)
        self.on_change = on_change
        self.part = None
        self.source_error = None
        self.source = None
        self.catalog = {}
        self.browsed = {}
        self.catalog_rows = ()
        self.candidates = ()
        self.pin_types = {}
        self.index_stop = Event()
        self.index_results = Queue()
        self.index_timer = wx.Timer(self)
        self.Bind(wx.EVT_TIMER, self._receive_pin_types, self.index_timer)
        self.Bind(wx.EVT_WINDOW_DESTROY, self._stop_index)

        self.tabs = wx.Notebook(self)
        footprint = wx.Panel(self.tabs)
        pinout = wx.Panel(self.tabs)
        self.tabs.AddPage(footprint, "Footprint")
        self.tabs.AddPage(pinout, "Pinout")
        layout = wx.BoxSizer(wx.VERTICAL)
        layout.Add(self.tabs, 1, wx.EXPAND)
        self.SetSizer(layout)

        self.table = BrowserTable(footprint, (
            ("Footprint", (), 210, 430),
            ("Library", ("All libraries",), 140, 230),
            ("Signal pin type", ("All types", *PIN_TYPE_LABELS.values()), 130, 155),
        ), on_select=self._activate_source, on_open=self._activate_source)
        for index, control in enumerate(self.table.filters):
            control.Bind(wx.EVT_TEXT if index == 0 else wx.EVT_CHOICE, self._filter)
        self.browse = wx.Button(footprint, label="Browse for footprint…")
        self.browse.Bind(wx.EVT_BUTTON, self._browse)
        self.active = wx.StaticText(footprint, style=wx.ST_NO_AUTORESIZE | wx.ST_ELLIPSIZE_END)
        self.catalog_finding = wx.StaticText(footprint, style=wx.ST_NO_AUTORESIZE | wx.ST_ELLIPSIZE_END)
        self.catalog_finding.Hide()
        catalog_layout = wx.BoxSizer(wx.VERTICAL)
        catalog_layout.Add(self.browse, 0, wx.BOTTOM, self.FromDIP(8))
        catalog_layout.Add(self.table, 1, wx.EXPAND)
        catalog_layout.Add(self.active, 0, wx.EXPAND | wx.TOP, self.FromDIP(8))
        catalog_layout.Add(self.catalog_finding, 0, wx.EXPAND | wx.TOP, self.FromDIP(4))

        mounting = wx.StaticBoxSizer(wx.VERTICAL, footprint, "Mounting side")
        self.side = wx.Choice(mounting.GetStaticBox(), choices=["Front", "Back"])
        self.side.SetName("Mounting side")
        self.side.Bind(wx.EVT_CHOICE, self._inspect)
        self.orientation = MountingPreview(mounting.GetStaticBox())
        mounting.Add(self.side, 0, wx.EXPAND | wx.ALL, self.FromDIP(8))
        mounting.Add(self.orientation, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, self.FromDIP(8))
        footprint_layout = wx.BoxSizer(wx.HORIZONTAL)
        footprint_layout.Add(catalog_layout, 1, wx.EXPAND | wx.ALL, self.FromDIP(10))
        footprint_layout.Add(mounting, 0, wx.TOP | wx.RIGHT, self.FromDIP(10))
        footprint.SetSizer(footprint_layout)

        self.pin_fields = {}
        self.pin_markers = {}
        fields = wx.FlexGridSizer(2, 3, self.FromDIP(8), self.FromDIP(8))
        for role, title in (("signal", "Signal pad"), ("ground", "Ground pad")):
            control = wx.TextCtrl(pinout, size=self.FromDIP(wx.Size(160, -1)))
            control.SetName(title)
            control.Bind(wx.EVT_TEXT, self._inspect)
            marker = wx.StaticText(pinout, label=" ", size=self.FromDIP(wx.Size(16, -1)))
            marker.SetForegroundColour(status_colour("error"))
            self.pin_fields[role] = control
            self.pin_markers[role] = marker
            fields.Add(wx.StaticText(pinout, label=title), 0, wx.ALIGN_CENTER_VERTICAL)
            fields.Add(control)
            fields.Add(marker, 0, wx.ALIGN_CENTER_VERTICAL)
        pinout_layout = wx.BoxSizer(wx.VERTICAL)
        pinout_layout.Add(fields, 0, wx.ALL, self.FromDIP(12))
        pinout.SetSizer(pinout_layout)
        self.set_part(None)

    def get_side(self):
        return "back" if self.side.GetSelection() == 1 else "front"

    def _pins(self):
        return tuple(self.pin_fields[role].GetValue() for role in ("signal", "ground"))

    def set_part(self, part):
        self.part = deepcopy(part)
        self.source = self.source_error = None
        self.pin_fields["signal"].ChangeValue(part["signal_pad"] if part else "1")
        self.pin_fields["ground"].ChangeValue(part["ground_pad"] if part else "2")
        self.side.SetSelection(1 if part and part["side"] == "back" else 0)
        self._update_form()
        self._render_rows()
        self.table.select(self._active_key())

    def get_part(self):
        if self.source_error:
            raise self.source_error
        if self.part is None:
            raise RFError("Select an approved connector footprint")
        return deepcopy(self.part)

    def recheck_source(self):
        if self.source is None:
            return
        part = self.get_part()
        path = self.source[1]
        try:
            actual = hashlib.sha256(path.read_bytes()).hexdigest()
        except OSError as error:
            message = f"Could not read connector source {path}: {error}"
        else:
            if actual == part["sha256"]:
                return
            message = f"Connector source changed at {path}. Select it again to review the new footprint."
        self.source_error = RFError(message)
        self._update_form()
        self._render_rows()
        self.on_change()
        raise self.source_error

    def refresh_catalog(self):
        self.catalog, findings = connector_catalog()
        self.catalog.update(self.browsed)
        self.catalog_rows = tuple(sorted(self.catalog, key=lambda key: (key[1].stem.casefold(), key[0].casefold())))
        libraries = sorted({part_id.split(":", 1)[0] for part_id, path in self.catalog}, key=str.casefold)
        choice = self.table.filters[1]
        current = choice.GetStringSelection()
        choice.SetItems(["All libraries", *libraries])
        choice.SetSelection(libraries.index(current) + 1 if current in libraries else 0)
        self.catalog_finding.Show(bool(findings))
        if findings:
            self.catalog_finding.SetLabel(findings[0])
            self.catalog_finding.SetToolTip("\n".join(findings))
        self._filter(measure=True)
        active = self._active_key()
        if active is not None:
            self.table.select(active)
        self.tabs.GetPage(0).Layout()

    def _active_key(self):
        if self.source is not None:
            return self.source
        if self.part is not None:
            return next((key for key in self.catalog if key[0] == self.part["part_id"]), None)
        return None

    def _filter(self, event=None, measure=False):
        search, libraries, _ = self.table.filters
        query = search.GetValue().strip().casefold()
        library = libraries.GetStringSelection() if libraries.GetSelection() > 0 else ""
        candidates = tuple(key for key in self.catalog_rows if (
            query in key[0].casefold() and (not library or key[0].split(":", 1)[0] == library)
        ))
        if candidates != self.candidates:
            self.candidates = candidates
            self._start_index()
        self._render_rows(measure)

    def _render_rows(self, measure=False):
        type_filter = self.table.filters[2]
        selected_type = type_filter.GetStringSelection() if type_filter.GetSelection() > 0 else ""
        rows = []
        active = self._active_key()
        for key in self.candidates:
            part_id, path = key
            library, footprint = part_id.split(":", 1)
            mount = self.pin_types.get(path)
            if key == active and self.part and self.part["part_id"] == part_id and not self.source_error:
                mount = self.part["mount"]
            pin_type = PIN_TYPE_LABELS.get(mount, "")
            if not selected_type or pin_type == selected_type:
                rows.append((key, (footprint, library, pin_type or "–"), None))
        measured = [(key, (key[1].stem, key[0].split(":", 1)[0], ""), None)
                    for key in self.catalog_rows] if measure else None
        self.table.set_rows(rows, active=active, measure_rows=measured, measure=measure)

    def _start_index(self):
        self.index_stop.set()
        self.index_timer.Stop()
        paths = dict.fromkeys(path for _, path in self.candidates if path not in self.pin_types)
        if paths:
            self.index_stop = Event()
            self.index_results = Queue()
            Thread(target=_index_pin_types, args=(paths, self.index_stop, self.index_results), daemon=True).start()
            self.index_timer.Start(250)

    def _receive_pin_types(self, event):
        changed = False
        try:
            while True:
                result = self.index_results.get_nowait()
                if result is None:
                    self.index_timer.Stop()
                    break
                path, mount = result
                self.pin_types[path] = mount
                changed = changed or mount is not None
        except Empty:
            pass
        if changed:
            self._render_rows()

    def _stop_index(self, event):
        if event.GetEventObject() is self:
            self.index_stop.set()
            self.index_timer.Stop()
        event.Skip()

    def _browse(self, event):
        with wx.FileDialog(self, "Select approved connector footprint",
                           wildcard="KiCad footprint (*.kicad_mod)|*.kicad_mod",
                           style=wx.FD_OPEN | wx.FD_FILE_MUST_EXIST) as dialog:
            if dialog.ShowModal() == wx.ID_OK:
                self.set_source(dialog.GetPath())

    def set_source(self, source):
        path = Path(source).resolve()
        options = [key for key in self.catalog if key[1].name == path.name and key[1].resolve() == path]
        if options:
            key = min(options, key=lambda item: (self.catalog[item] != "Project", item[0].casefold()))
        else:
            key = (f"{path.parent.stem}:{path.stem}", path)
            self.browsed[key] = "File"
            self.refresh_catalog()
        self._activate_source(key)
        self.table.select(key)

    def _activate_source(self, key):
        if key is not None:
            self.source = key
            self._inspect()

    def _inspect(self, event=None):
        signal, ground = self._pins()
        self.source_error = None
        side = self.get_side()
        try:
            if self.source:
                part_id, path = self.source
                self.part = read_base_part(path, signal, ground, side, approved=True, part_id=part_id)
            elif self.part:
                role = "signal" if signal != self.part["signal_pad"] else "ground"
                if (signal, ground) != (self.part["signal_pad"], self.part["ground_pad"]):
                    active = self._active_key()
                    expected = self.part["sha256"]
                    if not active or hashlib.sha256(active[1].read_bytes()).hexdigest() != expected:
                        raise PinoutError(role, "Select the source footprint to check the edited pinout")
                    inspected = read_base_part(active[1], signal, ground, side, approved=True, part_id=active[0])
                    if inspected["sha256"] != expected:
                        raise PinoutError(role, "Connector source changed during inspection. Select it again.")
                    self.part = inspected
                    self.source = active
                else:
                    self.part["side"] = side
        except (OSError, ValueError, RuntimeError) as error:
            self.source_error = error if isinstance(error, RFError) else RFError(str(error))
        self._update_form()
        self._render_rows()
        self.on_change()

    def _update_form(self):
        active = self._active_key()
        part_id = active[0] if active else (self.part or {}).get("part_id", "")
        self.active.SetLabel(part_id)
        self.active.SetToolTip(str(active[1]) if active else part_id)
        self.orientation.show_side(self.get_side())
        invalid = self.source_error.role if isinstance(self.source_error, PinoutError) else None
        for role, marker in self.pin_markers.items():
            message = str(self.source_error) if role == invalid else ""
            marker.SetLabel(STATUS_GLYPH["error"] if message else " ")
            marker.SetToolTip(message)
            self.pin_fields[role].SetToolTip(message)

    def focus_finding(self, error):
        if isinstance(error, PinoutError):
            self.tabs.SetSelection(1)
            control = self.pin_fields[error.role]
            control.SetFocus()
            control.SelectAll()
        else:
            self.tabs.SetSelection(0)
            control = self.table.filters[0] if self.catalog else self.browse
            control.SetFocus()
        return control


class LayerCrossSection(wx.Panel):
    def __init__(self, parent):
        super().__init__(parent)
        self.SetName("Layer cross-section schematic")
        self.SetBackgroundStyle(wx.BG_STYLE_PAINT)
        self.SetMinSize(self.FromDIP(wx.Size(355, 238)))
        self.Bind(wx.EVT_PAINT, self._paint)
        self.count = 4
        self.exit_layer = 3
        self.side = "front"

    def show_layers(self, count, exit_layer, side):
        self.count, self.exit_layer, self.side = count, exit_layer, side
        self.Refresh()

    def _rows(self):
        known = [1, self.exit_layer, self.count] if self.exit_layer is not None else [1, self.count]
        rows = [(1, "Top · L1")]
        for upper, lower in zip(known, known[1:]):
            gap = lower - upper - 1
            if gap:
                rows.append((None, "1 layer" if gap == 1 else f"{gap} layers"))
            label = "Bottom" if lower == self.count else "Signal exit"
            rows.append((lower, f"{label} · L{lower}"))
        return rows

    def _paint(self, event):
        dc = wx.AutoBufferedPaintDC(self)
        background, text, accent = _drawing_colours()
        dc.SetBackground(wx.Brush(background))
        dc.Clear()
        dc.SetTextForeground(text)
        unit = self.FromDIP
        width, height = self.GetClientSize()
        rows = self._rows()
        step = unit(26)
        y = max(unit(36), (height - step * (len(rows) - 1)) // 2)
        ys = [y + index * step for index in range(len(rows))]
        label_width = max(dc.GetTextExtent(label).width for _, label in rows)
        board_left = label_width + unit(26)
        board_right = min(width - unit(14), board_left + unit(410))
        if board_right - board_left < unit(100):
            return
        center = board_left + (board_right - board_left) // 3
        top, bottom = ys[0], ys[-1]
        dc.SetPen(wx.TRANSPARENT_PEN)
        dc.SetBrush(wx.Brush(_blend(background, accent, .12)))
        dc.DrawRectangle(board_left, top, board_right - board_left, bottom - top)
        for (physical, label), y in zip(rows, ys):
            dc.DrawText(label, unit(12), y - dc.GetCharHeight() // 2)
            if physical is None:
                dc.SetPen(wx.Pen(_blend(background, text, .45), unit(1), wx.PENSTYLE_SHORT_DASH))
            else:
                dc.SetPen(wx.Pen(_blend(background, text, .62), unit(2)))
            dc.DrawLine(board_left, y, board_right, y)

        mount_y = top if self.side == "front" else bottom
        _draw_connector(dc, center, mount_y, self.side, background, text, unit)
        direction = -1 if self.side == "front" else 1
        mount_label = "Front mount" if self.side == "front" else "Back mount"
        dc.DrawText(mount_label, center + unit(34), mount_y + direction * unit(14) - dc.GetCharHeight() // 2)
        if self.exit_layer is None:
            return
        exit_y = next(y for (physical, _), y in zip(rows, ys) if physical == self.exit_layer)
        cap = unit(5)
        dc.SetPen(wx.Pen(accent, unit(2)))
        dc.SetBrush(wx.Brush(background))
        dc.DrawRectangle(center - cap, min(mount_y, exit_y), 2 * cap, abs(exit_y - mount_y))
        trace_end = board_right - unit(20)
        dc.SetPen(wx.Pen(accent, unit(3)))
        dc.DrawLine(center + cap, exit_y, trace_end, exit_y)
        dc.DrawLine(trace_end - unit(6), exit_y - unit(5), trace_end, exit_y)
        dc.DrawLine(trace_end - unit(6), exit_y + unit(5), trace_end, exit_y)
        label = "Exit trace"
        dc.DrawText(label, trace_end - dc.GetTextExtent(label).width, exit_y - dc.GetCharHeight() - unit(3))


class LayersPage(wx.Panel):
    def __init__(self, parent, on_change):
        super().__init__(parent)
        self.on_change = on_change
        self.side = "front"
        self.count = wx.SpinCtrl(self, min=MIN_COPPER_LAYERS, max=MAX_COPPER_LAYERS,
                                 initial=4, style=wx.SP_ARROW_KEYS | wx.TE_PROCESS_ENTER)
        self.count.SetName("PCB copper layers")
        self.count.Bind(wx.EVT_SPINCTRL, self._change_count)
        self.count.Bind(wx.EVT_TEXT_ENTER, self._change_count)
        self.count.Bind(wx.EVT_KILL_FOCUS, self._change_count)
        self.exit = wx.Choice(self)
        self.exit.SetName("Signal exit layer")
        self.exit.SetMinSize(self.FromDIP(wx.Size(82, -1)))
        self.exit.Bind(wx.EVT_CHOICE, self._change_exit)
        self.required = wx.StaticText(self, label="Select a signal exit layer")
        self.required.SetForegroundColour(status_colour("error"))
        controls = wx.FlexGridSizer(2, 3, self.FromDIP(8), self.FromDIP(10))
        for label, control, finding in (("PCB copper layers", self.count, None),
                                        ("Signal exit layer", self.exit, self.required)):
            controls.Add(wx.StaticText(self, label=label), 0, wx.ALIGN_CENTER_VERTICAL)
            controls.Add(control, 0, wx.EXPAND)
            if finding:
                controls.Add(finding, 0, wx.ALIGN_CENTER_VERTICAL | wx.RESERVE_SPACE_EVEN_IF_HIDDEN)
            else:
                controls.AddSpacer(0)
        cross_section = wx.StaticBoxSizer(wx.VERTICAL, self, "Layer cross-section")
        self.preview = LayerCrossSection(cross_section.GetStaticBox())
        cross_section.Add(self.preview, 1, wx.EXPAND | wx.ALL, self.FromDIP(8))
        layout = wx.BoxSizer(wx.VERTICAL)
        layout.Add(controls, 0, wx.ALL, self.FromDIP(12))
        layout.Add(cross_section, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, self.FromDIP(12))
        self.SetSizer(layout)
        self.set_layers(4, 3)

    def set_layers(self, count, exit_layer):
        self._count = count
        self.count.SetValue(count)
        self._set_exits(exit_layer)

    def _set_exits(self, exit_layer):
        self.exits = copper_layers(self._count)[1:-1]
        self.exit.SetItems([f"L{layer}" for layer in self.exits])
        selection = self.exits.index(exit_layer) if exit_layer in self.exits else wx.NOT_FOUND
        self.exit.SetSelection(selection)
        self._update_cross_section()

    def get_layers(self):
        selection = self.exit.GetSelection()
        return self._count, self.exits[selection] if selection != wx.NOT_FOUND else None

    def set_connector(self, part, side=None):
        self.side = side or (part or {}).get("side", "front")
        self._update_cross_section()

    def _update_cross_section(self):
        count, exit_layer = self.get_layers()
        self.required.Show(exit_layer is None)
        self.preview.show_layers(count, exit_layer, self.side)
        self.Layout()

    def _change_count(self, event):
        count = self.count.GetValue()
        if count != self._count:
            _, exit_layer = self.get_layers()
            self._count = count
            self._set_exits(exit_layer)
            self.on_change()
        event.Skip()

    def _change_exit(self, event):
        self._update_cross_section()
        self.on_change()

    def focus_finding(self, error):
        control = self.count if "count" in str(error).casefold() else self.exit
        control.SetFocus()
        return control
