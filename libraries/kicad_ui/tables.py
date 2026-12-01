"""Workflow table surfaces, filters, cells, and bounded column sizing."""
import wx
import wx.grid as grid

from .appearance import draw_status_icon, ui_palette
from .status import MISSING


class AssignmentRenderer(grid.GridCellStringRenderer):
    """Draw a table entry cell: white, blue outline, chevron.

    The cell's attribute background still records its state (assigned, missing
    or conflicting) for the workflow, but it is never painted as a fill. A
    missing or conflicting entry gets a red outline and the red X in a slot
    that is always reserved, so the text does not shift when it appears.
    """
    SLOT = 18

    def __init__(self, arrow=True):
        super().__init__()
        self.arrow = arrow

    def Clone(self):
        return AssignmentRenderer(self.arrow)

    @staticmethod
    def needs_attention(colour, palette=None):
        palette = palette or ui_palette()
        return colour.Get()[:3] in (palette.warning.Get()[:3], palette.error.Get()[:3])

    def Draw(self, table, attr, dc, rect, row, column, selected):
        palette = ui_palette()
        value = table.GetCellValue(row, column)
        dc.SetFont(attr.GetFont())
        if not self.arrow:
            background = table.GetLabelBackgroundColour()
            dc.SetPen(wx.Pen(background))
            dc.SetBrush(wx.Brush(background))
            dc.DrawRectangle(rect)
            dc.SetTextForeground(table.GetLabelTextColour())
            _, text_height = dc.GetTextExtent(value)
            dc.DrawText(value, rect.x + 6, rect.y + max(1, (rect.height - text_height) // 2))
            return
        problem = self.needs_attention(attr.GetBackgroundColour(), palette)
        dc.SetPen(wx.Pen(palette.window))
        dc.SetBrush(wx.Brush(palette.window))
        dc.DrawRectangle(rect)
        dc.SetPen(wx.Pen(palette.status[MISSING] if problem else palette.highlight, 2))
        dc.SetBrush(wx.TRANSPARENT_BRUSH)
        dc.DrawRectangle(rect.x + 1, rect.y + 1, rect.width - 2, rect.height - 2)
        if problem:
            draw_status_icon(dc, MISSING, rect.x + 3,
                             rect.y + (rect.height - 14) // 2, palette)
        text = value or 'Select…'
        dc.SetTextForeground(palette.text if value else palette.muted)
        clipped = wx.Control.Ellipsize(text, dc, wx.ELLIPSIZE_END,
                                       max(0, rect.width - self.SLOT - 20))
        _, text_height = dc.GetTextExtent(clipped)
        dc.DrawText(clipped, rect.x + self.SLOT + 2,
                    rect.y + max(1, (rect.height - text_height) // 2))
        center_x = rect.GetRight() - 10
        center_y = rect.y + rect.height // 2
        dc.SetPen(wx.Pen(palette.text))
        dc.SetBrush(wx.Brush(palette.text))
        dc.DrawPolygon((wx.Point(center_x - 4, center_y - 2),
                        wx.Point(center_x + 4, center_y - 2),
                        wx.Point(center_x, center_y + 3)))


class TableTextCell(wx.Panel):
    """Vertically aligned read-only cell for a composed native table."""
    def __init__(self, parent, label='', bold=False, background=None, style=wx.BORDER_SIMPLE):
        super().__init__(parent, style=style)
        self.text = wx.StaticText(self, label=label, style=wx.ST_ELLIPSIZE_END)
        if bold:
            font = self.text.GetFont()
            font.SetWeight(wx.FONTWEIGHT_BOLD)
            self.text.SetFont(font)
        layout = wx.BoxSizer(wx.HORIZONTAL)
        layout.Add(self.text, 1, wx.ALIGN_CENTER_VERTICAL | wx.LEFT | wx.RIGHT, 7)
        self.SetSizer(layout)
        self.set_colours(background or ui_palette().window, ui_palette().text)

    def SetLabel(self, label):
        self.text.SetLabel(label)

    def GetLabel(self):
        return self.text.GetLabel()

    def set_colours(self, background, foreground):
        self.SetBackgroundColour(background)
        self.SetForegroundColour(foreground)
        self.text.SetBackgroundColour(background)
        self.text.SetForegroundColour(foreground)
        self.Refresh()


class TableDividerCell(wx.Panel):
    """One segment of a contiguous divider across a composed table."""
    def __init__(self, parent):
        super().__init__(parent)
        self.SetMinSize((-1, 9))
        self.SetMaxSize((-1, 9))
        self.Bind(wx.EVT_PAINT, self._paint)

    def _paint(self, event):
        palette = ui_palette()
        dc = wx.PaintDC(self)
        dc.SetBackground(wx.Brush(palette.window))
        dc.Clear()
        dc.SetPen(wx.Pen(palette.frame))
        dc.DrawLine(0, 4, self.GetClientSize().width, 4)


class ReadOnlyTable(grid.GridTableBase):
    def __init__(self, headings, rows):
        super().__init__()
        self.headings, self.rows = tuple(headings), rows
    def GetNumberRows(self): return len(self.rows)
    def GetNumberCols(self): return len(self.headings)
    def GetColLabelValue(self, col): return self.headings[col]
    def GetValue(self, row, col):
        return str(self.rows[row][col]) if col < len(self.rows[row]) else ''
    def IsEmptyCell(self, row, col): return not self.GetValue(row, col)
    def SetValue(self, row, col, value): pass


def fit_grid_contents(view, columns):
    """Size a compact grid from its headers, values and bounded column roles."""
    dc = wx.ClientDC(view)
    for column, (values, minimum, maximum, *extra) in enumerate(columns):
        dc.SetFont(view.GetLabelFont())
        measured = dc.GetTextExtent(view.GetColLabelValue(column))[0]
        dc.SetFont(view.GetDefaultCellFont())
        measured = max(
            [measured] + [dc.GetTextExtent(str(value))[0] for value in values],
        )
        view.SetColSize(column, max(minimum, min(maximum, measured + 28 + sum(extra))))
    width = sum(view.GetColSize(column) for column in range(view.GetNumberCols()))
    width += view.GetNumberCols() + 2
    height = view.GetColLabelSize() + sum(
        view.GetRowSize(row) for row in range(view.GetNumberRows())
    ) + 2
    view.SetMinSize((width, height))
    view.SetMaxSize((width, height))

def assignment_table(parent, columns):
    """Create a bordered table surface with a semantic window-colour inset."""
    palette = ui_palette()
    surface = wx.Panel(parent, style=wx.BORDER_SIMPLE)
    surface.SetBackgroundColour(palette.window)
    inset = wx.BoxSizer(wx.VERTICAL)
    table = wx.Panel(surface)
    table.SetBackgroundColour(palette.window)
    cells = wx.FlexGridSizer(cols=columns, hgap=0, vgap=0)
    table.SetSizer(cells)
    inset.Add(table, 0, wx.ALL, 4)
    surface.SetSizer(inset)
    return surface, table, cells

def table_search(parent, on_change, width=None):
    search = wx.SearchCtrl(parent, style=wx.TE_PROCESS_ENTER)
    search.SetDescriptiveText('Search')
    if width is not None:
        search.SetMinSize((width, -1))
        search.SetMaxSize((width, -1))
    search.Bind(wx.EVT_TEXT, on_change)
    return search


class FilteredTable(wx.Panel):
    """Compact browser with aligned filters and independent open/selected rows.

    Each column is (key, heading, filter). A string filter is a search hint,
    a sequence supplies choices (the first means all), and None leaves a gap.
    The enclosing step scrolls the whole table horizontally as a unit.
    """
    def __init__(self, parent, columns, on_selection, on_open, *, width_limits=None,
                 retain_selection=False):
        super().__init__(parent, style=wx.BORDER_SIMPLE)
        self.width_limits = width_limits or {}
        self.columns = list(columns)
        self.on_selection = on_selection
        self.on_open = on_open
        self._rows = []
        self._visible = []
        self._selected = None
        self._preferred_selection = None
        self._retain_selection = retain_selection
        self._active = None
        self._updating = False
        self.filters = {}
        self._headings = []
        self._slots = []
        palette = ui_palette()
        layout = wx.BoxSizer(wx.VERTICAL)
        self._header = header = wx.Panel(self)
        header.SetBackgroundColour(wx.SystemSettings.GetColour(wx.SYS_COLOUR_3DSHADOW))
        headings = wx.BoxSizer(wx.HORIZONTAL)
        header.SetSizer(headings)
        self._band = band = wx.Panel(self)
        band.SetBackgroundColour(palette.info)
        filters = wx.BoxSizer(wx.HORIZONTAL)
        self._bold = self.GetFont().Bold()
        for key, title, spec in self.columns:
            heading = TableTextCell(header, title, bold=True, background=palette.panel,
                                    style=wx.BORDER_NONE)
            self._headings.append(heading)
            headings.Add(heading, 0, wx.EXPAND | wx.RIGHT | wx.BOTTOM, 1)
            slot = wx.Panel(band)
            slot.SetBackgroundColour(palette.info)
            self._slots.append(slot)
            filters.Add(slot, 0, wx.EXPAND)
            if spec is None:
                continue
            if isinstance(spec, str):
                control = table_search(slot, self._filter_event)
                control.SetDescriptiveText(spec)
            else:
                control = wx.Choice(slot, choices=list(spec))
                control.SetSelection(0)
                control.Bind(wx.EVT_CHOICE, self._filter_event)
            control.SetName(title + ' filter')
            self.filters[key] = control
            inset = wx.BoxSizer(wx.VERTICAL)
            inset.Add(control, 0, wx.EXPAND | wx.LEFT | wx.RIGHT, self.FromDIP(4))
            wrapper = wx.BoxSizer(wx.VERTICAL)
            wrapper.Add(inset, 0, wx.EXPAND | wx.TOP | wx.BOTTOM, self.FromDIP(5))
            slot.SetSizer(wrapper)
        band.SetSizer(filters)
        layout.Add(header)
        layout.Add(band, 0, wx.EXPAND)
        self.results = wx.ListCtrl(
            self, style=wx.LC_REPORT | wx.LC_NO_HEADER | wx.LC_SINGLE_SEL |
                        wx.LC_HRULES | wx.LC_VRULES | wx.BORDER_NONE)
        for index, (_, heading, _) in enumerate(self.columns):
            self.results.InsertColumn(index, heading)
        self.results.Bind(wx.EVT_LIST_ITEM_SELECTED, self._selection_event)
        self.results.Bind(wx.EVT_LIST_ITEM_DESELECTED, self._selection_event)
        self.results.Bind(wx.EVT_LIST_ITEM_ACTIVATED, self._open_event)
        self.results.Bind(wx.EVT_MOTION, self._tooltip)
        layout.Add(self.results, 0, wx.EXPAND)
        self.SetSizer(layout)
        self.set_rows([])
        self.Bind(wx.EVT_SYS_COLOUR_CHANGED, self._theme_changed)

    def _theme_changed(self, event):
        palette = ui_palette()
        self._header.SetBackgroundColour(wx.SystemSettings.GetColour(wx.SYS_COLOUR_3DSHADOW))
        self._band.SetBackgroundColour(palette.info)
        for heading, slot in zip(self._headings, self._slots):
            heading.set_colours(palette.panel, palette.text)
            slot.SetBackgroundColour(palette.info)
        for index in range(self.results.GetItemCount()):
            self.results.SetItemBackgroundColour(index, palette.alternate if index % 2 else palette.window)
        self.Refresh()
        event.Skip()

    @property
    def selected_key(self):
        return self._selected

    def set_rows(self, rows, *, filter_choices=None):
        for key, choices in (filter_choices or {}).items():
            self._replace_choices(key, choices)
        self._rows = list(rows)
        self._measure_columns()
        self._refilter()

    def _replace_choices(self, key, choices):
        control = self.filters[key]
        previous = control.GetStringSelection()
        control.Set(list(choices))
        if not control.SetStringSelection(previous) and control.GetCount():
            control.SetSelection(0)

    def set_filter_choices(self, key, choices):
        self._replace_choices(key, choices)
        self._measure_columns()
        self._refilter()

    def set_active(self, key):
        self._active = key
        for index, (item_key, _) in enumerate(self._visible):
            self.results.SetItemFont(index, self._bold if item_key == key else self.GetFont())

    def select_key(self, key):
        """Show a model's existing choice without invoking its selection handler."""
        self._preferred_selection = key
        self._updating = True
        try:
            index = self.results.GetFirstSelected()
            if index != wx.NOT_FOUND:
                self.results.Select(index, False)
            self._selected = None
            for index, (item_key, _) in enumerate(self._visible):
                if item_key == key:
                    self.results.Select(index)
                    self._selected = key
                    break
        finally:
            self._updating = False

    def _measure_columns(self):
        dc = wx.ClientDC(self)
        dc.SetFont(self._bold)
        self._widths = []
        for index, (key, title, spec) in enumerate(self.columns):
            minimum = dc.GetTextExtent(title).width + self.FromDIP(18)
            control = self.filters.get(key)
            if control:
                if isinstance(spec, str):
                    minimum = max(minimum, dc.GetTextExtent(spec).width + self.FromDIP(68))
                else:
                    minimum = max(minimum, control.GetBestSize().width + self.FromDIP(8))
            limit = self.FromDIP(self.width_limits.get(key, 256 if isinstance(spec, str) else 160))
            width = minimum
            padding = self.FromDIP(16)
            for value in dict.fromkeys(str(row.get(key, '')) for _, row in self._rows):
                if width >= limit:
                    break
                width = max(width, min(limit, dc.GetTextExtent(value).width + padding))
            self._widths.append(width)
            self._headings[index].SetMinSize((width - 1, self.FromDIP(32) - 1))
            self._slots[index].SetMinSize((width, -1))
            self.results.SetColumnWidth(index, width)

    def _filter_event(self, event):
        self._refilter()
        event.Skip()

    def _refilter(self):
        terms = {}
        for key, control in self.filters.items():
            if isinstance(control, wx.Choice):
                if control.GetSelection() > 0:
                    terms[key] = (control.GetStringSelection().casefold(), False)
            elif control.GetValue().strip():
                terms[key] = (control.GetValue().strip().casefold(), True)
        self._visible = []
        for item_key, row in self._rows:
            for key, (term, partial) in terms.items():
                value = str(row.get(key, '')).casefold()
                matches = term in value if partial else term == value
                if not matches:
                    break
            else:
                self._visible.append((item_key, row))
        previous = self._selected
        selection = self._preferred_selection if self._retain_selection else previous
        self._selected = None
        self._updating = True
        self.results.Freeze()
        try:
            self.results.DeleteAllItems()
            palette = ui_palette()
            for index, (key, row) in enumerate(self._visible):
                self.results.InsertItem(index, str(row.get(self.columns[0][0], '')))
                for col, (field, _, _) in enumerate(self.columns[1:], 1):
                    self.results.SetItem(index, col, str(row.get(field, '')))
                self.results.SetItemBackgroundColour(index, palette.alternate if index % 2 else palette.window)
                if key == self._active:
                    self.results.SetItemFont(index, self._bold)
                if key == selection:
                    self.results.Select(index)
                    self._selected = key
            self._fit_height()
        finally:
            self.results.Thaw()
            self._updating = False
        if previous != self._selected:
            self.on_selection(self._selected)

    def _fit_height(self):
        height = (self.results.GetItemRect(0).height if self._visible else 0)
        height = max(height, self.GetCharHeight() + self.FromDIP(6))
        available = wx.GetClientDisplayRect().height
        limit = max(1, min(12, int(available / 3 / height)))
        rows = max(1, min(limit, len(self._visible)))
        scrollbar = wx.SystemSettings.GetMetric(wx.SYS_VSCROLL_X) if len(self._visible) > rows else 0
        self.results.SetMinSize((sum(self._widths) + max(0, scrollbar), rows * height + 2))
        self.SetMinClientSize(self.GetSizer().CalcMin())
        self.Layout()
        viewport = self.GetParent()
        viewport.Layout()
        if isinstance(viewport, wx.ScrolledWindow) and viewport.GetSizer():
            viewport.FitInside()

    def _selection_event(self, event):
        if not self._updating:
            index = self.results.GetFirstSelected()
            key = self._visible[index][0] if 0 <= index < len(self._visible) else None
            if key != self._selected:
                self._selected = key
                if key is not None:
                    self._preferred_selection = key
                self.on_selection(key)
        event.Skip()

    def _open_event(self, event):
        index = event.GetIndex()
        if 0 <= index < len(self._visible):
            self.on_open(self._visible[index][0])

    def _tooltip(self, event):
        point = event.GetPosition()
        index, _ = self.results.HitTest(point)
        text = ''
        x = 0
        if 0 <= index < len(self._visible):
            key, row = self._visible[index]
            dc = wx.ClientDC(self.results)
            dc.SetFont(self._bold if key == self._active else self.GetFont())
            for (field, _, _), width in zip(self.columns, self._widths):
                if x <= point.x < x + width:
                    value = str(row.get(field, ''))
                    if dc.GetTextExtent(value).width > width - self.FromDIP(12):
                        text = value
                    break
                x += width
        if self.results.GetToolTipText() != text:
            self.results.SetToolTip(text)
        event.Skip()
