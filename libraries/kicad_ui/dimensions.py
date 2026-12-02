"""Native dimension input used by the KiCad plugin family."""
import wx

from .units import DIMENSION_UNITS, dimension_text, parse_dimension


class DimensionInput(wx.Panel):
    """A numeric linear-dimension input with an independent unit selector."""
    def __init__(self, parent, value='0', unit='mil', compact=False):
        super().__init__(parent)
        layout = wx.BoxSizer(wx.HORIZONTAL)
        self.text = wx.TextCtrl(self, value=str(value), style=wx.TE_PROCESS_ENTER)
        self.units = wx.Choice(self, choices=list(DIMENSION_UNITS))
        self.units.SetStringSelection(unit)
        self.units.SetMinSize((70, -1))
        control_height = max(
            28, self.text.GetBestSize().height, self.units.GetBestSize().height,
        )
        self.text.SetMinSize((-1, control_height))
        self.units.SetMinSize((70, control_height))
        if compact:
            self.text.SetMinSize((86, -1))
            self.text.SetMaxSize((110, -1))
        layout.Add(self.text, 0 if compact else 1, wx.RIGHT, 4)
        layout.Add(self.units, 0)
        self.SetSizer(layout)
        if compact:
            self.SetMinSize((180, -1))
        self._change_handler = None
        self.text.Bind(wx.EVT_TEXT_ENTER, self._normalize)
        self.text.Bind(wx.EVT_KILL_FOCUS, self._normalize)

    def bind_changed(self, handler):
        self._change_handler = handler
        # Dimension fields are value-entry controls. Commit them on Enter,
        # focus departure or unit selection instead of rebuilding downstream
        # views after every partially typed character.
        self.units.Bind(wx.EVT_CHOICE, handler)

    def _normalize(self, event):
        try:
            _value_mm, unit, number_text = parse_dimension(
                self.text.GetValue(), self.units.GetStringSelection(),
            )
        except ValueError:
            pass
        else:
            self.text.ChangeValue(number_text)
            self.units.SetStringSelection(unit)
            if self._change_handler is not None:
                self._change_handler()
        event.Skip()

    def value_mm(self):
        value_mm, _unit, _number_text = parse_dimension(
            self.text.GetValue(), self.units.GetStringSelection(),
        )
        return value_mm

    def selected_unit(self):
        if not self.text.GetValue().strip():
            return self.units.GetStringSelection()
        _value_mm, unit, _number_text = parse_dimension(
            self.text.GetValue(), self.units.GetStringSelection(),
        )
        return unit

    def set_mm(self, value_mm, unit=None):
        unit = unit or self.units.GetStringSelection() or 'mm'
        self.units.SetStringSelection(unit)
        self.text.ChangeValue('' if value_mm is None else dimension_text(value_mm, unit))

    def ChangeValue(self, value):
        self.text.ChangeValue(str(value))

    def GetValue(self):
        return self.text.GetValue()
