"""Native controls and drawing surfaces for the Transition preview."""

import wx

from .plan_view import paint_plan
from .section_view import paint_section


class _Canvas(wx.Panel):
    def __init__(self, parent, name, draw):
        super().__init__(parent, name=name)
        self._draw = draw
        self.SetMinSize(self.FromDIP((0, 100)))
        self.SetBackgroundStyle(wx.BG_STYLE_PAINT)
        self.Bind(wx.EVT_PAINT, self._paint)
        self.Bind(wx.EVT_SIZE, self._resize)

    def _resize(self, event):
        self.Refresh()
        event.Skip()

    def _paint(self, event):
        dc = wx.AutoBufferedPaintDC(self)
        width, height = self.GetClientSize()
        if width > 0 and height > 0:
            self._draw(wx.GraphicsContext.Create(dc), width, height, self.GetFont())


class TransitionPreview(wx.Panel):
    """Keep drawing controls independent of the editable transition recipe."""

    def __init__(self, parent, on_layer):
        super().__init__(parent)
        self._on_layer = on_layer
        self.geometry = {}
        self.layer = None
        self.unit = "mil"
        self._labels = []
        inset = self.FromDIP(8)

        body = wx.StaticBoxSizer(wx.VERTICAL, self, "Transition preview")
        plan = wx.StaticBoxSizer(wx.VERTICAL, body.GetStaticBox(), "Plan view")
        section = wx.StaticBoxSizer(wx.VERTICAL, body.GetStaticBox(), "Cross-section")
        plan_box = plan.GetStaticBox()
        section_box = section.GetStaticBox()

        tools = wx.FlexGridSizer(1, 5, 0, self.FromDIP(4))
        self.layer_up = wx.Button(plan_box, label="▲", style=wx.BU_EXACTFIT,
                                  size=self.FromDIP((36, -1)), name="Previous physical layer")
        self.layer_down = wx.Button(plan_box, label="▼", style=wx.BU_EXACTFIT,
                                    size=self.FromDIP((36, -1)), name="Next physical layer")
        self.layer_up.SetToolTip("One physical layer toward L1")
        self.layer_down.SetToolTip("One physical layer toward the bottom")
        self.layer_choice = wx.Choice(plan_box, name="Plan copper layer")
        self.layer_choice.SetMinSize(self.FromDIP((94, -1)))
        self.dimensions = wx.CheckBox(plan_box, label="Dimensions")
        self.dimensions.SetValue(True)
        tools.Add(self.layer_up, 0, wx.ALIGN_CENTER_VERTICAL)
        tools.Add(self.layer_choice, 0, wx.EXPAND)
        tools.Add(self.layer_down, 0, wx.ALIGN_CENTER_VERTICAL)
        tools.Add(self.dimensions, 0, wx.ALIGN_CENTER_VERTICAL)
        tools.Add((0, 0))
        tools.AddGrowableCol(1, 1)
        tools.AddGrowableCol(4, 2)
        plan.Add(tools, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, inset)
        self.plan = _Canvas(plan_box, "Transition plan drawing", self._paint_plan)
        plan.Add(self.plan, 1, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, inset)

        finish = wx.BoxSizer(wx.HORIZONTAL)
        self.flat = wx.RadioButton(section_box, label="Flat", style=wx.RB_GROUP)
        self.realistic = wx.RadioButton(section_box, label="Realistic")
        self.flat.SetValue(True)
        for button in (self.flat, self.realistic):
            finish.Add(button, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, inset)
            button.Bind(wx.EVT_RADIOBUTTON, self._finish_changed)
        section.Add(finish, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, inset)
        self.section = _Canvas(section_box, "Transition cross-section drawing", self._paint_section)
        section.Add(self.section, 1, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, inset)
        body.Add(plan, 9, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, inset)
        body.Add(section, 8, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, inset)
        self.SetSizer(body)

        self.layer_choice.Bind(wx.EVT_CHOICE, self._choose_layer)
        self.layer_up.Bind(wx.EVT_BUTTON, lambda event: self._step_layer(-1))
        self.layer_down.Bind(wx.EVT_BUTTON, lambda event: self._step_layer(1))
        self.dimensions.Bind(wx.EVT_CHECKBOX, lambda event: self.plan.Refresh())
        self.set_layer(None)

    def set_geometry(self, geometry):
        self.geometry = geometry or {}
        exit_layer = self.geometry.get("signal_layer")
        labels = [f"L{row['layer']}" + (" (exit)" if row["layer"] == exit_layer else "")
                  for row in self.geometry.get("layers", ())]
        if labels != self._labels:
            self._labels = labels
            self.layer_choice.SetItems(labels)
        self.set_layer(self.layer)
        self.section.Refresh()

    def set_layer(self, layer):
        count = len(self._labels)
        if not count:
            layer = None
        elif layer is None or not 1 <= layer <= count:
            layer = self.geometry.get("signal_layer") or 1
        self.layer = layer
        self.layer_choice.SetSelection(layer - 1 if layer is not None else wx.NOT_FOUND)
        self.layer_choice.Enable(layer is not None)
        self.layer_up.Enable(layer is not None and layer > 1)
        self.layer_down.Enable(layer is not None and layer < count)
        self.plan.Refresh()

    def set_unit(self, unit):
        self.unit = unit
        self.plan.Refresh()

    def _choose_layer(self, event):
        self._select_layer(self.layer_choice.GetSelection() + 1)

    def _step_layer(self, step):
        if self.layer is not None and 1 <= self.layer + step <= len(self._labels):
            self._select_layer(self.layer + step)

    def _select_layer(self, layer):
        self.set_layer(layer)
        self._on_layer(self.layer)

    def _finish_changed(self, event):
        self.section.Refresh()

    def _paint_plan(self, graphics, width, height, font):
        paint_plan(graphics, width, height, font, self.geometry, self.layer,
                   self.dimensions.GetValue(), self.unit)

    def _paint_section(self, graphics, width, height, font):
        paint_section(graphics, width, height, font, self.geometry, self.realistic.GetValue())
