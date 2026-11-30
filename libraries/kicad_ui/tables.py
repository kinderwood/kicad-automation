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
    def __init__(self, parent, label='', bold=False, background=None):
        super().__init__(parent, style=wx.BORDER_SIMPLE)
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
