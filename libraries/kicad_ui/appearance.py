"""System palette, overflow text and checklist glyphs."""
import wx

from .status import CAUTION, DONE, MISSING, OPTIONAL


def _system_colour(name, fallback):
    key = getattr(wx, 'SYS_COLOUR_' + name, None)
    return wx.SystemSettings.GetColour(key) if key is not None else wx.Colour(*fallback)


def _mix_colour(base, accent, weight):
    """Blend a semantic accent into the current system surface."""
    return wx.Colour(*(round(base.Get()[index] * (1 - weight) + accent[index] * weight)
                       for index in range(3)))


def _dark_appearance():
    appearance = (wx.SystemSettings.GetAppearance()
                  if hasattr(wx.SystemSettings, 'GetAppearance') else None)
    if appearance is not None and hasattr(appearance, 'IsDark'):
        return appearance.IsDark()
    colour = _system_colour('WINDOW', (255, 255, 255))
    red, green, blue = colour.Get()[:3]
    return ((red / 255) * .299 + (green / 255) * .587 + (blue / 255) * .117) < .5


class UiPalette:
    """Semantic colours derived from wx/GTK rather than a fixed light palette."""
    def __init__(self):
        self.dark = _dark_appearance()
        self.window = _system_colour('WINDOW', (255, 255, 255))
        self.text = _system_colour('WINDOWTEXT', (0, 0, 0))
        self.panel = _system_colour('BTNFACE', (240, 240, 240))
        self.panel_text = _system_colour('BTNTEXT', (0, 0, 0))
        self.frame = _system_colour('FRAMEBK', self.panel.Get()[:3])
        self.highlight = _system_colour('HIGHLIGHT', (40, 110, 190))
        self.highlight_text = _system_colour('HIGHLIGHTTEXT', (255, 255, 255))
        self.accent = _system_colour('HOTLIGHT', self.highlight.Get()[:3])
        weight = .30 if self.dark else .13
        self.info = _mix_colour(self.panel, self.accent.Get()[:3], weight)
        self.assigned = self.info
        self.warning = _mix_colour(self.panel, (214, 145, 20), .30 if self.dark else .17)
        self.error = _mix_colour(self.panel, (190, 55, 48), .30 if self.dark else .14)
        self.success = _mix_colour(self.panel, (45, 145, 70), .28 if self.dark else .14)
        self.error_text = wx.Colour(255, 185, 178) if self.dark else wx.Colour(155, 35, 35)
        self.alternate = self.window.ChangeLightness(105 if self.dark else 96)
        self.heading = self.frame
        self.muted = _mix_colour(self.text, self.window.Get()[:3], .40)
        self.status = {
            DONE: wx.Colour(123, 216, 138) if self.dark else wx.Colour(46, 125, 50),
            MISSING: wx.Colour(255, 138, 128) if self.dark else wx.Colour(198, 40, 40),
            CAUTION: wx.Colour(255, 192, 77) if self.dark else wx.Colour(199, 119, 0),
            OPTIONAL: self.muted,
        }


def ui_palette():
    return UiPalette()


def _overflow_tooltip(control, text, padding=2, available_width=None):
    """Return the full text only when the control cannot display it."""
    text = str(text or '')
    width = (control.GetClientSize().width if available_width is None
             else available_width)
    available = width - padding
    if not text or available <= 0:
        return ''
    dc = wx.ClientDC(control)
    dc.SetFont(control.GetFont())
    clipped = wx.Control.Ellipsize(text, dc, wx.ELLIPSIZE_END, available)
    return text if clipped != text else ''


def draw_status_icon(dc, status, x, y, palette=None):
    """Draw the 14 px status glyph: check, X, exclamation mark or dash."""
    palette = palette or ui_palette()
    colour = palette.status.get(status, palette.muted)
    dc.SetPen(wx.Pen(colour, 2))
    dc.SetBrush(wx.Brush(colour))
    if status == DONE:
        dc.DrawLines([(x + 2, y + 8), (x + 5, y + 11), (x + 12, y + 3)])
    elif status == MISSING:
        dc.DrawLine(x + 3, y + 3, x + 11, y + 11)
        dc.DrawLine(x + 11, y + 3, x + 3, y + 11)
    elif status == CAUTION:
        dc.DrawLine(x + 7, y + 2, x + 7, y + 8)
        dc.DrawCircle(x + 7, y + 12, 1)
    else:
        dc.DrawLine(x + 3, y + 7, x + 11, y + 7)
