"""Native footprint picker and pin mapping for the RF Connector step."""

import hashlib

import wx

from .kicad_ui.appearance import draw_status_icon, ui_palette
from .kicad_ui.status import DONE, MISSING, OPTIONAL, Line
from .kicad_ui.tables import FilteredTable
from .model import RFError
from .native import PinoutError, SourceGeometryError, read_base_part


COLUMNS = (
    ("name", "Footprint", "Search footprints"),
    ("library", "Library", ("All libraries",)),
    ("pin_type", "Signal pin type", ("All pin types", "Through-hole", "SMD")),
)


class PadFinding(wx.Panel):
    """Reserve space beside each input for its validation marker."""

    def __init__(self, parent):
        super().__init__(parent, size=parent.FromDIP((18, 16)))
        self.error = ""
        self.SetMinSize(self.GetSize())
        self.Bind(wx.EVT_PAINT, self.paint)

    def paint(self, event):
        dc = wx.PaintDC(self)
        if self.error:
            draw_status_icon(dc, MISSING, 0, max(0, (self.GetClientSize().height - 14) // 2))

    def set_error(self, error):
        self.error = error
        self.SetToolTip(error)
        self.Refresh()


class ConnectorPage(wx.Panel):
    """Keep the chosen footprint and pin mapping independent of browsing filters."""

    def __init__(self, parent, tab_inset, on_change, on_log):
        super().__init__(parent)
        self.tab_inset = tab_inset
        self.browser_inset = self.FromDIP(12)
        self.on_change = on_change
        self.on_log = on_log
        self.entries = {}
        self.source_id = None
        self.base_path = None
        self.pinned_source_hash = None
        self.part = None
        self.error = None
        self.geometry_error = None
        self.notebook = wx.Notebook(self, size=self.FromDIP((320, 200)))
        self.browser = wx.Panel(self.notebook)
        self.pinout = wx.Panel(self.notebook)
        self.notebook.AddPage(self.browser, "Connector")
        self.notebook.AddPage(self.pinout, "Pinout")
        root = wx.BoxSizer(wx.VERTICAL)
        root.Add(self.notebook, 1, wx.EXPAND | wx.ALL, tab_inset)
        self.SetSizer(root)
        self.build_browser()
        self.build_pinout()
        self.set_part(None)
        self.apply_theme()
        for panel in (self, self.browser, self.pinout):
            panel.Bind(wx.EVT_SIZE, self.resized)

    def build_browser(self):
        self.viewport = wx.ScrolledWindow(self.browser)
        self.viewport.SetScrollRate(8, 8)
        self.viewport.SetMinSize((1, 1))
        browser_layout = wx.BoxSizer(wx.VERTICAL)
        browser_layout.Add(self.viewport, 1, wx.EXPAND | wx.ALL, self.browser_inset)
        self.browser.SetSizer(browser_layout)
        settings = wx.BoxSizer(wx.VERTICAL)
        self.table = FilteredTable(self.viewport, COLUMNS, self.select_source,
                                   lambda key: self.select_source(key, recheck=True),
                                   width_limits={"library": 160, "pin_type": 140},
                                   retain_selection=True)
        settings.Add(self.table)
        row = wx.BoxSizer(wx.HORIZONTAL)
        self.mount_side = wx.Choice(self.viewport, choices=["Front", "Back"])
        self.mount_side.SetMinSize(self.FromDIP((110, -1)))
        self.mount_side.SetName("Mount side")
        self.mount_side.Bind(wx.EVT_CHOICE, self.inspect_source)
        self.add_input(row, self.viewport, "Mount side:", self.mount_side)
        settings.Add(row, 0, wx.TOP, self.FromDIP(10))
        self.catalog_status = wx.StaticText(self.viewport)
        settings.Add(self.catalog_status, 0, wx.TOP, self.FromDIP(8))
        self.catalog_status.Hide()
        self.viewport.SetSizer(settings)

    def build_pinout(self):
        rows = wx.BoxSizer(wx.VERTICAL)
        self.signal_pad = wx.Choice(self.pinout)
        self.ground_pad = wx.Choice(self.pinout)
        self.pad_controls = {"signal": self.signal_pad, "ground": self.ground_pad}
        self.pad_markers = {}
        for role, control in self.pad_controls.items():
            row = wx.BoxSizer(wx.HORIZONTAL)
            name = f"{role.capitalize()} pad"
            control.SetName(name)
            control.SetMinSize(self.FromDIP((112, -1)))
            control.Bind(wx.EVT_CHOICE, self.inspect_source)
            self.add_input(row, self.pinout, f"{name}:", control)
            marker = PadFinding(self.pinout)
            self.pad_markers[role] = marker
            row.Add(marker, 0, wx.ALIGN_CENTER_VERTICAL | wx.LEFT, self.FromDIP(8))
            rows.Add(row, 0, wx.BOTTOM, self.FromDIP(10))
        layout = wx.BoxSizer(wx.VERTICAL)
        layout.Add(rows, 0, wx.ALL, self.FromDIP(12))
        self.pinout.SetSizer(layout)

    def add_input(self, sizer, parent, label, control):
        caption = wx.StaticText(parent, label=label)
        caption.SetMinSize(self.FromDIP((96, -1)))
        sizer.Add(caption, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, self.FromDIP(10))
        sizer.Add(control, 0, wx.ALIGN_CENTER_VERTICAL)

    def apply_theme(self):
        palette = ui_palette()
        for panel in (self, self.browser, self.viewport, self.pinout, *self.pad_markers.values()):
            panel.SetBackgroundColour(palette.panel)
        self.catalog_status.SetForegroundColour(palette.muted)
        self.Refresh()

    def set_catalog_status(self, status):
        self.catalog_status.SetLabel(status)
        self.catalog_status.Show(bool(status))
        self.viewport.Layout()
        self.viewport.FitInside()
        self.fit_notebook()

    def set_entries(self, entries):
        self.entries = {entry.library_id: entry for entry in entries}
        libraries = sorted({entry.library for entry in entries}, key=str.casefold)
        rows = [(entry.library_id, {"name": entry.name, "library": entry.library, "pin_type": entry.pin_type})
                for entry in entries]
        self.table.set_rows(rows, filter_choices={"library": ["All libraries", *libraries]})
        self.table.select_key(self.source_id)
        self.link_pinned_source()
        self.set_pad_choices(*self.pinout_values)
        self.viewport.FitInside()
        self.fit_notebook()

    def resized(self, event):
        wx.CallAfter(self.fit_notebook)
        event.Skip()

    def fit_notebook(self):
        """Size both tabs for the taller content, capped by the actual step height."""
        if not self or not self.IsShownOnScreen():
            return
        available = self.GetClientSize().height - 2 * self.tab_inset
        if available <= 0:
            return
        browser = self.viewport.GetSizer().GetMinSize().height + 2 * self.browser_inset
        pinout = self.pinout.GetSizer().GetMinSize().height
        page = self.notebook.GetCurrentPage()
        if page.GetSize().height <= 0:
            return
        # The native page can receive its resize after the notebook. Its
        # origin gives the tab strip and frame insets without using stale heights.
        origin = self.notebook.ScreenToClient(page.GetScreenPosition())
        chrome = max(0, origin.y) + max(0, origin.x)
        height = min(available, max(browser, pinout) + chrome)
        item = self.GetSizer().GetItem(self.notebook)
        if item.GetProportion() or height != self.notebook.GetMinSize().height:
            item.SetProportion(0)
            self.notebook.SetMinSize((-1, height))
            self.Layout()

    def set_part(self, part):
        self.part = part
        self.source_id = part["part_id"] if part else None
        self.base_path = None
        self.pinned_source_hash = None
        self.error = None
        self.geometry_error = None
        self.mount_side.SetSelection(1 if part and part["side"] == "back" else 0)
        self.table.select_key(self.source_id)
        self.link_pinned_source()
        self.set_pad_choices(part["signal_pad"] if part else "1",
                             part["ground_pad"] if part else "2")
        self.mark_pins()

    def link_pinned_source(self):
        """Resolve the reopened pinout only against its already-approved bytes."""
        entry = self.entries.get(self.source_id)
        if self.base_path or not entry or not self.part:
            return
        try:
            if hashlib.sha256(entry.path.read_bytes()).hexdigest() == self.part["sha256"]:
                self.base_path = entry.path
                self.pinned_source_hash = self.part["sha256"]
        except OSError as error:
            self.on_log(f"Could not read {entry.path}\n{error}")

    @property
    def pinout_values(self):
        return self.signal_pad.GetStringSelection(), self.ground_pad.GetStringSelection()

    @property
    def side(self):
        return "back" if self.mount_side.GetSelection() == 1 else "front"

    def set_pad_choices(self, signal, ground):
        entry = self.entries.get(self.source_id)
        pads = entry.pads if entry else ((signal, ground) if self.part else ())
        for control, value in zip(self.pad_controls.values(), (signal, ground)):
            # Keep an invalid current identifier visible until the operator replaces it.
            control.Set(list(dict.fromkeys((*pads, value))))
            control.SetStringSelection(value)
            control.Enable(bool(self.source_id))
        self.mount_side.Enable(bool(self.source_id))

    def select_source(self, key, *, recheck=False):
        if key not in self.entries or (key == self.source_id and not recheck):
            return
        self.source_id = key
        self.base_path = self.entries[key].path
        self.pinned_source_hash = None
        if self.table.selected_key != key:
            self.table.select_key(key)
        self.set_pad_choices(*self.pinout_values)
        self.inspect_source()

    def inspect_source(self, event=None):
        previous = self.part
        signal, ground = self.pinout_values
        self.error = None
        self.geometry_error = None
        try:
            if self.base_path:
                part = read_base_part(self.base_path, signal, ground, self.side, approved=True)
                if self.pinned_source_hash and part["sha256"] != self.pinned_source_hash:
                    raise RFError("The pinned connector source changed. Reopen its row to approve the new source.")
                self.part = {**part, "part_id": self.source_id}
            elif previous:
                for value, key, role in ((signal, "signal_pad", "signal"), (ground, "ground_pad", "ground")):
                    if value != previous[key]:
                        raise PinoutError(role, "Select the pinned source footprint to check the edited pinout")
                self.part = {**previous, "side": self.side}
        except SourceGeometryError as error:
            self.geometry_error = error
            if previous and previous["part_id"] != self.source_id:
                self.part = None
            self.on_log(error)
        except (OSError, ValueError, RuntimeError) as error:
            self.error = error
            self.on_log(error)
        self.mark_pins()
        self.on_change()

    def mark_pins(self):
        role = self.error.role if isinstance(self.error, PinoutError) else None
        for key, marker in self.pad_markers.items():
            message = str(self.error) if role == key else ""
            marker.set_error(message)
            self.pad_controls[key].SetToolTip(message)

    def checklist_lines(self):
        pin_issue = isinstance(self.error, PinoutError)
        chosen = self.source_id is not None
        connector = Line(DONE if chosen else MISSING, "Connector chosen")
        if self.error and not pin_issue:
            connector = Line(MISSING, "Review connector")
        if pin_issue:
            role = self.error.role
            value = self.pad_controls[role].GetStringSelection()
            entry = self.entries.get(self.source_id)
            label = (f"{role.capitalize()} pad {value} missing" if entry and value not in entry.pads
                     else f"Review {role} pad")
            return connector, Line(MISSING, label)
        if not chosen:
            return connector, Line(OPTIONAL, "Pinout")
        if self.pinout_values == ("1", "2"):
            return connector, Line(OPTIONAL, "Pinout", "default")
        return connector, Line(DONE, "Pinout")

    def finding_target(self, index):
        if index == 0:
            self.notebook.ChangeSelection(0)
            return self.table.filters["name"]
        self.notebook.ChangeSelection(1)
        role = self.error.role if isinstance(self.error, PinoutError) else "signal"
        return self.pad_controls[role]
