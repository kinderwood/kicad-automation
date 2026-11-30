"""Native controls shared by the RF Designer browsing steps."""

import io
import sys
import tarfile
from pathlib import Path

import wx


def dark_theme():
    return wx.SystemSettings.GetAppearance().IsDark()


def status_colour(status):
    dark = dark_theme()
    colours = {
        "done": ("#2B6736", "#8ADA98"), "error": ("#A82430", "#FF9B9B"),
        "warning": ("#845500", "#FFD076"),
    }
    return (wx.Colour(colours[status][dark]) if status in colours else
            wx.SystemSettings.GetColour(wx.SYS_COLOUR_GRAYTEXT))


STATUS_GLYPH = {"done": "✓", "error": "✕", "warning": "!", "optional": "–"}


def icon_bitmaps():
    """Get the current KiCad installation's 24 px toolbar art."""
    names = {"new_generic": wx.ART_NEW, "directory_open": wx.ART_FILE_OPEN,
             "duplicate": wx.ART_COPY, "save": wx.ART_FILE_SAVE,
             "left": wx.ART_GO_BACK, "right": wx.ART_GO_FORWARD}
    origins = (sys.executable, getattr(sys.modules.get("pcbnew"), "__file__", None))
    archives = ("share/kicad/resources/images.tar.gz", "SharedSupport/resources/images.tar.gz",
                "resources/images.tar.gz")
    dark = dark_theme()
    icons = {}
    for origin in filter(None, origins):
        for root in list(Path(origin).resolve().parents)[:8]:
            archive = next((root / item for item in archives if (root / item).is_file()), None)
            if archive is None:
                continue
            try:
                with tarfile.open(archive) as stream:
                    members = set(stream.getnames())
                    for name in names:
                        variants = (f"{name}_dark", name) if dark else (name,)
                        member = next((f"./{variant}_24.png" for variant in variants
                                       if f"./{variant}_24.png" in members), None)
                        if member is not None:
                            with stream.extractfile(member) as source:
                                image = wx.Image(io.BytesIO(source.read()), wx.BITMAP_TYPE_PNG)
                            if image.IsOk():
                                icons[name] = wx.Bitmap(image)
            except (OSError, tarfile.TarError):
                continue
            break
        if icons:
            break
    return {
        name: icons[name] if name in icons else
        wx.ArtProvider.GetBitmap(stock, wx.ART_TOOLBAR, (24, 24))
        for name, stock in names.items()
    }


def bold_font(control):
    font = wx.Font(control.GetFont())
    font.SetWeight(wx.FONTWEIGHT_BOLD)
    return font


class _BrowserRows(wx.VListBox):
    def __init__(self, parent):
        super().__init__(parent, style=wx.BORDER_NONE | wx.WANTS_CHARS)
        self.rows = []
        self.widths = []
        self.active = None
        self.SetMargins((0, 0))
        self.Bind(wx.EVT_MOTION, self._hover)
        self.Bind(wx.EVT_LEAVE_WINDOW, lambda event: self.SetToolTip(""))

    def row_height(self):
        return self.GetCharHeight() + self.FromDIP(6)

    def OnMeasureItem(self, index):
        return self.row_height()

    def OnDrawBackground(self, dc, rect, index):
        selected = self.IsSelected(index)
        colour = wx.SystemSettings.GetColour(wx.SYS_COLOUR_HIGHLIGHT if selected else
                                              wx.SYS_COLOUR_WINDOW)
        if not selected and index % 2:
            colour = colour.ChangeLightness(108 if dark_theme() else 96)
        dc.SetPen(wx.TRANSPARENT_PEN)
        dc.SetBrush(wx.Brush(colour))
        dc.DrawRectangle(rect.x, rect.y, min(rect.width, sum(self.widths)), rect.height)

    def OnDrawItem(self, dc, rect, index):
        key, values, error = self.rows[index]
        selected = self.IsSelected(index)
        text = wx.SystemSettings.GetColour(wx.SYS_COLOUR_HIGHLIGHTTEXT if selected else
                                           wx.SYS_COLOUR_WINDOWTEXT)
        dc.SetPen(wx.Pen(wx.SystemSettings.GetColour(wx.SYS_COLOUR_3DSHADOW)))
        x = rect.x
        for column, (value, width) in enumerate(zip(values, self.widths)):
            dc.SetFont(bold_font(self) if column == 0 and key == self.active else self.GetFont())
            dc.SetTextForeground(status_colour("error") if column == 0 and error and
                                 not selected else text)
            label = wx.Control.Ellipsize(value, dc, wx.ELLIPSIZE_END,
                                         max(0, width - self.FromDIP(12)))
            height = dc.GetTextExtent(label)[1]
            dc.DrawText(label, x + self.FromDIP(6), rect.y + (rect.height - height) // 2)
            x += width
            dc.DrawLine(x - 1, rect.y, x - 1, rect.bottom + 1)
        dc.DrawLine(rect.x, rect.bottom, x, rect.bottom)

    def _hover(self, event):
        index = self.VirtualHitTest(event.GetY())
        if index == wx.NOT_FOUND:
            self.SetToolTip("")
        else:
            key, values, error = self.rows[index]
            x = event.GetX()
            dc = wx.ClientDC(self)
            tip = error or ""
            for column, (value, width) in enumerate(zip(values, self.widths)):
                if x < width:
                    dc.SetFont(bold_font(self) if column == 0 and key == self.active else self.GetFont())
                    if dc.GetTextExtent(value)[0] > width - self.FromDIP(12):
                        tip = f"{value}\n{tip}".rstrip()
                    break
                x -= width
            previous = self.GetToolTip()
            if previous is None or tip != previous.GetTip():
                self.SetToolTip(tip)
        event.Skip()


class BrowserTable(wx.ScrolledWindow):
    """Size columns from their contents and scroll the results under fixed filters."""

    def __init__(self, parent, columns, on_select=None, on_open=None):
        super().__init__(parent, style=wx.HSCROLL)
        self.columns = columns
        self.SetScrollRate(self.FromDIP(10), 0)
        self.ShowScrollbars(wx.SHOW_SB_DEFAULT, wx.SHOW_SB_NEVER)
        self.SetMinSize((self.FromDIP(300), self.FromDIP(97)))
        self.content = wx.Panel(self)
        self.header = wx.Panel(self.content)
        self.filter_band = wx.Panel(self.content)
        self.labels = []
        self.filters = []
        self._header_cells = wx.BoxSizer(wx.HORIZONTAL)
        self._filter_cells = wx.BoxSizer(wx.HORIZONTAL)
        for title, choices, _minimum, _maximum in columns:
            heading_cell = wx.Panel(self.header, style=wx.BORDER_SIMPLE)
            heading_layout = wx.BoxSizer(wx.VERTICAL)
            label = wx.StaticText(heading_cell, label=title, style=wx.ST_ELLIPSIZE_END)
            label.SetFont(bold_font(label))
            heading_layout.Add(label, 1, wx.EXPAND | wx.ALL, self.FromDIP(5))
            heading_cell.SetSizer(heading_layout)
            self.labels.append(label)
            self._header_cells.Add(heading_cell, 0, wx.EXPAND)
            filter_cell = wx.Panel(self.filter_band, style=wx.BORDER_SIMPLE)
            filter_layout = wx.BoxSizer(wx.VERTICAL)
            control = None
            if choices is not None:
                if choices:
                    control = wx.Choice(filter_cell, choices=choices)
                    control.SetSelection(0)
                else:
                    control = wx.TextCtrl(filter_cell)
                control.SetName(f"Filter {title.lower()}")
                filter_layout.Add(control, 1, wx.EXPAND | wx.ALL, self.FromDIP(3))
            filter_cell.SetSizer(filter_layout)
            self.filters.append(control)
            self._filter_cells.Add(filter_cell, 0, wx.EXPAND)
        self.header.SetSizer(self._header_cells)
        self.filter_band.SetSizer(self._filter_cells)
        self.rows = _BrowserRows(self.content)
        self.rows.SetName("Search results")
        self.rows.Bind(wx.EVT_LISTBOX, lambda event: on_select(self.selection()) if on_select else None)
        if on_open:
            self.rows.Bind(wx.EVT_LISTBOX_DCLICK, lambda event: on_open(self.selection()))
            self.rows.Bind(wx.EVT_CHAR_HOOK, lambda event: self._open_on_enter(event, on_open))
        self.content_layout = wx.BoxSizer(wx.VERTICAL)
        self.content_layout.Add(self.header, 0, wx.EXPAND)
        self.content_layout.Add(self.filter_band, 0, wx.EXPAND)
        self.content_layout.Add(self.rows, 0, wx.EXPAND)
        self.content.SetSizer(self.content_layout)
        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(self.content, 0)
        self.SetSizer(sizer)
        self.Bind(wx.EVT_SIZE, self._resize)
        self.Bind(wx.EVT_SYS_COLOUR_CHANGED, self._system_colours)
        self._set_band_colours()
        self.set_rows([])

    def _system_colours(self, event):
        self._set_band_colours()
        self.rows.Refresh()
        event.Skip()

    def _set_band_colours(self):
        colour = wx.SystemSettings.GetColour(wx.SYS_COLOUR_BTNFACE)
        self.header.SetBackgroundColour(colour)
        self.filter_band.SetBackgroundColour(colour.ChangeLightness(112 if dark_theme() else 91))

    def _open_on_enter(self, event, on_open):
        if event.GetKeyCode() in (wx.WXK_RETURN, wx.WXK_NUMPAD_ENTER) and self.selection() is not None:
            on_open(self.selection())
        else:
            event.Skip()

    def set_rows(self, rows, active=None, measure_rows=None, measure=True):
        selected = self.selection()
        first = self.rows.GetVisibleRowsBegin()
        first_key = self.rows.rows[first][0] if first < len(self.rows.rows) else None
        self.rows.rows = rows
        self.rows.active = active
        self.rows.SetItemCount(len(rows))
        self.select(selected)
        first_index = next((index for index, row in enumerate(rows) if row[0] == first_key), None)
        if first_index is not None:
            self.rows.ScrollToRow(first_index)
        if measure:
            self._measure(rows if measure_rows is None else measure_rows)
        self._size_results()
        self.rows.Refresh()

    def selection(self):
        index = self.rows.GetSelection()
        return self.rows.rows[index][0] if 0 <= index < len(self.rows.rows) else None

    def select(self, key):
        selection = next((index for index, row in enumerate(self.rows.rows) if row[0] == key), wx.NOT_FOUND)
        top = self.rows.GetVisibleRowsBegin()
        visible = top <= selection < self.rows.GetVisibleRowsEnd()
        self.rows.SetSelection(selection)
        if visible and top != self.rows.GetVisibleRowsBegin():
            self.rows.ScrollToRow(top)

    def _measure(self, rows):
        dc = wx.ClientDC(self.rows)
        widths = []
        for column, ((title, _, minimum, maximum), control) in enumerate(zip(self.columns, self.filters)):
            dc.SetFont(bold_font(self.rows))
            heading = dc.GetTextExtent(title)[0]
            if column:
                dc.SetFont(self.rows.GetFont())
            content = 0
            limit = self.FromDIP(maximum - 14)
            for _, values, _ in rows:
                content = max(content, dc.GetTextExtent(values[column])[0])
                if content >= limit:
                    break
            filter_width = 0
            if isinstance(control, wx.Choice):
                filter_width = max(dc.GetTextExtent(choice)[0] for choice in control.GetItems()) + self.FromDIP(42)
            elif control is not None and control.GetHint():
                filter_width = dc.GetTextExtent(control.GetHint())[0] + self.FromDIP(12)
            width = min(self.FromDIP(maximum), max(self.FromDIP(minimum), filter_width,
                        max(heading, content) + self.FromDIP(14)))
            widths.append(width)
            self._header_cells.GetItem(column).SetMinSize((width, -1))
            self._filter_cells.GetItem(column).SetMinSize((width, -1))
            # Bound native choice/text best sizes to the column's measured limit.
            if control is not None:
                control.SetMinSize((max(1, width - self.FromDIP(10)), -1))
        self.rows.widths = widths

    def _resize(self, event):
        self._size_results()
        event.Skip()

    def _size_results(self):
        index = wx.Display.GetFromWindow(self)
        display = wx.Display(0 if index == wx.NOT_FOUND else index).GetClientArea()
        row_height = self.rows.row_height()
        desired = min(max(1, len(self.rows.rows)), 12, max(1, display.height // (3 * row_height))) * row_height
        available = self.GetClientSize().height - self.header.GetBestSize().height - self.filter_band.GetBestSize().height
        width = sum(self.rows.widths) + max(16, wx.SystemSettings.GetMetric(wx.SYS_VSCROLL_X))
        self.rows.SetMinSize((width, max(row_height, min(desired, available))))
        self.content.Layout()
        self.Layout()
        self.FitInside()
