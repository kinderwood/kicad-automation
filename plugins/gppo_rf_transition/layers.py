"""Native stackup controls for the RF Layers step."""

import wx

from .kicad_ui.appearance import ui_palette
from .kicad_ui.status import DONE, MISSING, OPTIONAL, Line
from .layer_section import LayerCrossSection
from .model import MAX_COPPER_LAYERS, MIN_COPPER_LAYERS, RFError, copper_layers


SELECT_LAYER = "Select layer"


class LayersPage(wx.Panel):
    """Edit physical layer choices and show their schematic cross-section."""

    def __init__(self, parent, on_layers, on_side):
        super().__init__(parent)
        self.on_layers = on_layers
        self.copper_layer_count = None
        self.exit_layer = None
        self.can_edit_layers = False
        self._syncing = False

        self.mount_side = wx.Choice(self, choices=["Front", "Back"])
        self.copper_count = wx.SpinCtrl(self, min=MIN_COPPER_LAYERS, max=MAX_COPPER_LAYERS,
                                        style=wx.SP_ARROW_KEYS | wx.TE_PROCESS_ENTER)
        self.signal_exit = wx.Choice(self)
        self.exit_hint = wx.StaticText(self, label="Inner layers only")
        self.cross_section = LayerCrossSection(self)

        self.mount_side.Bind(wx.EVT_CHOICE, lambda event: on_side(self.mount_side.GetStringSelection().lower()))
        # The first digit of a typed count may temporarily exclude the chosen exit.
        self.copper_count.Bind(wx.EVT_SPINCTRL, self.change_count)
        self.copper_count.Bind(wx.EVT_TEXT_ENTER, self.change_count)
        self.copper_count.Bind(wx.EVT_KILL_FOCUS, self.change_count)
        self.signal_exit.Bind(wx.EVT_CHOICE, self.change_exit)
        self.mount_side.SetSelection(0)
        self.copper_count.SetValue("")

        fields = wx.FlexGridSizer(cols=2, vgap=self.FromDIP(10), hgap=self.FromDIP(8))
        for label, control, width in (
            ("Mount side", self.mount_side, 110),
            ("PCB copper layers", self.copper_count, 90),
            ("Signal exit layer", self.signal_exit, 130),
        ):
            caption = wx.StaticText(self, label=label + ":")
            caption.SetMinSize((self.FromDIP(138), -1))
            control.SetName(label)
            native_width = control.GetBestSize().width if control is self.copper_count else 0
            control.SetMinSize((max(self.FromDIP(width), native_width), -1))
            fields.Add(caption, 0, wx.ALIGN_CENTER_VERTICAL)
            row = wx.BoxSizer(wx.HORIZONTAL)
            row.Add(control, 0, wx.ALIGN_CENTER_VERTICAL)
            if control is self.signal_exit:
                row.Add(self.exit_hint, 0, wx.ALIGN_CENTER_VERTICAL | wx.LEFT, self.FromDIP(6))
            fields.Add(row)

        heading = wx.StaticText(self, label="Layer cross-section")
        heading.SetFont(heading.GetFont().Bold())
        layout = wx.BoxSizer(wx.VERTICAL)
        layout.Add(fields)
        layout.Add(heading, 0, wx.TOP | wx.BOTTOM, self.FromDIP(10))
        layout.Add(self.cross_section)
        self.SetSizer(layout)
        self.apply_theme()

    def apply_theme(self):
        palette = ui_palette()
        self.exit_hint.SetForegroundColour(palette.muted)
        self.cross_section.Refresh()

    def set_values(self, params, side, pin_type, *, active):
        self.can_edit_layers = active and params is not None
        params = params or {}
        count = params.get("copper_layer_count")
        try:
            inner = copper_layers(count)[1:-1]
        except RFError:
            count, inner = None, []
        signal = params.get("signal_layer")
        exit_layer = signal if type(signal) is int and signal in inner else None
        count_changed = self.copper_layer_count != count
        self.copper_layer_count, self.exit_layer = count, exit_layer

        self._syncing = True
        try:
            self.mount_side.SetSelection(1 if side == "back" else 0)
            if count_changed and self.copper_count.GetTextValue() != str(count):
                self.copper_count.SetValue("" if count is None else count)
            choices = [f"L{layer}" for layer in inner]
            if exit_layer is None:
                choices.insert(0, SELECT_LAYER)
            if self.signal_exit.GetItems() != choices:
                self.signal_exit.SetItems(choices)
            selected = f"L{exit_layer}" if exit_layer is not None else SELECT_LAYER
            if self.signal_exit.GetStringSelection() != selected:
                self.signal_exit.SetStringSelection(selected)
        finally:
            self._syncing = False

        self.mount_side.Enable(active)
        self.copper_count.Enable(self.can_edit_layers)
        self.signal_exit.Enable(self.can_edit_layers and count is not None)
        self.signal_exit.SetToolTip("Choose a physical inner layer." if exit_layer is None else "")
        hint = "Fix the recipe JSON to edit layer settings." if active and not self.can_edit_layers else "Inner layers only"
        if self.exit_hint.GetLabel() != hint:
            self.exit_hint.SetLabel(hint)
            self.Layout()
        self.cross_section.set_layers(count, exit_layer, side, pin_type)

    def change_count(self, event):
        self.commit_count()
        event.Skip()

    def commit_count(self):
        if self._syncing or not self.can_edit_layers:
            return
        try:
            count = int(self.copper_count.GetTextValue())
        except ValueError:
            count = None
        if count is None or not MIN_COPPER_LAYERS <= count <= MAX_COPPER_LAYERS:
            self._syncing = True
            try:
                current = self.copper_layer_count
                self.copper_count.SetValue("" if current is None else current)
            finally:
                self._syncing = False
        elif count != self.copper_layer_count:
            inner = copper_layers(count)[1:-1]
            self.on_layers(count, self.exit_layer if self.exit_layer in inner else None)

    def change_exit(self, event):
        if not self._syncing and self.can_edit_layers:
            value = self.signal_exit.GetStringSelection()
            if value and value != SELECT_LAYER:
                self.on_layers(self.copper_layer_count, int(value[1:]))

    def checklist_lines(self, active):
        if not active:
            return (Line(OPTIONAL, "PCB copper layers"), Line(OPTIONAL, "Signal exit layer"))
        if not self.can_edit_layers:
            return (Line(MISSING, "Review recipe JSON"), Line(OPTIONAL, "Signal exit layer"))
        count, exit_layer = self.copper_layer_count, self.exit_layer
        return (
            Line(DONE, "PCB copper layers", str(count)) if count is not None else Line(MISSING, "Enter PCB copper layers"),
            Line(DONE, "Signal exit layer", f"L{exit_layer}") if exit_layer is not None
            else Line(MISSING, "Choose signal exit"),
        )
