"""KiCad entry point for the GPPO RF Transition Designer."""

from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
from threading import Thread

import pcbnew
import wx
from wx.lib.wordwrap import wordwrap

from .catalog import connector_scan
from .connector import ConnectorPage
from .editor import RFRecipeEditor
from .kicad_ui import icons
from .kicad_ui.appearance import ui_palette
from .kicad_ui.shell import SteppedDialog, Toolbar, UnitButton
from .kicad_ui.status import DONE, MISSING, OPTIONAL, Line
from .kicad_ui.tables import FilteredTable
from .layers import LayersPage
from .model import (RFError, RFExistsError, artifact_path, canonical, capability_report,
                    default_recipe, list_library, load_artifact, make_artifact, recipe_warnings,
                    save_artifact)


TITLE = "GPPO RF Transition Designer"
STEPS = ("Transitions Library", "Connector", "Layers", "Transition")
DESCRIPTIONS = ("Open a transition or create one in this library.",
                "Select the specified connector footprint.",
                "Set the mount side, copper layer count and signal exit.",
                "Edit the transition recipe and preview its geometry.")
COLUMNS = (
    ("name", "Name", "Search name"),
    ("connector", "Connector", "Search connector"),
    ("pin_type", "Signal pin type", ("All types", "Through-hole", "SMD")),
    ("side", "Side", ("All sides", "Front", "Back")),
    ("copper_layer_count", "# PCB layers", ("All counts",)),
    ("exit_layer", "Signal layer", ("All layers",)),
    ("last_saved", "Last saved", None),
)
ARTWORK = ("left", "right", "save", "reload", "info", "new_generic", "directory_open",
           "duplicate", *UnitButton.ICONS.values())


class TransitionNameDialog(wx.Dialog):
    """Ask for only the new transition name."""

    def __init__(self, parent, title, action, name=""):
        super().__init__(parent, title=title)
        row = wx.BoxSizer(wx.HORIZONTAL)
        row.Add(wx.StaticText(self, label="Name:"), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
        self.name = wx.TextCtrl(self, value=name, size=self.FromDIP((300, -1)))
        self.name.SetName("Name")
        self.name.SetHint("Name of the new transition")
        row.Add(self.name, 1, wx.EXPAND)
        buttons = wx.BoxSizer(wx.HORIZONTAL)
        accept = wx.Button(self, wx.ID_OK, label=action)
        accept.SetDefault()
        accept.Bind(wx.EVT_BUTTON, self.accept)
        buttons.Add(accept, 0, wx.RIGHT, 8)
        buttons.Add(wx.Button(self, wx.ID_CANCEL))
        layout = wx.BoxSizer(wx.VERTICAL)
        layout.Add(row, 0, wx.EXPAND | wx.ALL, 12)
        layout.Add(buttons, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 12)
        self.SetSizerAndFit(layout)
        self.name.SetFocus()
        self.name.SelectAll()
        self.CentreOnParent()

    def accept(self, event):
        try:
            artifact_path(self.GetParent().library_folder, self.value)
        except RFError as error:
            wx.MessageBox(str(error), self.GetTitle(), wx.OK | wx.ICON_ERROR, self)
            self.name.SetFocus()
            return
        event.Skip()

    @property
    def value(self):
        return self.name.GetValue().strip()


class ReplaceTransitionDialog(wx.Dialog):
    def __init__(self, parent, name):
        super().__init__(parent, title="Replace transition?")
        width = self.FromDIP(414)
        text = wx.StaticText(self)
        dc = wx.ClientDC(text)
        dc.SetFont(text.GetFont())
        text.SetLabel(wordwrap(f"Replace {name} in this library?", width, dc))
        text.SetMinSize((width, -1))
        buttons = wx.BoxSizer(wx.HORIZONTAL)
        buttons.Add(wx.Button(self, wx.ID_OK, "Replace"), 0, wx.RIGHT, 8)
        cancel = wx.Button(self, wx.ID_CANCEL)
        cancel.SetDefault()
        cancel.SetFocus()
        buttons.Add(cancel)
        layout = wx.BoxSizer(wx.VERTICAL)
        layout.Add(text, 0, wx.EXPAND | wx.ALL, 12)
        layout.Add(buttons, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 12)
        self.SetSizerAndFit(layout)
        self.CentreOnParent()


class RFDesignerDialog(SteppedDialog):
    """Browse saved transitions and keep the current recipe open independently."""

    def __init__(self, parent=None, *, config=None, connector_catalog=None):
        super().__init__(parent, title=TITLE, style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        self.config = config if config is not None else self.user_config()
        documents = Path(wx.StandardPaths.Get().GetDocumentsDir())
        if documents == Path.home():
            documents /= "Documents"
        default_folder = documents / "RF Transitions"
        self.library_folder = Path(self.config.Read("library_folder", str(default_folder))).resolve()
        self.active_name = ""
        self.active_path = None
        self.saved_artifact = None
        self.saved_draft = None
        self.source_defaults_applied = False
        self.checked_geometry = None
        self.candidate = None
        self.validation_error = None
        self.catalog = {}
        self.connector_catalog = connector_catalog
        self.connector_scan_started = False
        self.connector_scan_running = False
        self.current_step = 0
        self.messages = wx.TextCtrl(self, style=wx.TE_MULTILINE | wx.TE_READONLY)
        toolbar = self.build_toolbar()
        self.build_shell(toolbar, STEPS, (), DESCRIPTIONS[0], self.select_step, self.go_to_finding,
                         messages=self.messages, identity=self.build_identity,
                         guidance_sizes=list(zip(DESCRIPTIONS, (1, 2, 2, 1))))
        self.build_library(self.pages[0])
        connector_page = self.pages[1]
        connector_page.SetScrollRate(0, 0)
        self.connector = ConnectorPage(connector_page, self.TAB_INSET, self.connector_changed, self.log)
        self.connector.notebook.Bind(wx.EVT_NOTEBOOK_PAGE_CHANGED, self.connector_tab_changed)
        connector_page.GetSizer().Add(self.connector, 1, wx.EXPAND)
        layers_page = self.pages[2]
        self.layers = LayersPage(layers_page, self.change_layer_settings, self.connector.set_side)
        layers_page.GetSizer().Add(self.layers, 0, wx.EXPAND | wx.ALL, self.TAB_INSET)
        layers_page.FitInside()
        self.Layout()
        editor_page = self.pages[-1]
        self.recipe_editor = RFRecipeEditor(editor_page, self.refresh_draft, self.validate_preview)
        editor_page.GetSizer().Add(self.recipe_editor, 1, wx.EXPAND)
        editor_page.FitInside()
        self.Bind(wx.EVT_CLOSE, self.close)
        self.Bind(wx.EVT_BUTTON, self.close, id=wx.ID_CANCEL)
        self.Bind(wx.EVT_SYS_COLOUR_CHANGED, self.system_colours_changed)
        self.apply_theme()
        self.refresh_catalog()
        self.show_step(0)
        self.Layout()

    @staticmethod
    def user_config():
        config_dir = os.environ.get("XDG_CONFIG_HOME")
        if config_dir:
            return wx.FileConfig(localFilename=str(Path(config_dir) / "gppo-rf-transition.conf"),
                                 style=wx.CONFIG_USE_LOCAL_FILE)
        return wx.FileConfig(appName="gppo-rf-transition", style=wx.CONFIG_USE_LOCAL_FILE)

    def build_toolbar(self):
        toolbar = Toolbar(self)
        self.bitmaps = icons.load(ARTWORK, dark=ui_palette().dark)
        self.previous_button = toolbar.action(
            self.bitmaps["left"], "Previous step", lambda event: self.show_step(self.current_step - 1))
        self.next_button = toolbar.action(
            self.bitmaps["right"], "Next step", lambda event: self.show_step(self.current_step + 1))
        toolbar.separator()
        self.save_button = toolbar.action(self.bitmaps["save"], "Save transition", self.save_transition)
        toolbar.separator()
        self.reload_button = toolbar.action(self.bitmaps["reload"], "Refresh libraries", self.refresh_libraries)
        toolbar.separator()
        self.unit_button = UnitButton(toolbar, {unit: self.bitmaps[name]
                                                for unit, name in UnitButton.ICONS.items()},
                                      "mil", self.set_preview_unit)
        self.unit_button.SetToolTip("Units of read-only values")
        toolbar.GetSizer().Add(self.unit_button, 0, wx.ALIGN_CENTER_VERTICAL)
        toolbar.separator()
        self.messages_button = toolbar.action(self.bitmaps["info"], "Show messages",
                                              self.toggle_messages, toggle=True)
        return toolbar

    def build_identity(self, parent):
        self.identity_panel = panel = wx.Panel(parent, style=wx.BORDER_SIMPLE)
        layout = wx.BoxSizer(wx.VERTICAL)
        self.identity_labels = []
        self.identity_values = []
        for label, size in (("Transition", 1), ("Status", 0)):
            caption = wx.StaticText(panel, label=label)
            caption.SetFont(caption.GetFont().Smaller())
            layout.Add(caption, 0, wx.LEFT | wx.RIGHT | wx.TOP, 9 if size else 4)
            value = wx.StaticText(panel, label="—", style=wx.ST_ELLIPSIZE_END)
            font = value.GetFont().Bold()
            if size:
                font.MakeLarger()
            value.SetFont(font)
            value.SetMinSize((0, -1))
            layout.Add(value, 0, wx.EXPAND | wx.LEFT | wx.RIGHT, 10)
            self.identity_labels.append(caption)
            self.identity_values.append(value)
        layout.AddSpacer(8)
        panel.SetSizer(layout)
        self.theme_identity(ui_palette())
        return panel

    def theme_identity(self, palette):
        self.identity_panel.SetBackgroundColour(palette.window)
        for caption in self.identity_labels:
            caption.SetForegroundColour(palette.muted)
        for value in self.identity_values:
            value.SetForegroundColour(palette.text)

    def build_library(self, page):
        page.SetScrollRate(0, 0)
        self.library_notebook = wx.Notebook(page)
        transitions = wx.Panel(self.library_notebook)
        self.library_notebook.AddPage(transitions, "Transitions")
        layout = wx.BoxSizer(wx.VERTICAL)
        group = wx.Panel(transitions, style=wx.BORDER_SIMPLE)
        tools = Toolbar(group)
        group_layout = wx.BoxSizer(wx.HORIZONTAL)
        group_layout.Add(tools, 0, wx.ALL, 2)
        group.SetSizer(group_layout)
        self.new_button = tools.action(self.bitmaps["new_generic"], "New transition", self.new_transition)
        self.open_button = tools.action(self.bitmaps["directory_open"], "Open transition",
                                        lambda event: self.open_transition(self.table.selected_key))
        self.duplicate_button = tools.action(self.bitmaps["duplicate"], "Duplicate transition",
                                             self.duplicate_transition, gap=0)
        self.select_transition(None)
        layout.Add(group, 0, wx.TOP | wx.BOTTOM, 8)
        self.table_viewport = wx.ScrolledWindow(transitions)
        self.table_viewport.SetScrollRate(8, 8)
        self.table_viewport.SetMinSize((1, 1))
        table_layout = wx.BoxSizer(wx.VERTICAL)
        self.table = FilteredTable(self.table_viewport, COLUMNS, self.select_transition,
                                   self.open_transition, width_limits={"connector": 236})
        table_layout.Add(self.table)
        self.table_viewport.SetSizer(table_layout)
        layout.Add(self.table_viewport, 1, wx.EXPAND | wx.BOTTOM, 8)
        transitions.SetSizer(layout)

        self.folder_page = wx.Panel(self.library_notebook)
        self.library_notebook.AddPage(self.folder_page, "Library folder")
        self.folder_label = wx.StaticText(self.folder_page, label="Library folder:")
        self.folder_value = wx.StaticText(self.folder_page)
        self.folder_button = wx.Button(self.folder_page, label="Choose Folder…")
        self.folder_button.Bind(wx.EVT_BUTTON, self.choose_folder)
        folder_row = wx.BoxSizer(wx.HORIZONTAL)
        for control in (self.folder_label, self.folder_value, self.folder_button):
            folder_row.Add(control, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
        folder_layout = wx.BoxSizer(wx.VERTICAL)
        folder_layout.Add(folder_row, 0, wx.EXPAND | wx.ALL, 8)
        self.folder_page.SetSizer(folder_layout)
        self.folder_page.Bind(wx.EVT_SIZE, self.wrap_folder)
        page.GetSizer().Add(self.library_notebook, 1, wx.EXPAND | wx.ALL, self.TAB_INSET)
        self.library_surfaces = (page, transitions, group, self.table_viewport, self.folder_page)
        self.wrap_folder()

    def wrap_folder(self, event=None):
        dc = wx.ClientDC(self.folder_value)
        dc.SetFont(self.folder_value.GetFont())
        path = str(self.library_folder)
        occupied = self.folder_label.GetBestSize().width + self.folder_button.GetBestSize().width + 34
        available = max(100, self.folder_page.GetClientSize().width - occupied)
        wrapped = wordwrap(path, available, dc, breakLongWords=True)
        self.folder_value.SetLabel(wrapped)
        self.folder_value.SetToolTip(path)
        self.folder_value.SetMinSize(dc.GetMultiLineTextExtent(wrapped)[:2])
        self.folder_value.SetForegroundColour(ui_palette().muted)
        self.folder_page.Layout()
        if event:
            event.Skip()

    def choose_folder(self, event):
        with wx.DirDialog(self, "Choose Library Folder", defaultPath=str(self.library_folder)) as picker:
            if picker.ShowModal() != wx.ID_OK:
                return
            self.library_folder = Path(picker.GetPath()).resolve()
        self.config.Write("library_folder", str(self.library_folder))
        if not self.config.Flush():
            self.log("Could not remember the library folder.")
        self.wrap_folder()
        self.refresh_catalog()

    def refresh_catalog(self, event=None):
        try:
            catalog = list_library(self.library_folder)
        except OSError as error:
            self.log(f"Could not read the library at {self.library_folder}\n{error}")
            catalog = []
        self.catalog = {Path(row["path"]): row for row in catalog}
        rows = []
        for path, row in self.catalog.items():
            date = datetime.fromtimestamp(row["last_modified"]) if row["last_modified"] is not None else None
            pin_type = row["pin_type"]
            rows.append((path, {**row, "connector": row["connector"] or "",
                                "pin_type": "Through-hole" if pin_type == "through-hole" else pin_type or "",
                                "side": (row["side"] or "").capitalize(),
                                "copper_layer_count": str(row["copper_layer_count"] or ""),
                                "exit_layer": f"L{row['exit_layer']}" if row["exit_layer"] else "",
                                "last_saved": f"{date.day} {date:%b %Y}" if date else ""}))
        self.table.set_rows(rows)
        for key, prompt, prefix in (("copper_layer_count", "All counts", ""),
                                    ("exit_layer", "All layers", "L")):
            values = {row[key] for row in self.catalog.values() if row[key] is not None}
            self.table.set_filter_choices(key, [prompt, *(f"{prefix}{value}" for value in sorted(values))])
        self.table.set_active(self.active_path)
        self.table_viewport.FitInside()

    def select_transition(self, path):
        self.open_button.Enable(path is not None)
        self.duplicate_button.Enable(path is not None)

    def refresh_libraries(self, event=None):
        self.refresh_catalog()
        if self.connector_scan_started:
            self.refresh_connectors()

    def refresh_connectors(self):
        if self.connector_scan_running:
            return
        self.connector_scan_started = self.connector_scan_running = True
        self.connector.set_catalog_status("")
        self.refresh_draft()

        def scan(provider, finish):
            try:
                entries = provider()
            except (OSError, ValueError, RuntimeError) as error:
                finish([], error)
            else:
                finish(entries, None)

        if self.connector_catalog is not None:
            scan(self.connector_catalog, self.finish_connector_scan)
            return
        try:
            provider = connector_scan()
        except (OSError, ValueError, RuntimeError) as error:
            self.finish_connector_scan([], error)
            return
        Thread(target=scan, args=(provider, lambda *args: wx.CallAfter(self.finish_connector_scan, *args)),
               daemon=True).start()

    def finish_connector_scan(self, entries, error):
        if not self or self.IsBeingDeleted():
            return
        self.connector_scan_running = False
        if error:
            self.log(f"Could not read the footprint libraries\n{error}")
            self.connector.set_catalog_status("Could not read footprint libraries.")
        else:
            self.connector.set_entries(entries)
            self.connector.set_catalog_status("" if entries else "No footprints in the enabled libraries.")
        self.refresh_draft()

    def connector_changed(self):
        editor = self.recipe_editor
        if self.connector.part and not self.source_defaults_applied:
            editor.apply_source_defaults(self.connector.part)
            self.source_defaults_applied = True
        editor.recipe["dependencies"]["base_part"] = self.connector.part
        editor.changed()
        if self.connector.geometry_error:
            editor.show_error(self.connector.geometry_error)

    def change_layer_settings(self, count, exit_layer):
        editor = self.recipe_editor
        try:
            params = json.loads(editor.editor.GetValue())
        except ValueError:
            return
        if isinstance(params, dict):
            params.update(copper_layer_count=count, signal_layer=exit_layer)
            editor.editor.ChangeValue(json.dumps(params, indent=2))
            editor.changed()

    def show_step(self, index):
        if self.current_step == 2:
            self.layers.commit_count()
        self.spotlight.stop()
        self.current_step = index = max(0, min(index, len(STEPS) - 1))
        self.step_list.SetSelection(index)
        self.book.SetSelection(index)
        if index == 1 and not self.connector_scan_started:
            self.refresh_connectors()
        if index == 1:
            wx.CallAfter(self.connector.fit_notebook)
        if index == 3:
            self.recipe_editor.pages.SetSelection(0)
        self.previous_button.Enable(index > 0)
        self.next_button.Enable(index < len(STEPS) - 1)
        self.refresh_draft()

    def select_step(self, event):
        self.show_step(event.GetSelection())

    def connector_tab_changed(self, event):
        self.spotlight.stop()
        event.Skip()

    def go_to_finding(self, index, line):
        if self.current_step == 0:
            self.library_notebook.SetSelection(0)
            self.table.results.SetFocus()
        elif self.current_step == 1:
            target = self.connector.finding_target(index)
            self.spotlight.show(target)
        elif self.current_step == 2:
            if self.layers.can_edit_layers:
                target = (self.layers.copper_count if index == 0 or self.layers.copper_layer_count is None
                          else self.layers.signal_exit)
                self.spotlight.show(target)
            elif self.active_name:
                self.show_step(3)
                self.spotlight.show(self.recipe_editor.editor)
        else:
            self.recipe_editor.pages.SetSelection(0)
            if self.current_step == 3 and self.connector.geometry_error:
                self.spotlight.show(self.recipe_editor.report)
            else:
                self.recipe_editor.editor.SetFocus()

    def set_preview_unit(self, unit):
        self.unit_button.set_unit(unit)
        self.recipe_editor.preview.unit = unit
        self.recipe_editor.preview.Refresh()

    def toggle_messages(self, event):
        self.messages.Show(self.messages_button.GetValue())
        self.refresh_guidance_layout()
        self.Layout()

    def log(self, message):
        self.messages.AppendText(str(message) + "\n")

    def operation_error(self, title, error):
        self.log(error)
        wx.MessageBox(str(error), title, wx.OK | wx.ICON_ERROR, self)

    def apply_theme(self):
        palette = ui_palette()
        self.theme_navigation(palette)
        self.theme_identity(palette)
        for surface in self.library_surfaces:
            surface.SetBackgroundColour(palette.panel)
        self.wrap_folder()
        self.connector.apply_theme()
        self.layers.apply_theme()
        self.Refresh()

    def system_colours_changed(self, event):
        self.apply_theme()
        event.Skip()

    def draft(self):
        editor = self.recipe_editor
        try:
            parameters = canonical(json.loads(editor.editor.GetValue()))
        except ValueError:
            parameters = editor.editor.GetValue()
        connector = self.connector
        return (parameters, connector.part, connector.source_id,
                str(connector.error or connector.geometry_error or ""),
                connector.pinout_values, connector.side)

    @property
    def modified(self):
        return bool(self.active_name and (self.saved_artifact is None or self.draft() != self.saved_draft))

    def refresh_draft(self):
        self.candidate = self.validation_error = None
        active = bool(self.active_name)
        editor = self.recipe_editor
        editor.Enable(active)
        self.connector.Enable(active)
        params = None
        recipe_valid = False
        source_error = self.connector.error or self.connector.geometry_error
        if active:
            try:
                if not capability_report(pcbnew.Version())["supported"]:
                    raise RFError("unsupported KiCad runtime")
                params = json.loads(editor.editor.GetValue())
                candidate = make_artifact({**editor.recipe, "parameters": params}, self.active_name)
                recipe_valid = True
                if source_error is None:
                    self.candidate = candidate
            except (ValueError, KeyError, TypeError, OverflowError) as error:
                self.validation_error = error
            self.validation_error = source_error or self.validation_error
        modified = self.modified
        self.save_button.Enable(self.candidate is not None and modified)
        params = params if isinstance(params, dict) else None
        part = self.connector.part
        self.layers.set_values(params, self.connector.side, part["mount"] if part else None, active=active)
        layer_lines = self.layers.checklist_lines(active)
        layers_valid = all(line.status == DONE for line in layer_lines)
        layer_status = DONE if layers_valid else MISSING
        connector_lines = self.connector.checklist_lines()
        connector_status = MISSING if any(line.status == MISSING for line in connector_lines) else DONE
        geometry = None if params is None else (
            part, {key: value for key, value in params.items() if key not in ("copper_layer_count", "signal_layer")},
        )
        if recipe_valid:
            self.checked_geometry = geometry
        # A pending exit blocks saving while an unchanged geometry check stays complete.
        geometry_still_checked = not layers_valid and geometry is not None and geometry == self.checked_geometry
        if self.connector.geometry_error:
            transition_status = MISSING
        elif recipe_valid or geometry_still_checked:
            transition_status = DONE
        else:
            transition_status = MISSING if part and (layers_valid or params is None) else OPTIONAL
        states = [DONE if active else MISSING, connector_status, layer_status, transition_status]
        if not active:
            states[1:] = [OPTIONAL] * 3
            connector_lines = tuple(Line(OPTIONAL, line.label) for line in connector_lines)
        if self.connector_scan_running and not self.connector.source_id:
            connector_lines = (Line(OPTIONAL, "Reading footprint libraries…"), connector_lines[1])
        self.step_list.set_statuses(states)
        transition_label = "Review source geometry" if self.connector.geometry_error else "Recipe checked"
        checklist = ((Line(states[0], "Transition chosen"),), connector_lines, layer_lines,
                     (Line(states[3], transition_label),))
        self.checklist.set_lines(checklist[self.current_step])
        self.describe_step(STEPS[self.current_step], DESCRIPTIONS[self.current_step])
        self.step_list.GetParent().Layout()
        state = ("—" if not self.active_name else "New · unsaved" if self.saved_artifact is None
                 else "Modified" if modified else "Saved")
        for label, text in zip(self.identity_values, (self.active_name or "—", state)):
            label.SetLabel(text)
            label.SetToolTip(text)
        self.identity_panel.Layout()

    def validate_preview(self, event=None):
        self.refresh_draft()
        if self.candidate is None:
            error = self.validation_error or RFError("Create or open a transition in the Library.")
            self.recipe_editor.show_error(error)
            self.log(error)
            return
        warnings = recipe_warnings(self.candidate["recipe"])
        self.recipe_editor.display_artifact(self.candidate, warnings)
        for warning in warnings:
            self.log(warning["message"])

    def replace_draft(self, name, artifact=None, path=None):
        self.active_name = name
        self.active_path = path
        self.saved_artifact = artifact
        self.checked_geometry = None
        recipe = artifact["recipe"] if artifact else default_recipe()
        self.recipe_editor.set_recipe(recipe)
        part = recipe["dependencies"]["base_part"]
        self.connector.set_part(part)
        self.source_defaults_applied = part is not None
        self.recipe_editor.show_capabilities()
        self.saved_draft = self.draft() if artifact else None
        self.table.set_active(path)
        if artifact:
            self.validate_preview()
        else:
            self.refresh_draft()

    def can_leave_draft(self):
        if not self.modified:
            return True
        with wx.MessageDialog(self, f"Save changes to {self.active_name}?",
                              "Unsaved transition", wx.YES_NO | wx.CANCEL | wx.CANCEL_DEFAULT |
                              wx.ICON_QUESTION) as dialog:
            dialog.SetYesNoLabels("Save", "Discard")
            result = dialog.ShowModal()
        return result == wx.ID_NO or (result == wx.ID_YES and self.save_transition())

    def new_transition(self, event):
        with TransitionNameDialog(self, "New transition", "Create") as dialog:
            if dialog.ShowModal() != wx.ID_OK:
                return
            name = dialog.value
        if self.can_leave_draft():
            self.replace_draft(name)
            self.log(f"Created {name} in memory")

    def selected_artifact(self, path):
        artifact = load_artifact(path, reopen=True)
        if artifact_path(path.parent, artifact["name"]) != path:
            raise RFError(f"{path.name} holds the transition {artifact['name']}")
        return artifact

    def open_transition(self, path):
        if path is None or path == self.active_path:
            return
        try:
            artifact = self.selected_artifact(path)
            if self.modified:
                if not self.can_leave_draft():
                    return
                artifact = self.selected_artifact(path)
        except (OSError, ValueError) as error:
            self.operation_error("Open transition", f"{path}\n{error}")
            return
        self.replace_draft(artifact["name"], artifact, path)
        self.log(f"Opened {path}")

    def duplicate_transition(self, event):
        source = self.table.selected_key
        if source is None:
            return
        try:
            artifact = self.selected_artifact(source)
        except (OSError, ValueError) as error:
            self.operation_error("Duplicate transition", f"{source}\n{error}")
            return
        suggestion = artifact["name"][:123] + "-copy"
        with TransitionNameDialog(self, "Duplicate transition", "Duplicate", suggestion) as dialog:
            if dialog.ShowModal() != wx.ID_OK:
                return
            name = dialog.value
        target = artifact_path(self.library_folder, name)
        try:
            if not self.can_leave_draft():
                return
            if target.exists():
                raise RFExistsError(f"A transition named {name} is already in this library.")
            artifact = self.selected_artifact(source)
            copy = make_artifact(artifact["recipe"], name)
            path = save_artifact(self.library_folder, copy)
        except (OSError, ValueError) as error:
            self.operation_error("Duplicate transition", f"{target}\n{error}")
            return
        self.replace_draft(name, copy, path)
        self.refresh_catalog()
        self.log(f"Duplicated {source.name} to {path}")

    def confirm_replace(self, name):
        with ReplaceTransitionDialog(self, name) as dialog:
            return dialog.ShowModal() == wx.ID_OK

    def save_transition(self, event=None):
        if self.current_step == 2:
            self.layers.commit_count()
        self.refresh_draft()
        if not self.candidate or not self.modified:
            if self.validation_error:
                self.operation_error("Save transition", self.validation_error)
            return False
        artifact = self.candidate
        target = artifact_path(self.library_folder, self.active_name)
        try:
            source = self.connector.base_path
            if source:
                expected = artifact["recipe"]["dependencies"]["base_part"]["sha256"]
                if hashlib.sha256(source.read_bytes()).hexdigest() != expected:
                    raise RFError("Approved connector source changed. Select it again before saving.")
            try:
                path = save_artifact(self.library_folder, artifact)
            except RFExistsError:
                if not self.confirm_replace(self.active_name):
                    return False
                path = save_artifact(self.library_folder, artifact, overwrite=True)
        except (OSError, ValueError) as error:
            self.operation_error("Save transition", f"{target}\n{error}")
            return False
        self.active_path = path
        self.saved_artifact = artifact
        self.saved_draft = self.draft()
        self.refresh_catalog()
        self.refresh_draft()
        self.log(f"Saved {path}")
        return True

    def close(self, event):
        if self.current_step == 2:
            self.layers.commit_count()
        if not self.can_leave_draft():
            if isinstance(event, wx.CloseEvent):
                event.Veto()
            return
        self.spotlight.stop()
        if self.IsModal():
            self.EndModal(wx.ID_CLOSE)
        else:
            self.Destroy()

    def Destroy(self):
        self.spotlight.stop()
        return super().Destroy()


class GPPORFTransitionDesignerPlugin(pcbnew.ActionPlugin):
    def defaults(self):
        self.name = TITLE
        self.category = "Library authoring"
        self.description = "Author and save GPPO RF transition recipes and board geometry"
        self.show_toolbar_button = False

    def Run(self):
        parent = next((window for window in wx.GetTopLevelWindows() if 'PCB Editor' in window.GetTitle()), None)
        dialog = RFDesignerDialog(parent)
        try:
            dialog.ShowModal()
        finally:
            dialog.Destroy()
