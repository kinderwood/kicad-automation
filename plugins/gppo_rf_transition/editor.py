"""Native, live Transition definition editor."""

from copy import deepcopy
from dataclasses import replace

import wx

from .editor_controls import DASH, FieldMarker, LayerTable, NumericEntry, dimension_label
from .kicad_ui.appearance import ui_palette
from .kicad_ui.dimensions import DimensionInput
from .kicad_ui.units import normalize_unit, parse_dimension
from .kicad_ui.shell import SteppedDialog
from .kicad_ui.status import MISSING
from .kicad_ui.tables import TableTextCell
from .model import default_recipe, override_layers
from .preview import TransitionPreview


SIGNAL_VIAS = 0
GROUND_VIAS = 1
SIGNAL_EXIT = 2
LAYERS = 3
TABS = ("Signal vias", "Ground vias", "Signal exit", "Layers")
VIA_TYPES = {"Microvia": "microvia", "Through": "through"}
PATTERNS = {"Stacked": "stacked", "Staggered": "staggered"}
RULE_MARKERS = {
    "ground-land-overlap": ("ground_ring.count",),
    "exit-corridor": ("ground_ring.start_deg", "ground_ring.end_deg"),
}


def parameter(parameters, path):
    value = parameters
    for part in path.split("."):
        value = value[part]
    return value


def set_parameter(parameters, path, value):
    keys = path.split(".")
    container = parameters if len(keys) == 1 else parameters[keys[0]]
    container[keys[-1]] = value


class RFRecipeEditor(wx.Panel):
    """Keep one canonical draft and retain unparseable input at its control."""

    def __init__(self, parent, on_edit):
        super().__init__(parent)
        self.on_edit = on_edit
        self.unit = "mil"
        self.fields, self.field_paths, self.field_marks = {}, {}, {}
        self.kinds, self.entries = {}, {}
        self.dimensions = {}
        self.compact_grids = []
        self.layer_entries, self.inherited_units, self.layer_rows, self.problems = {}, {}, [], {}
        self.pending_layer = None
        self.selected_layer = None
        self.geometry = {}

        inset = self.FromDIP(SteppedDialog.TAB_INSET)
        body = wx.FlexGridSizer(cols=2, vgap=0, hgap=inset)
        body.AddGrowableRow(0)
        body.AddGrowableCol(0, 53)
        body.AddGrowableCol(1, 47)
        self.SetSizer(body)
        self.SetMinSize((0, -1))
        definition_panel = wx.Panel(self)
        definition_panel.SetMinSize((self.FromDIP(363), -1))
        definition_box = wx.StaticBox(definition_panel, label="Transition definition")
        self.definition = wx.StaticBoxSizer(definition_box, wx.VERTICAL)
        definition_panel.SetSizer(self.definition)
        self.pages = wx.Notebook(definition_box)
        self.pages.SetName("Transition definition")
        self.build_tabs()
        self.definition.Add(self.pages, 0, wx.EXPAND | wx.ALL, inset)
        body.Add(definition_panel, 1, wx.EXPAND)
        self.preview = TransitionPreview(self, self.select_layer)
        body.Add(self.preview, 1, wx.EXPAND)
        self.pages.Bind(wx.EVT_NOTEBOOK_PAGE_CHANGED, self.tab_changed)
        self.pages.Bind(wx.EVT_SIZE, self.notebook_resized)
        self.set_recipe(default_recipe())
        self.apply_theme()

    def build_tabs(self):
        page = self.tab(SIGNAL_VIAS)
        form = self.section(page, "Signal microvia", (84, 84), reflow=True)
        self.add_field(form, SIGNAL_VIAS, "signal_via.drill", "Hole", "length", "Signal via hole")
        self.add_field(form, SIGNAL_VIAS, "signal_via.diameter", "Pad", "length", "Signal via pad")

        page = self.tab(GROUND_VIAS)
        form = self.section(page, "Vias", (64, 58), reflow=True)
        self.via_type = self.add_field(form, GROUND_VIAS, "ground_via.via_type", "Type",
                                      choices=VIA_TYPES)
        self.pattern = self.add_field(form, GROUND_VIAS, "ground_via.construction", "Pattern",
                                      choices=PATTERNS)
        self.add_field(form, GROUND_VIAS, "ground_via.drill", "Hole", "length", "Ground via hole")
        self.add_field(form, GROUND_VIAS, "ground_via.diameter", "Pad", "length", "Ground via pad")
        form = self.section(page, "Radial Pattern", (64, 44))
        self.add_field(form, GROUND_VIAS, "ground_ring.radius", "Radius", "length")
        self.add_field(form, GROUND_VIAS, "ground_ring.count", "Count", "integer")
        self.add_field(form, GROUND_VIAS, "ground_ring.start_deg", "Start", "angle", "Start angle")
        self.add_field(form, GROUND_VIAS, "ground_ring.end_deg", "End", "angle", "End angle")
        self.pitch = self.add_readout(form, "Pitch", width=90)

        page = self.tab(SIGNAL_EXIT)
        form = self.section(page, "Transmission line geometry", (100, 84), reflow=True)
        self.add_field(form, SIGNAL_EXIT, "trace_width", "Trace width", "length")
        self.add_field(form, SIGNAL_EXIT, "ground_pour_gap", "Ground gap", "length")
        self.channel_width = self.add_readout(form, "Channel width")

        page = self.tab(LAYERS)
        self.layer_table = LayerTable(page, self.select_layer, self.layer_edited, self.layer_typing,
                                      self.layer_unit_changed, self.layer_edit_finished)
        self.layer_table.SetName("Layer copper and antipad diameters")
        page.GetSizer().Add(self.layer_table, 1, wx.EXPAND | wx.ALL, self.FromDIP(12))

    def tab(self, index):
        panel = wx.Panel(self.pages) if index == LAYERS else wx.ScrolledWindow(self.pages)
        if index != LAYERS:
            panel.SetScrollRate(self.FromDIP(8), 0)
        panel.SetSizer(wx.BoxSizer(wx.VERTICAL))
        self.pages.AddPage(panel, TABS[index])
        return panel

    def section(self, page, title, label_widths, *, reflow=False):
        panel = wx.Panel(page, style=wx.BORDER_SIMPLE)
        outer = wx.BoxSizer(wx.VERTICAL)
        caption = wx.StaticText(panel, label=title)
        caption.SetFont(caption.GetFont().Bold())
        outer.Add(caption, 0, wx.EXPAND | wx.BOTTOM, self.FromDIP(5))
        work = wx.FlexGridSizer(cols=6, hgap=self.FromDIP(6), vgap=self.FromDIP(5))
        work.AddGrowableCol(1)
        work.AddGrowableCol(4)
        if reflow:
            self.compact_grids.append(work)
        outer.Add(work, 0, wx.EXPAND)
        outer_item = wx.BoxSizer(wx.VERTICAL)
        outer_item.Add(outer, 0, wx.EXPAND | wx.ALL, self.FromDIP(9))
        panel.SetSizer(outer_item)
        page.GetSizer().Add(panel, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.TOP,
                            self.FromDIP(12 if page.GetSizer().GetItemCount() == 0 else 8))
        return panel, work, label_widths

    def add_label(self, form, label):
        parent, work, label_widths = form
        column = (work.GetItemCount() % 6) // 3
        caption = wx.StaticText(parent, label=f"{label}:")
        width = min(self.FromDIP(label_widths[column]), caption.GetBestSize().width + self.FromDIP(15))
        caption.SetMinSize((width, -1))
        work.Add(caption, 0, wx.ALIGN_CENTER_VERTICAL)

    def add_field(self, form, tab, path, label, kind=None, accessible=None, choices=None):
        parent, work, _widths = form
        self.add_label(form, label)
        border = wx.Panel(parent)
        interior = wx.BoxSizer(wx.VERTICAL)
        if choices:
            control = wx.Choice(border, choices=list(choices))
            control.Bind(wx.EVT_CHOICE, lambda event: self.choice_changed(path, event))
        else:
            if kind == "length":
                field = DimensionInput(border)
                self.dimensions[path] = field
                field.bind_changed(lambda event=None: self.dimension_committed(path, event))
                control = field.text
            else:
                control = wx.TextCtrl(border)
            self.kinds[path] = (accessible or label, kind)
            control.Bind(wx.EVT_TEXT, lambda event: self.text_changed(path, event))
        control.SetName(accessible or label)
        control.SetMinSize((self.FromDIP(70), control.GetBestSize().height))
        interior.Add(self.dimensions.get(path, control), 1, wx.EXPAND | wx.ALL, self.FromDIP(1))
        border.SetSizer(interior)
        work.Add(border, 1, wx.EXPAND)
        marker = FieldMarker(parent)
        work.Add(marker, 0, wx.ALIGN_CENTER_VERTICAL)
        self.fields[path] = control
        self.field_paths[path] = tab
        self.field_marks[path] = border, marker
        return control

    def add_readout(self, form, label, width=None):
        parent, work, _widths = form
        self.add_label(form, label)
        control = TableTextCell(parent, DASH, background=ui_palette().panel)
        control.SetName(label)
        control.SetMinSize(self.FromDIP((width or 70, 30)))
        work.Add(control, 0, wx.EXPAND if width is None else wx.ALIGN_LEFT)
        return control

    def fit_tab(self):
        page = self.pages.GetCurrentPage()
        if page:
            layers = self.pages.GetSelection() == LAYERS
            chrome = self.FromDIP(44)
            content = page.GetSizer().GetMinSize().height
            if layers:
                # The grid scrolls inside the available editor height.
                content = self.layer_table.content_height() + self.FromDIP(24)
            height = content + chrome + (0 if layers else self.FromDIP(12))
            self.definition.GetItem(self.pages).SetProportion(1 if layers else 0)
            self.pages.SetMaxSize((-1, height if layers else -1))
            self.pages.SetMinSize((self.FromDIP(330), chrome if layers else height))
            self.definition.Layout()
            page.Layout()

    def notebook_resized(self, event):
        # Measure the native labels, dimension selectors and validation icons
        # before placing two fields together. Font and GTK metrics vary.
        available = event.GetSize().width - self.FromDIP(50)
        changed = False
        for layout in self.compact_grids:
            widths = [0] * 6
            for index, item in enumerate(layout.GetChildren()):
                column = index % 6
                widths[column] = max(widths[column], item.CalcMin().width)
            columns = 6 if sum(widths) + 5 * layout.GetHGap() <= available else 3
            if columns != layout.GetCols():
                if columns == 3:
                    layout.RemoveGrowableCol(4)
                layout.SetCols(columns)
                if columns == 6:
                    layout.AddGrowableCol(4)
                changed = True
        if changed:
            self.fit_tab()
        event.Skip()

    def tab_changed(self, event):
        self.fit_tab()
        if event.GetSelection() == LAYERS:
            self.layer_table.select_layer(self.selected_layer, reveal=True)
        event.Skip()

    def set_recipe(self, recipe):
        self.layer_table.DisableCellEditControl()
        self.recipe = deepcopy(recipe)
        settings = self.recipe["parameters"]
        self.part = self.recipe["dependencies"]["base_part"]
        self.mount_side = self.part.get("side", "front") if self.part else "front"
        self.count, self.exit_layer = settings["copper_layer_count"], settings["signal_layer"]
        self.signal_type = self.part.get("mount") if self.part else None
        self.eligible = override_layers(self.part, self.count, self.exit_layer)
        self.selected_layer = None
        self.pending_layer = None
        self.entries = {}
        self.layer_entries = {}
        self.inherited_units = {}
        fallbacks = default_recipe()["parameters"]
        for path, (label, kind) in self.kinds.items():
            data = settings
            if path.startswith("signal_via.") and data["signal_via"] is None:
                data = fallbacks
            self.entries[path] = NumericEntry.from_value(label, kind, parameter(data, path))
        for group in ("signal_pads", "antipads"):
            diameters = settings[group]
            for key in ("mount", "exit"):
                path = f"{group}.{key}"
                self.layer_entries[path] = self.create_layer_entry(path, diameters[key])
            for row in diameters["overrides"]:
                path = f"{group}.overrides.{row['layer']}"
                self.layer_entries[path] = self.create_layer_entry(path, row["diameter"])
        self.via_type.SetSelection(list(VIA_TYPES.values()).index(settings["ground_via"]["via_type"]))
        self.ground_pattern = settings["ground_via"]["construction"] or "stacked"
        self.update_modes()
        self.set_review({"geometry": {}, "findings": []})
        self.pages.ChangeSelection(SIGNAL_VIAS)
        self.fit_tab()

    def apply_source_defaults(self, part):
        entry = self.entries["ground_ring.radius"]
        original = default_recipe()["parameters"]["ground_ring"]["radius"]
        if not entry.invalid and entry.value == original:
            radius = default_recipe(part)["parameters"]["ground_ring"]["radius"]
            entry = NumericEntry.from_value(entry.label, entry.kind, radius, entry.unit)
            self.entries["ground_ring.radius"] = entry
            self.show_entry("ground_ring.radius", entry, True)

    def set_context(self, part, copper_count, exit_layer, mount_side, signal_type):
        if (part, copper_count, exit_layer, mount_side, signal_type) == (
                self.part, self.count, self.exit_layer, self.mount_side, self.signal_type):
            return
        previous_type = self.signal_type
        self.part, self.count, self.exit_layer, self.mount_side = part, copper_count, exit_layer, mount_side
        self.signal_type = signal_type
        context = dict(part, side=mount_side) if part else None
        self.eligible = override_layers(context, copper_count, exit_layer)
        if self.signal_type != previous_type:
            self.update_modes()

    def update_modes(self):
        for path, entry in self.entries.items():
            active = not (path.startswith("signal_via.") and self.signal_type != "SMD")
            self.show_entry(path, entry, active)
        through = self.via_type.GetStringSelection() == "Through"
        self.pattern.SetItems([DASH] if through else list(PATTERNS))
        self.pattern.SetSelection(0 if through else list(PATTERNS.values()).index(self.ground_pattern))
        self.pattern.Enable(not through)

    def show_entry(self, path, entry, active):
        control = self.fields[path]
        value = entry.raw if active else DASH
        if path in self.dimensions:
            field = self.dimensions[path]
            field.Enable(active)
            field.units.SetStringSelection(normalize_unit(entry.unit))
            if active and not entry.invalid:
                _, _, value = parse_dimension(entry.raw, entry.unit)
        else:
            control.Enable(active)
        if control.GetValue() != value:
            control.ChangeValue(value)

    def dimension_committed(self, path, event):
        field = self.dimensions[path]
        entry = self.entries[path]
        if event is None:
            # Enter or blur normalized a suffix. Keep the exact value from typing.
            self.entries[path] = replace(entry, raw=field.GetValue())
        else:
            unit = field.units.GetStringSelection()
            if normalize_unit(entry.unit) != unit:
                self.entries[path] = entry.with_text(field.GetValue(), unit)
                self.on_edit()

    def text_changed(self, path, event):
        unit = self.dimensions[path].units.GetStringSelection() if path in self.dimensions else None
        new = self.entries[path].with_text(event.GetString(), unit)
        if new != self.entries[path]:
            self.entries[path] = new
            self.on_edit()
        event.Skip()

    def choice_changed(self, path, event):
        if path == "ground_via.construction":
            self.ground_pattern = PATTERNS.get(self.pattern.GetStringSelection(), self.ground_pattern)
        else:
            self.update_modes()
        self.on_edit()
        event.Skip()

    def active_entries(self):
        fields = {path: entry for path, entry in self.entries.items()
                  if not (self.signal_type != "SMD" and path.startswith("signal_via."))}
        for path, entry in self.effective_layer_entries().items():
            if self.layer_path_active(path):
                fields[path] = entry
        return fields

    def effective_layer_entries(self):
        entries = self.layer_entries.copy()
        if self.pending_layer:
            path, entry, _original = self.pending_layer
            entries[path] = entry
        return entries

    def layer_path_active(self, path):
        _group, key, *row = path.split(".")
        return key != "overrides" or int(row[0]) in self.eligible

    def draft_parameters(self):
        settings = deepcopy(self.recipe["parameters"])
        if self.signal_type != "SMD":
            settings["signal_via"] = None
        elif settings["signal_via"] is None:
            settings["signal_via"] = {}
        settings["copper_layer_count"], settings["signal_layer"] = self.count, self.exit_layer
        settings["clock_deg"] = 0.0
        kind = VIA_TYPES[self.via_type.GetStringSelection()]
        settings["ground_via"].update(via_type=kind,
                                     construction=self.ground_pattern if kind == "microvia" else None)
        for group in ("signal_pads", "antipads"):
            settings[group]["overrides"] = []
        for path, entry in self.active_entries().items():
            if ".overrides." in path:
                group, _key, layer = path.split(".")
                settings[group]["overrides"].append({"layer": int(layer), "diameter": entry.value})
            else:
                set_parameter(settings, path, entry.value)
        return settings

    def draft_errors(self):
        return [entry.finding(path) for path, entry in self.active_entries().items() if entry.invalid]

    def draft_state(self):
        invalid = tuple((path, entry.raw) for path, entry in self.active_entries().items() if entry.invalid)
        return self.draft_parameters(), invalid

    def create_layer_entry(self, path, value, row=None):
        group, key, *_layer = path.split(".")
        label = "Tuned copper" if group == "signal_pads" else "Antipad"
        prefix = f"L{row}" if row else key.capitalize()
        return NumericEntry.from_value(f"{prefix} {label.lower()}", "length", value,
                                       unit=self.inherited_units.get(path, "mil"),
                                       optional=group == "signal_pads")

    def table_entry(self, path, row, column):
        if path in self.layer_entries:
            return self.layer_entries[path]
        return self.create_layer_entry(path, row[column], row["layer"])

    def layer_position(self, path):
        for row in self.layer_rows:
            for column in ("tuned", "antipad"):
                if path == row[f"{column}_target"]:
                    return row, column
        return None, None

    def layer_typing(self, index, column, raw):
        row = self.layer_rows[index]
        path = self.layer_table.target(index, column)
        if path:
            prior = self.table_entry(path, row, "tuned" if column == 2 else "antipad")
            if self.pending_layer and self.pending_layer[0] == path:
                prior = self.pending_layer[2]
            edit = prior.with_text(raw)
            changed = edit.invalid or edit.value != prior.value or path in self.layer_entries
            pending = (path, edit, prior) if changed and edit != prior else None
            if pending != self.pending_layer:
                self.pending_layer = pending
                self.on_edit()

    def layer_edit_finished(self, path):
        if self and not self.IsBeingDeleted() and self.pending_layer and self.pending_layer[0] == path:
            self.pending_layer = None
            self.on_edit()

    def layer_edited(self, path, raw):
        row, column = self.layer_position(path)
        if row is None:
            return
        prior = self.table_entry(path, row, column)
        # Live review already shows the typed diameter. Compare the committed
        # value with the inherited diameter from before the edit.
        if self.pending_layer and self.pending_layer[0] == path:
            prior = self.pending_layer[2]
        updated = prior.with_text(raw)
        self.pending_layer = None
        if path in self.layer_entries or prior.value != updated.value or updated.invalid:
            self.layer_entries[path] = updated
        elif prior.unit != updated.unit:
            self.inherited_units[path] = updated.unit
        self.on_edit()

    def layer_unit_changed(self, path, unit):
        row, column = self.layer_position(path)
        if row is None:
            return
        entry = self.table_entry(path, row, column)
        if entry.value is None or entry.invalid:
            return
        changed = replace(entry, unit=unit, raw=dimension_label(entry.value, unit))
        if path in self.layer_entries:
            self.layer_entries[path] = changed
        else:
            # Remember display units on inherited rows without creating an override.
            self.inherited_units[path] = unit
        self.update_layer_table()

    def select_layer(self, layer):
        if layer == self.selected_layer:
            return
        self.selected_layer = layer
        self.layer_table.select_layer(layer, reveal=self.pages.GetSelection() == LAYERS)
        if layer is not None:
            self.preview.set_layer(layer)

    def layer_values(self):
        values, units = [], {}
        for row in self.layer_rows:
            layer = row["layer"]
            base = row["base"]
            if layer == self.geometry.get("disc_layer") and base is not None:
                label = "Disc " + dimension_label(base, self.unit)
            elif base is not None:
                via = self.signal_type == "SMD" and layer != self.geometry.get("mount_layer")
                label = ("Via pad " if via else "Land ") + dimension_label(base, self.unit)
            elif self.signal_type == "PTH" and row["hole"] is not None:
                label = "Barrel " + dimension_label(row["hole"], self.unit)
            else:
                label = DASH
            row_values = [f"L{layer}", label]
            for column in ("tuned", "antipad"):
                target = row.get(f"{column}_target")
                text = DASH
                if target:
                    entry = self.table_entry(target, row, column)
                    if entry.value is not None and not entry.invalid:
                        units[target] = entry.unit
                        text = dimension_label(entry.value, units[target])
                    else:
                        text = entry.raw if entry.invalid else entry.raw or DASH
                row_values.append(text)
            values.append(row_values)
        return values, units

    def update_layer_table(self):
        values, units = self.layer_values()
        self.layer_table.set_rows(self.layer_rows, values, units, self.problems)
        if self.pages.GetSelection() == LAYERS:
            self.fit_tab()

    def set_review(self, review):
        self.geometry = review.get("geometry") or {}
        self.layer_rows = self.geometry.get("layers", [])
        self.problems = {}
        for finding in review.get("findings", ()):
            markers = RULE_MARKERS.get(finding["code"], finding.get("targets", ()))
            for path in markers:
                prior = self.problems.get(path)
                self.problems[path] = prior + "\n" + finding["message"] if prior else finding["message"]
        self.update_field_marks()
        self.update_readouts()
        self.update_layer_table()
        self.preview.set_geometry(self.geometry)
        if self.selected_layer not in {row["layer"] for row in self.layer_rows}:
            layer = self.geometry.get("signal_layer")
            if layer is None and self.layer_rows:
                layer = self.layer_rows[0]["layer"]
            self.select_layer(layer)
        else:
            self.preview.set_layer(self.selected_layer)

    def update_readouts(self):
        pitch = self.geometry.get("ring_pitch")
        self.pitch.SetLabel(DASH if pitch is None else f"{pitch:.12g}°")
        self.channel_width.SetLabel(dimension_label(self.geometry.get("channel_width"), self.unit))

    def set_unit(self, unit):
        self.unit = unit
        self.preview.set_unit(unit)
        self.update_readouts()
        self.update_layer_table()

    def update_field_marks(self):
        palette = ui_palette()
        for path, (border, marker) in self.field_marks.items():
            message = self.problems.get(path, "")
            marker.set_problem(bool(message))
            border.SetBackgroundColour(palette.status[MISSING] if message else palette.panel)
            border.Refresh()
            self.fields[path].SetToolTip(message)

    def focus_parameter(self, path):
        if path in self.fields:
            self.pages.ChangeSelection(self.field_paths[path])
            self.fit_tab()
            return self.fields[path]
        row, column = self.layer_position(path)
        if row is not None:
            self.pages.ChangeSelection(LAYERS)
            self.fit_tab()
            self.select_layer(row["layer"])
            column_index = 2 if column == "tuned" else 3
            self.layer_table.SetGridCursor(row["layer"] - 1, column_index)
            self.layer_table.MakeCellVisible(row["layer"] - 1, column_index)
            return self.layer_table
        return None

    def apply_theme(self):
        palette = ui_palette()
        for readout in (self.pitch, self.channel_width):
            readout.set_colours(palette.panel, palette.text)
        self.layer_table.apply_theme()
        self.update_field_marks()
        self.Refresh()
