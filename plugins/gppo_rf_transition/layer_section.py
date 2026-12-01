"""Draw the physical layer schematic for the RF Designer's Layers step."""

import wx

from .model import MAX_COPPER_LAYERS, MIN_COPPER_LAYERS


_WIDTH, _HEIGHT = 548, 288
_BOARD_LEFT, _BOARD_RIGHT = 36, 325
_BOARD_TOP, _BOARD_BOTTOM = 69, 216
_PIN_X = 115
_BACKGROUND = "#20272f"
_STACK = "#303d47"
_COPPER_LAYER = "#b9c6ce"
_GROUP_GUIDE = "#4a5b66"
_TEXT = "#dae4ea"
_SIGNAL = "#ffc475"
_SIGNAL_COPPER = "#ffbb63"


def _fill(graphics, colour, x, y, width, height):
    graphics.SetPen(wx.TRANSPARENT_PEN)
    graphics.SetBrush(wx.Brush(colour))
    graphics.DrawRectangle(x, y, width, height)


def _label(graphics, text, x, center):
    height = graphics.GetTextExtent(text)[1]
    graphics.DrawText(text, x, center - height / 2)


def _connector(graphics, face, front):
    graphics.SetPen(wx.Pen("#d5e0e6", 2))
    graphics.SetBrush(wx.Brush("#414e58"))
    for width, inner, outer in ((78, 0, 4), (54, 4, 16), (42, 16, 42)):
        y = face - outer if front else face + inner
        graphics.DrawRectangle(_PIN_X - width / 2, y, width, outer - inner)
    for offset, half_width in ((10, 27), (25, 21), (30, 21), (35, 21)):
        y = face - offset if front else face + offset
        graphics.StrokeLine(_PIN_X - half_width, y, _PIN_X + half_width, y)


class LayerCrossSection(wx.Panel):
    """Draw the same single signal tube for either connector pin type."""

    def __init__(self, parent):
        super().__init__(parent, size=parent.FromDIP(wx.Size(_WIDTH, _HEIGHT)),
                         name="Layer cross-section")
        self.count = None
        self.exit_layer = None
        self.side = "front"
        self.SetBackgroundStyle(wx.BG_STYLE_PAINT)
        self.Bind(wx.EVT_PAINT, self._paint)

    def DoGetBestSize(self):
        return self.FromDIP(wx.Size(_WIDTH, _HEIGHT))

    def set_layers(self, count, exit_layer, side, pin_type=None):
        """Show the mount and stack, omitting the signal path without a valid exit."""
        valid_count = type(count) is int and MIN_COPPER_LAYERS <= count <= MAX_COPPER_LAYERS
        self.count = count if valid_count else None
        valid_exit = valid_count and type(exit_layer) is int and 1 < exit_layer < count
        self.exit_layer = exit_layer if valid_exit else None
        self.side = side
        self.Refresh()

    def _paint(self, event):
        dc = wx.AutoBufferedPaintDC(self)
        dc.SetBackground(wx.Brush(self.GetParent().GetBackgroundColour()))
        dc.Clear()
        width, height = self.GetClientSize()
        scale = min(width / _WIDTH, height / _HEIGHT)
        if scale <= 0:
            return

        graphics = wx.GraphicsContext.Create(dc)
        graphics.Scale(scale, scale)
        graphics.SetPen(wx.TRANSPARENT_PEN)
        graphics.SetBrush(wx.Brush(_BACKGROUND))
        graphics.DrawRoundedRectangle(0, 0, _WIDTH, _HEIGHT, 5)
        _fill(graphics, _STACK, _BOARD_LEFT, _BOARD_TOP,
              _BOARD_RIGHT - _BOARD_LEFT, _BOARD_BOTTOM - _BOARD_TOP)
        graphics.SetPen(wx.Pen(_COPPER_LAYER, 2))
        for y in (_BOARD_TOP, _BOARD_BOTTOM):
            graphics.StrokeLine(_BOARD_LEFT, y, _BOARD_RIGHT, y)

        regular = self.GetFont()
        regular.SetFractionalPointSize(9.75)
        bold = self.GetFont().Bold()
        bold.SetFractionalPointSize(11.25)
        front = self.side == "front"
        face = _BOARD_TOP if front else _BOARD_BOTTOM
        _connector(graphics, face, front)
        graphics.SetFont(bold, _SIGNAL)
        _label(graphics, "Top mount" if front else "Bottom mount", 166,
               face - 33 if front else face + 38)

        graphics.SetFont(regular, _TEXT)
        _label(graphics, "Top · L1", 340, _BOARD_TOP)
        bottom = f"Bottom · L{self.count}" if self.count is not None else "Bottom"
        _label(graphics, bottom, 340, _BOARD_BOTTOM)
        if self.exit_layer is not None:
            self._draw_exit(graphics, regular, bold, face)

    def _draw_exit(self, graphics, regular, bold, face):
        above = self.exit_layer - 2
        below = self.count - self.exit_layer - 1
        depth = (self.exit_layer - 1) / (self.count - 1)
        nominal = _BOARD_TOP + depth * (_BOARD_BOTTOM - _BOARD_TOP)
        # Preserve space for endpoint labels and intervening-layer counts near
        # the first and last inner layers on large stacks.
        first_y = _BOARD_TOP + (32 if above else 24)
        last_y = _BOARD_BOTTOM - (32 if below else 24)
        exit_y = max(first_y, min(last_y, nominal))

        for x in range(_BOARD_LEFT, _PIN_X - 13, 9):
            _fill(graphics, _GROUP_GUIDE, x, exit_y - 1, 4, 2)
        graphics.SetPen(wx.Pen(_SIGNAL_COPPER, 2))
        graphics.SetBrush(wx.Brush("#744d2d"))
        graphics.DrawRectangle(_PIN_X - 6, min(face, exit_y), 12, abs(exit_y - face))
        _fill(graphics, _SIGNAL_COPPER, _PIN_X - 13, face - 3, 27, 6)
        _fill(graphics, _SIGNAL_COPPER, _PIN_X - 13, exit_y - 3, _BOARD_RIGHT - _PIN_X + 13, 6)
        graphics.SetFont(bold, _SIGNAL)
        _label(graphics, f"Signal exit · L{self.exit_layer}", 340, exit_y)

        graphics.SetFont(regular, _TEXT)
        for count, center in ((above, (_BOARD_TOP + exit_y) / 2),
                              (below, (exit_y + _BOARD_BOTTOM) / 2)):
            if count:
                text = "1 intervening layer" if count == 1 else f"{count} intervening layers"
                _label(graphics, text, 150, center)
