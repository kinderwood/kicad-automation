"""KiCad entry point for the GPPO RF Transition Designer."""

from datetime import datetime
import hashlib
from math import ceil
import os
from pathlib import Path
from threading import Event, Thread

import pcbnew
import wx
from wx.lib.wordwrap import wordwrap

from .catalog import connector_libraries
from .connector import ConnectorPage
from .editor import RFRecipeEditor
from .kicad_ui import icons
from .kicad_ui.appearance import ui_palette
from .kicad_ui.shell import SteppedDialog, Toolbar, UnitButton
from .kicad_ui.status import CAUTION, DONE, MISSING, OPTIONAL, Line
from .kicad_ui.tables import FilteredTable
from .layers import LayersPage
from .model import (MIL_MM, RFError, RFExistsError, artifact_path, canonical, capability_report,
                    default_recipe, list_library, load_artifact, make_artifact, review_draft,
                    save_artifact)


TITLE = "GPPO RF Transition Designer"
STEPS = ("Transitions Library", "Connector", "Layers", "Transition")
DESCRIPTIONS = ("Open a transition or create one in this library.",
                "Select the specified connector footprint.",
                "Set the mount side, copper layer count and signal exit.",
                "Set the ground ring, the exit and the copper on each layer. "
                "The drawings follow every change.")
GEOMETRY_CHECKS = (
    ("ground-ring", "Ground ring"),
    ("ground-land-overlap", "Lands clear of each other"),
    ("exit-corridor", "Exit channel clear"),
    ("antipad", "Antipads"),
    ("annular-ring", "Annular rings"),
    ("ground-disc-not-tied-to-pad", "Ground disc"),
)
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
        self.recipe = default_recipe()
        self.copper_layer_count = None
        self.signal_layer = None
        self.candidate = None
        self.review = None
        self.transition_issues = ()
        self.finding_cursor = {}
        self.message_history = []
        self.diagnostics = ()
        self.catalog = {}
        self.connector_catalog = connector_catalog
        self.library_scanners = {}
        self.scan_cancel = Event()
        self.connector_scan_started = False
        self.connector_scan_running = False
        self.current_step = 0
        self.messages = wx.TextCtrl(self, style=wx.TE_MULTILINE | wx.TE_READONLY)
        toolbar = self.build_toolbar()
        # Leave room for a source finding and one measured warning.
        guidance_rows = (1, 2, 2, len(GEOMETRY_CHECKS) + 2)
        self.build_shell(toolbar, STEPS, (), DESCRIPTIONS[0], self.select_step, self.go_to_finding,
                         messages=self.messages, identity=self.build_identity,
                         guidance_sizes=tuple(zip(DESCRIPTIONS, guidance_rows)), fixed_pages=(STEPS[0], STEPS[3]))
        self.build_library(self.pages[0])
        connector_page = self.pages[1]
        connector_page.SetScrollRate(0, 0)
        self.connector = ConnectorPage(connector_page, self.TAB_INSET, self.connector_changed, self.log)
        self.connector.table.filters["library"].Bind(wx.EVT_CHOICE, self.load_connector_library)
        self.connector.notebook.Bind(wx.EVT_NOTEBOOK_PAGE_CHANGED, self.tab_changed)
        connector_page.GetSizer().Add(self.connector, 1, wx.EXPAND)
        layers_page = self.pages[2]
        self.layers = LayersPage(layers_page, self.change_layer_settings, self.connector.set_side)
        layers_page.GetSizer().Add(self.layers, 0, wx.EXPAND | wx.ALL, self.TAB_INSET)
        layers_page.FitInside()
        self.Layout()
        editor_page = self.pages[-1]
        self.recipe_editor = RFRecipeEditor(editor_page, self.refresh_draft)
        self.recipe_editor.pages.Bind(wx.EVT_NOTEBOOK_PAGE_CHANGED, self.tab_changed)
        editor_page.GetSizer().Add(self.recipe_editor, 1, wx.EXPAND | wx.ALL, self.TAB_INSET)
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
        page.Layout()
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
        self.connector_scan_started = True
        choice = self.connector.table.filters["library"]
        selected = choice.GetStringSelection() if choice.GetSelection() > 0 else ""
        if not selected and self.connector.source_id:
            selected = self.connector.source_id.partition(":")[0]
        try:
            self.library_scanners = (self.connector_catalog or connector_libraries)()
        except (OSError, ValueError, RuntimeError) as error:
            self.library_scanners = {}
            self.log(f"Could not read the footprint libraries\n{error}")
        names = sorted(self.library_scanners, key=str.casefold)
        self.connector.table.set_filter_choices("library", ["Choose library", *names])
        if selected in self.library_scanners:
            choice.SetStringSelection(selected)
        self.load_connector_library()

    def load_connector_library(self, event=None):
        self.scan_cancel.set()
        cancelled = self.scan_cancel = Event()
        choice = self.connector.table.filters["library"]
        library = choice.GetStringSelection() if choice.GetSelection() > 0 else None
        self.connector_scan_running = library in self.library_scanners
        self.connector.set_entries([])
        self.connector.set_catalog_status("Loading footprints…" if self.connector_scan_running else
                                          "" if self.library_scanners else "No enabled footprint libraries.")
        self.refresh_draft()
        if not self.connector_scan_running:
            return
        provider = self.library_scanners[library]

        def finish(entries, error):
            if cancelled.is_set() or not self or self.IsBeingDeleted():
                return
            self.connector_scan_running = False
            if error:
                self.log(f"Could not read {library}\n{error}")
                self.connector.set_catalog_status("Could not read footprints.")
            else:
                self.connector.set_entries(entries)
                self.connector.set_catalog_status("" if entries else "No footprints in this library.")
            self.refresh_draft()

        def scan():
            try:
                entries, error = provider(cancelled), None
            except (OSError, ValueError, RuntimeError) as exc:
                entries, error = [], exc
            if cancelled.is_set():
                return
            if self.connector_catalog is None:
                wx.CallAfter(finish, entries, error)
            else:
                finish(entries, error)

        if self.connector_catalog is None:
            Thread(target=scan, daemon=True).start()
        else:
            scan()

    def connector_changed(self):
        connector = self.connector
        if connector.part and not (self.source_defaults_applied or connector.error or connector.geometry_error):
            self.recipe_editor.apply_source_defaults(connector.part)
            self.source_defaults_applied = True
        self.refresh_draft()

    def change_layer_settings(self, count, exit_layer):
        self.copper_layer_count = count
        self.signal_layer = exit_layer
        self.refresh_draft()

    def show_step(self, index):
        index = max(0, min(index, len(STEPS) - 1))
        previous_step = self.current_step
        if self.current_step == 2:
            self.layers.commit_count()
        self.spotlight.stop()
        self.current_step = index
        self.step_list.SetSelection(index)
        self.book.SetSelection(index)
        if index == 0:
            self.pages[0].Layout()
        if index == 1 and not self.connector_scan_started:
            self.refresh_connectors()
        if index == 1:
            wx.CallAfter(self.connector.fit_notebook)
        if index == 3 and index != previous_step:
            self.recipe_editor.pages.SetSelection(0)
        self.previous_button.Enable(index > 0)
        self.next_button.Enable(index < len(STEPS) - 1)
        self.refresh_draft()

    def select_step(self, event):
        self.show_step(event.GetSelection())

    def tab_changed(self, event):
        self.spotlight.stop()
        event.Skip()

    def go_to_finding(self, index, line):
        if self.current_step == 0:
            self.library_notebook.SetSelection(0)
            self.table.results.SetFocus()
        elif self.current_step == 1:
            self.focus_finding(self.connector.finding_target(index))
        elif self.current_step == 2:
            self.focus_finding((self.layers.copper_count, self.layers.signal_exit)[index])
        elif line.status in (MISSING, CAUTION):
            issues = self.transition_issues[index]
            if not issues:
                return
            offset = self.finding_cursor.get(index, 0)
            for issue in (*issues[offset:], *issues[:offset]):
                self.finding_cursor[index] = (issues.index(issue) + 1) % len(issues)
                for path in issue["targets"]:
                    if not path:
                        continue
                    if path == "connector":
                        self.show_step(1)
                        target = self.connector.finding_target(0)
                    elif path in ("copper_layer_count", "signal_layer"):
                        self.show_step(2)
                        target = (self.layers.copper_count if path == "copper_layer_count"
                                  else self.layers.signal_exit)
                    else:
                        target = self.recipe_editor.focus_parameter(path)
                    if self.focus_finding(target):
                        return
            self.messages_button.SetValue(True)
            self.toggle_messages(None)

    def focus_finding(self, target):
        if not target or not target.IsEnabled():
            return False
        self.spotlight.show(target)
        if self.spotlight.scroll:
            def after_scroll():
                if target and self.spotlight.target is target:
                    target.SetFocus()

            wx.CallLater((len(self.spotlight.scroll) + 1) * self.spotlight.TICK, after_scroll)
        else:
            target.SetFocus()
        return True

    def set_preview_unit(self, unit):
        self.unit_button.set_unit(unit)
        self.recipe_editor.set_unit(unit)
        self.refresh_guidance()

    def toggle_messages(self, event):
        self.messages.Show(self.messages_button.GetValue())
        self.refresh_guidance_layout()
        self.Layout()

    def log(self, message):
        self.message_history.append(str(message))
        self.update_messages()

    def update_messages(self):
        text = "\n".join((*self.diagnostics, *self.message_history))
        if self.messages.GetValue() != text:
            selection = self.messages.GetSelection()
            self.messages.ChangeValue(text)
            self.messages.SetSelection(*selection)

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
        self.recipe_editor.apply_theme()
        self.Refresh()

    def system_colours_changed(self, event):
        self.apply_theme()
        event.Skip()

    def draft(self):
        connector = self.connector
        return (canonical(self.recipe_editor.draft_state()), self.copper_layer_count,
                self.signal_layer, connector.part, connector.source_id,
                str(connector.error or connector.geometry_error or ""),
                connector.pinout_values, connector.side)

    @property
    def modified(self):
        return bool(self.active_name and (self.saved_artifact is None or self.draft() != self.saved_draft))

    def refresh_draft(self):
        self.candidate = None
        active = bool(self.active_name)
        editor = self.recipe_editor
        editor.Enable(active)
        self.connector.Enable(active)
        source_error = self.connector.error or self.connector.geometry_error
        part = self.connector.part if not source_error else None
        signal_type = part["mount"] if part else getattr(self.connector.geometry_error, "signal_type", None)
        editor.set_context(part, self.copper_layer_count, self.signal_layer, self.connector.side, signal_type)
        params = {**editor.draft_parameters(), "copper_layer_count": self.copper_layer_count,
                  "signal_layer": self.signal_layer, "clock_deg": 0.0}
        self.layers.set_values(params, self.connector.side, signal_type, active=active)
        review = {"payload": None, "findings": [], "warnings": [], "geometry": {}}
        if active:
            recipe = {**self.recipe, "dependencies": {"base_part": part}, "parameters": params}
            review = review_draft(recipe)
            input_findings = editor.draft_errors()
            input_targets = {target for finding in input_findings for target in finding["targets"]}
            findings = []
            if source_error:
                if self.connector.geometry_error:
                    findings.append({"code": "source-geometry",
                                     "message": f"{source_error}\n{self.connector.base_path}", "targets": ()})
                else:
                    findings.append({"code": "connector", "message": str(source_error), "targets": ("connector",)})
            if not capability_report(pcbnew.Version())["supported"]:
                findings.append({"code": "runtime", "message": "Unsupported KiCad runtime", "targets": ()})
            findings.extend(input_findings)
            findings.extend(issue for issue in review["findings"]
                            if not (source_error and issue["code"] == "connector")
                            and not (issue["targets"] and set(issue["targets"]) <= input_targets))
            if findings:
                review = {**review, "findings": findings, "payload": None}
            else:
                self.candidate = make_artifact(recipe, self.active_name, review=review)
        self.review = review
        editor.set_review(review)
        self.parameters = params
        modified = self.modified
        self.save_button.Enable(self.candidate is not None and modified)
        self.refresh_guidance()
        self.diagnostics = tuple(
            f"{severity} · {message}" for key, severity in (("findings", "ERROR"), ("warnings", "WARNING"))
            for message in dict.fromkeys(issue["message"] for issue in review[key])
        )
        self.update_messages()
        state = ("—" if not self.active_name else "New · unsaved" if self.saved_artifact is None
                 else "Modified" if modified else "Saved")
        for label, text in zip(self.identity_values, (self.active_name or "—", state)):
            label.SetLabel(text)
            label.SetToolTip(text)
        self.identity_panel.Layout()

    def refresh_guidance(self):
        active = bool(self.active_name)
        connector_lines = self.connector.checklist_lines()
        layer_lines = self.layers.checklist_lines(active)
        transition_lines = self.transition_checklist(active)
        connector_status = MISSING if any(line.status == MISSING for line in connector_lines) else DONE
        layer_status = DONE if all(line.status == DONE for line in layer_lines) else MISSING
        if any(line.status == MISSING for line in transition_lines):
            transition_status = MISSING
        elif any(line.status == CAUTION for line in transition_lines):
            transition_status = CAUTION
        else:
            transition_status = DONE if self.connector.part and not self.connector.error else OPTIONAL
        states = [DONE if active else MISSING, connector_status, layer_status, transition_status]
        if not active:
            states[1:] = [OPTIONAL] * 3
            connector_lines = tuple(Line(OPTIONAL, line.label) for line in connector_lines)
        if self.connector_scan_running and not self.connector.source_id:
            connector_lines = (Line(OPTIONAL, "Reading footprint libraries…"), connector_lines[1])
        self.step_list.set_statuses(states)
        checklist = ((Line(states[0], "Transition chosen"),), connector_lines, layer_lines, transition_lines)
        self.checklist.set_lines(checklist[self.current_step])
        self.describe_step(STEPS[self.current_step], DESCRIPTIONS[self.current_step])

    def transition_checklist(self, active):
        findings = {}
        for severity in ("findings", "warnings"):
            for issue in self.review[severity]:
                code = issue["code"]
                if code == "connector" or (code == "layers" and
                                            set(issue["targets"]) <= {"copper_layer_count", "signal_layer"}):
                    continue
                category = self.geometry_check(issue)
                findings.setdefault(category, []).append((severity, issue))
        geometry = self.review["geometry"]
        layer_rows = geometry.get("layers", ())
        antipad_rows = [row for row in layer_rows if row.get("antipad_target")]
        antipad_count = sum(row.get("antipad") is not None for row in antipad_rows)
        count = self.parameters["ground_ring"]["count"]
        ring_count = f"{count} {'via' if count == 1 else 'vias'}" if active and count is not None else ""
        part = geometry.get("part")
        pth = part is not None and part["mount"] == "PTH"
        has_exit = part is not None and geometry.get("signal_layer") is not None
        has_ring = geometry.get("ring_radius") is not None and geometry.get("ring_pitch") is not None
        has_lands = has_ring and self.parameters["ground_via"]["diameter"] is not None
        has_channel = has_exit and has_ring and geometry.get("channel_width") is not None
        disc = geometry.get("disc_layer")
        nominal = {
            "ground-ring": (DONE if ring_count else OPTIONAL, ring_count),
            "ground-land-overlap": (DONE if has_lands and part else OPTIONAL, ""),
            "exit-corridor": (DONE if has_channel else OPTIONAL, ""),
            "antipad": (DONE if antipad_rows else OPTIONAL,
                        f"{antipad_count} of {len(antipad_rows)}" if antipad_rows else ""),
            "annular-ring": (DONE if has_exit else OPTIONAL, ""),
            "ground-disc-not-tied-to-pad": (DONE if disc and has_lands else OPTIONAL,
                                          "not used" if pth else f"L{disc}" if disc else ""),
        }
        lines, targets = [], []
        checks = list(GEOMETRY_CHECKS)
        if "source" in findings:
            checks.append(("source", "Review source geometry" if self.connector.geometry_error
                           else "Review transition"))
        for key, label in checks:
            issues = findings.get(key, ())
            if not issues:
                status, count = nominal[key]
                line = Line(status, label, count)
            elif any(severity == "findings" for severity, _issue in issues):
                count = f"{len(issues)} findings" if len(issues) > 1 else ""
                codes = {issue["code"] for _severity, issue in issues}
                if "ground-land-overlap" in codes:
                    label = "Ground lands overlap"
                elif "footprint-ground-clearance" in codes:
                    label = "Footprint ground clearance"
                if "exit-corridor" in codes and not count:
                    angle = issues[0][1].get("limit_deg")
                    count = f"needs {ceil(angle)}°" if angle is not None else "obstructed"
                line = Line(MISSING, label, count)
            elif len(issues) > 1:
                line = Line(CAUTION, label, f"{len(issues)} warnings")
            elif key == "annular-ring":
                warning = issues[0][1]
                unit = self.unit_button.unit
                scale = {"mil": MIL_MM, "mm": 1, "in": 25.4}[unit]
                hole = "Microvia" if warning["hole_type"] == "microvia" else "Drilled"
                value, limit = warning["measured_mm"] / scale, warning["limit_mm"] / scale
                if f"{value:.5g}" == f"{limit:.5g}":
                    detail = f"{value:.9g} < {limit:.5g} {unit}"
                else:
                    detail = f"{hole} {value:.5g} < {limit:.5g} {unit}"
                line = Line(CAUTION, label, detail=detail)
            else:
                line = Line(CAUTION, label, "needs flood")
            lines.append(line)
            targets.append(tuple(issue for _severity, issue in issues))
        if tuple(targets) != self.transition_issues:
            self.transition_issues = tuple(targets)
            self.finding_cursor.clear()
        return tuple(lines)

    @staticmethod
    def geometry_check(issue):
        code = issue["code"]
        if code in ("ground-ring", "ground-land-overlap", "exit-corridor", "antipad",
                    "annular-ring", "ground-disc-not-tied-to-pad"):
            return code
        if code == "footprint-ground-clearance":
            return "ground-land-overlap"
        path = next((target for target in issue["targets"] if target), "")
        if path.startswith("ground_ring"):
            return "ground-ring"
        if path.startswith("antipads"):
            return "antipad"
        if path in ("trace_width", "ground_pour_gap"):
            return "exit-corridor"
        if path.startswith(("signal_via", "signal_pads", "ground_via")):
            return "annular-ring"
        return "source"

    def replace_draft(self, name, artifact=None, path=None):
        self.active_name = name
        self.active_path = path
        self.saved_artifact = artifact
        self.recipe = artifact["recipe"] if artifact else default_recipe()
        self.recipe_editor.set_recipe(self.recipe)
        params = self.recipe["parameters"]
        self.copper_layer_count = params["copper_layer_count"]
        self.signal_layer = params["signal_layer"]
        part = self.recipe["dependencies"]["base_part"]
        self.connector.set_part(part)
        if part and self.connector_scan_started:
            library = part["part_id"].partition(":")[0]
            choice = self.connector.table.filters["library"]
            if choice.GetStringSelection() != library and choice.SetStringSelection(library):
                self.load_connector_library()
        self.source_defaults_applied = part is not None
        self.saved_draft = self.draft() if artifact else None
        self.table.set_active(path)
        self.refresh_draft()

    def can_leave_draft(self, *, exiting=False):
        if not self.modified:
            return True
        if not self.save_button.IsEnabled():
            message = (f'The unsaved transition "{self.active_name}" will be lost.'
                       if self.saved_artifact is None else
                       f'Unsaved edits to "{self.active_name}" will be lost.')
            with wx.MessageDialog(self, message, "Unsaved transition",
                                  wx.OK | wx.CANCEL | wx.CANCEL_DEFAULT | wx.ICON_WARNING) as dialog:
                dialog.SetOKCancelLabels("Exit" if exiting else "Discard", "Cancel")
                return dialog.ShowModal() == wx.ID_OK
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
        if not self.can_leave_draft(exiting=True):
            if isinstance(event, wx.CloseEvent):
                event.Veto()
            return
        self.spotlight.stop()
        if self.IsModal():
            self.EndModal(wx.ID_CLOSE)
        else:
            self.Destroy()

    def Destroy(self):
        self.scan_cancel.set()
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
