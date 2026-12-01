"""Stepped window layout, navigation, toolbar controls and finding highlight."""
import wx

from .appearance import _mix_colour, draw_status_icon, ui_palette
from .status import OPTIONAL


class StepList(wx.VListBox):
    """Grouped steps with one status icon each.

    The icon sits in a gutter outside the selection highlight, so it keeps its
    colour on the selected step. Group headings are drawn above the first step
    of each group and are not selectable.
    """
    GUTTER = 28

    def __init__(self, parent, choices, groups=()):
        super().__init__(parent, style=wx.BORDER_SIMPLE | wx.WANTS_CHARS)
        self.choices = tuple(choices)
        self.headings = {self.choices.index(steps[0]): title for title, steps in groups}
        self.statuses = [OPTIONAL] * len(self.choices)
        self.SetItemCount(len(self.choices))
        self.apply_theme()

    def GetCount(self):
        return len(self.choices)

    def set_statuses(self, statuses):
        statuses = list(statuses)
        if statuses != self.statuses:
            self.statuses = statuses
            self.Refresh()

    def item_font(self, index):
        font = wx.Font(self.GetFont())
        font.SetWeight(
            wx.FONTWEIGHT_BOLD if index == self.GetSelection() else wx.FONTWEIGHT_NORMAL
        )
        return font

    def heading_font(self):
        font = wx.Font(self.GetFont())
        font.SetWeight(wx.FONTWEIGHT_BOLD)
        return font

    def row_height(self):
        return wx.ClientDC(self).GetCharHeight() + 8

    def heading_height(self):
        return wx.ClientDC(self).GetCharHeight() + 12

    def best_size(self):
        dc = wx.ClientDC(self)
        dc.SetFont(self.heading_font())
        width = max(dc.GetTextExtent(text)[0] for text in self.choices) + self.GUTTER + 22
        height = sum(self.OnMeasureItem(index) for index in range(len(self.choices))) + 6
        return width, height

    def OnMeasureItem(self, index):
        return self.row_height() + (self.heading_height() if index in self.headings else 0)

    def OnDrawBackground(self, dc, rect, index):
        dc.SetPen(wx.Pen(ui_palette().window))
        dc.SetBrush(wx.Brush(ui_palette().window))
        dc.DrawRectangle(rect)

    def OnDrawItem(self, dc, rect, index):
        palette = ui_palette()
        top = rect.y
        if index in self.headings:
            dc.SetFont(self.heading_font())
            dc.SetTextForeground(palette.text)
            dc.DrawText(self.headings[index], rect.x + 8, top + 7)
            top += self.heading_height()
        height = self.row_height()
        draw_status_icon(dc, self.statuses[index], rect.x + 8, top + (height - 14) // 2, palette)
        selected = index == self.GetSelection()
        if selected:
            dc.SetPen(wx.Pen(palette.highlight))
            dc.SetBrush(wx.Brush(palette.highlight))
            dc.DrawRectangle(rect.x + self.GUTTER, top + 1,
                             rect.width - self.GUTTER - 4, height - 2)
        dc.SetFont(self.item_font(index))
        dc.SetTextForeground(palette.highlight_text if selected else palette.text)
        _width, text_height = dc.GetTextExtent(self.choices[index])
        dc.DrawText(self.choices[index], rect.x + self.GUTTER + 6,
                    top + max(0, (height - text_height) // 2))

    def apply_theme(self):
        palette = ui_palette()
        self.SetBackgroundColour(palette.window)
        self.SetForegroundColour(palette.text)
        self.Refresh()


class ChecklistView(wx.Panel):
    """The About-this-step checklist: every concern always listed, in place."""

    def __init__(self, parent, on_select=None, background='info'):
        super().__init__(parent)
        self.lines = ()
        self.on_select = on_select
        self.background = background
        self.SetBackgroundStyle(wx.BG_STYLE_PAINT)
        self.Bind(wx.EVT_PAINT, self.paint)
        self.Bind(wx.EVT_LEFT_UP, self.clicked)

    def row_height(self):
        return self.GetCharHeight() + 8

    def set_lines(self, lines):
        lines = tuple(lines)
        if lines != self.lines:
            self.lines = lines
            self.SetMinSize((self.GetMinSize().width,
                             self.row_height() * max(1, len(lines))))
            self.Refresh()

    def clicked(self, event):
        index = event.GetY() // self.row_height()
        if self.on_select and 0 <= index < len(self.lines):
            self.on_select(index, self.lines[index])
        event.Skip()

    def paint(self, event):
        dc = wx.AutoBufferedPaintDC(self)
        palette = ui_palette()
        dc.SetBackground(wx.Brush(getattr(palette, self.background)))
        dc.Clear()
        dc.SetFont(self.GetFont())
        width, height = self.GetClientSize().width, self.row_height()
        for index, line in enumerate(self.lines):
            top = index * height
            draw_status_icon(dc, line.status, 0, top + (height - 14) // 2, palette)
            _w, text_height = dc.GetTextExtent(line.label)
            dc.SetTextForeground(palette.text)
            dc.DrawText(line.label, 20, top + (height - text_height) // 2)
            if line.count:
                dc.SetTextForeground(palette.muted)
                dc.DrawText(line.count, width - dc.GetTextExtent(line.count)[0],
                            top + (height - text_height) // 2)


class Spotlight:
    """Point at a control: a blue outline fades in, holds, and fades out.

    The page scrolls smoothly to the control first when it is out of view.
    Nothing is selected and nothing moves. The outline is four thin strips in
    the margin around the control: real windows, so every platform paints
    them, and they are removed afterwards.
    """
    TICK, FADE_IN, HOLD, FADE_OUT, SCROLL_STEPS = 40, 300, 3000, 600, 8

    def __init__(self, owner):
        self.target, self.elapsed, self.scroll, self.strips = None, 0, [], []
        self.timer = wx.Timer(owner)
        owner.Bind(wx.EVT_TIMER, self._tick, self.timer)

    @classmethod
    def strength(cls, elapsed):
        """Outline opacity, 0 to 1, at ``elapsed`` milliseconds."""
        if elapsed < cls.FADE_IN:
            return max(0.0, elapsed / cls.FADE_IN)
        if elapsed <= cls.FADE_IN + cls.HOLD:
            return 1.0
        return max(0.0, 1 - (elapsed - cls.FADE_IN - cls.HOLD) / cls.FADE_OUT)

    def show(self, target):
        self.stop()
        self.target, self.elapsed = target, 0
        self.scroll = self._scroll_plan(target)
        self.timer.Start(self.TICK)

    def stop(self):
        self.timer.Stop()
        self.target = None
        for strip in self.strips:
            if strip:
                strip.Destroy()
        self.strips = []

    def _place(self):
        """Create or move the four strips to sit just outside the control."""
        rect = self.target.GetRect()
        rect.Inflate(4, 4)
        edges = ((rect.x, rect.y, rect.width, 2), (rect.x, rect.Bottom - 1, rect.width, 2),
                 (rect.x, rect.y, 2, rect.height), (rect.Right - 1, rect.y, 2, rect.height))
        if not self.strips:
            parent = self.target.GetParent()
            self.strips = [wx.Window(parent, size=(2, 2)) for _edge in edges]
        for strip, (x, y, width, height) in zip(self.strips, edges):
            strip.SetSize(x, y, width, height)

    def _scroll_plan(self, target):
        """Scroll positions that bring ``target`` into view in a few even steps."""
        page = target.GetParent()
        while page is not None and not isinstance(page, wx.ScrolledWindow):
            page = page.GetParent()
        if page is None:
            return []
        self.page = page
        top = page.ScreenToClient(target.ClientToScreen((0, 0))).y
        height = page.GetClientSize().height
        if 0 <= top and top + target.GetSize().height <= height:
            return []
        unit = max(1, page.GetScrollPixelsPerUnit()[1])
        x, start = page.GetViewStart()
        end = max(0, start + (top - 20) // unit)
        return [(x, round(start + (end - start) * step / self.SCROLL_STEPS))
                for step in range(1, self.SCROLL_STEPS + 1)]

    def _tick(self, event):
        if not self.target:
            self.stop()
            return
        if self.scroll:
            self.page.Scroll(*self.scroll.pop(0))
            return
        self.elapsed += self.TICK
        if self.elapsed >= self.FADE_IN + self.HOLD + self.FADE_OUT:
            self.stop()
            return
        parent = self.target.GetParent()
        colour = _mix_colour(parent.GetBackgroundColour(), ui_palette().accent.Get()[:3],
                             self.strength(self.elapsed))
        self._place()
        for strip in self.strips:
            strip.SetBackgroundColour(colour)
            strip.Refresh()


class ToolButton(wx.Control):
    """A flat icon button that behaves like KiCad's toolbar buttons.

    The pointer over it lightens a square behind the icon; holding the button
    down, or a toggle that is on, darkens it. It sends ``EVT_BUTTON``.
    """
    PAD = 4

    def __init__(self, parent, bitmap, toggle=False):
        super().__init__(parent, style=wx.BORDER_NONE)
        self.bitmap, self.toggle = bitmap, toggle
        self.disabled = bitmap.ConvertToDisabled()
        self.hover = self.down = self.value = False
        self.SetBackgroundStyle(wx.BG_STYLE_PAINT)
        side = max(bitmap.GetWidth(), bitmap.GetHeight()) + 2 * self.PAD
        self.SetMinSize((side, side))
        self.SetMaxSize((side, side))
        self.Bind(wx.EVT_PAINT, self._paint)
        self.Bind(wx.EVT_ENTER_WINDOW, lambda event: self._set(hover=True))
        self.Bind(wx.EVT_LEAVE_WINDOW, lambda event: self._set(hover=False, down=False))
        self.Bind(wx.EVT_LEFT_DOWN, lambda event: self._set(down=True))
        self.Bind(wx.EVT_LEFT_DCLICK, lambda event: self._set(down=True))
        self.Bind(wx.EVT_LEFT_UP, self._released)

    def AcceptsFocusFromKeyboard(self):
        return False

    def GetBitmap(self):
        return self.bitmap

    def GetValue(self):
        return self.value

    def SetValue(self, value):
        self._set(value=bool(value))

    def Enable(self, enable=True):
        changed = super().Enable(enable)
        self.Refresh()
        return changed

    def _set(self, **state):
        if any(getattr(self, name) != value for name, value in state.items()):
            for name, value in state.items():
                setattr(self, name, value)
            self.Refresh()

    def _released(self, event):
        pressed = self.down
        self._set(down=False)
        if pressed and self.IsEnabled():
            self.press()

    def press(self):
        """Activate the button as a click does."""
        if self.toggle:
            self._set(value=not self.value)
        command = wx.CommandEvent(wx.wxEVT_BUTTON, self.GetId())
        command.SetEventObject(self)
        self.GetEventHandler().ProcessEvent(command)

    def shade(self):
        """How strongly the square behind the icon is tinted, 0 to 1."""
        if not self.IsEnabled():
            return 0
        if self.down or self.value:
            return .38
        return .18 if self.hover else 0

    def _paint(self, event):
        dc = wx.AutoBufferedPaintDC(self)
        palette = ui_palette()
        base = self.GetParent().GetBackgroundColour()
        dc.SetBackground(wx.Brush(base))
        dc.Clear()
        shade = self.shade()
        width, height = self.GetClientSize()
        if shade and width > 2 and height > 2:
            dc.SetPen(wx.Pen(_mix_colour(base, palette.highlight.Get()[:3], shade + .2)))
            dc.SetBrush(wx.Brush(_mix_colour(base, palette.highlight.Get()[:3], shade)))
            dc.DrawRoundedRectangle(0, 0, width, height, 3)
        bitmap = self.bitmap if self.IsEnabled() else self.disabled
        dc.DrawBitmap(bitmap, self.PAD, self.PAD, True)
        self._decorate(dc, width, height)

    def _decorate(self, dc, width, height):
        """Draw anything a subclass adds over the icon."""


class UnitButton(ToolButton):
    """The units button of KiCad's PCB Editor toolbar.

    It shows the unit in use with a corner mark. A click steps to the next
    unit; holding the button opens all of them to pick from.
    """
    UNITS = ('mm', 'in', 'mil')
    NAMES = {'mm': 'Millimeters', 'in': 'Inches', 'mil': 'Mils'}
    ICONS = {'mm': 'unit_mm', 'in': 'unit_inch', 'mil': 'unit_mil'}
    HOLD_MS = 500
    MARK = 7

    def __init__(self, parent, bitmaps, unit, on_change):
        super().__init__(parent, bitmaps[unit])
        self.bitmaps, self.unit, self.on_change = bitmaps, unit, on_change
        self.palette = None
        self.items = {}
        self._hold = wx.Timer(self)
        self.Bind(wx.EVT_TIMER, self._held, self._hold)
        self.Bind(wx.EVT_LEFT_DOWN, self._pressed)
        self.Bind(wx.EVT_LEFT_DCLICK, self._pressed)
        self.Bind(wx.EVT_LEFT_UP, self._let_go)
        self.Bind(wx.EVT_LEAVE_WINDOW, self._left)
        self.Bind(wx.EVT_WINDOW_DESTROY, lambda event: (self._hold.Stop(), event.Skip()))

    def set_unit(self, unit):
        self.unit, self.bitmap = unit, self.bitmaps[unit]
        self.disabled = self.bitmap.ConvertToDisabled()
        self.Refresh()

    def press(self):
        """A click steps to the next unit, as in the PCB Editor."""
        self.on_change(self.UNITS[(self.UNITS.index(self.unit) + 1) % len(self.UNITS)])

    def _pressed(self, event):
        self._set(down=True)
        if self.IsEnabled():
            self._hold.StartOnce(self.HOLD_MS)

    def _let_go(self, event):
        self._hold.Stop()
        self._released(event)

    def _left(self, event):
        self._hold.Stop()
        self._set(hover=False, down=False)

    def _held(self, event):
        if self.down:
            self._set(down=False)
            self.open_palette()

    def open_palette(self):
        """Show every unit under the button; it stays until one is picked or it is dismissed."""
        palette = wx.PopupTransientWindow(self, wx.BORDER_SIMPLE)
        palette.SetBackgroundColour(ui_palette().window)
        sizer = wx.BoxSizer(wx.VERTICAL)
        self.items = {}
        for unit in self.UNITS:
            item = ToolButton(palette, self.bitmaps[unit])
            item.SetValue(unit == self.unit)
            item.SetToolTip(self.NAMES[unit])
            item.Bind(wx.EVT_BUTTON, lambda event, value=unit: self._picked(value))
            sizer.Add(item, 0, wx.ALL, 3)
            self.items[unit] = item
        palette.SetSizerAndFit(sizer)
        palette.Position(self.ClientToScreen((0, 0)), (0, self.GetSize().height))
        self.palette = palette
        palette.Popup()

    def _picked(self, unit):
        palette, self.palette = self.palette, None
        if palette:
            palette.Dismiss()
            wx.CallAfter(palette.Destroy)
        self.on_change(unit)

    def _decorate(self, dc, width, height):
        colour = ui_palette().text if self.IsEnabled() else ui_palette().muted
        dc.SetPen(wx.Pen(colour))
        dc.SetBrush(wx.Brush(colour))
        dc.DrawPolygon([(width - 1, height - 1 - self.MARK), (width - 1, height - 1),
                        (width - 1 - self.MARK, height - 1)])


class Toolbar(wx.Panel):
    """Group KiCad actions and custom controls on the Workflow toolbar."""
    def __init__(self, parent):
        super().__init__(parent)
        self.SetSizer(wx.BoxSizer(wx.HORIZONTAL))

    def action(self, bitmap, tip, on_click, *, toggle=False, gap=2):
        control = ToolButton(self, bitmap, toggle=toggle)
        control.SetToolTip(tip)
        control.Bind(wx.EVT_BUTTON, on_click)
        self.GetSizer().Add(control, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, gap)
        return control

    def separator(self):
        line = wx.StaticLine(self, style=wx.LI_VERTICAL, size=(-1, 24))
        self.GetSizer().Add(line, 0, wx.ALIGN_CENTER_VERTICAL | wx.LEFT | wx.RIGHT, 8)


class SteppedDialog(wx.Dialog):
    DEFAULT_SIZE = (1280, 800)

    def build_shell(self, toolbar, steps, groups, first_description, on_step,
                    on_finding, *, messages=None, messages_height=170, identity=None,
                    guidance_sizes=()):
        """Create the navigation and empty scrollable pages in step order."""
        outer = wx.BoxSizer(wx.VERTICAL)
        outer.Add(toolbar, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.TOP, 8)

        body = wx.BoxSizer(wx.HORIZONTAL)
        navigation = wx.Panel(self)
        navigation_sizer = wx.BoxSizer(wx.VERTICAL)
        self.step_list = StepList(navigation, steps, groups)
        step_width, step_height = self.step_list.best_size()
        step_width = max(236, step_width)
        self.step_list.SetMinSize((step_width, step_height))
        self.step_list.SetMaxSize((step_width, step_height))
        self.step_list.SetSelection(0)
        self.step_list.Bind(wx.EVT_LISTBOX, on_step)
        if identity is not None:
            navigation_sizer.Add(identity(navigation), 0, wx.EXPAND | wx.BOTTOM, 10)
        navigation_sizer.Add(self.step_list, 0)
        self.about_box = wx.Panel(navigation, style=wx.BORDER_SIMPLE)
        about_sizer = wx.BoxSizer(wx.VERTICAL)
        self.about_title = wx.StaticText(self.about_box, label=steps[0])
        about_font = self.about_title.GetFont()
        about_font.SetWeight(wx.FONTWEIGHT_BOLD)
        self.about_title.SetFont(about_font)
        about_sizer.Add(self.about_title, 0, wx.LEFT | wx.RIGHT | wx.TOP, 10)
        self.about_text = wx.StaticText(self.about_box, label=first_description)
        about_sizer.Add(self.about_text, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.TOP, 10)
        self.checklist = ChecklistView(self.about_box, on_select=on_finding)
        self.spotlight = Spotlight(self)
        about_sizer.Add(self.checklist, 0, wx.EXPAND | wx.ALL, 10)
        self.about_box.SetSizer(about_sizer)
        self.about_box.SetMinSize((step_width, -1))
        self.about_box.SetMaxSize((step_width, -1))
        self._guidance_sizes = tuple(guidance_sizes)
        navigation_sizer.Add(self.about_box, 0 if self._guidance_sizes else 1,
                             wx.EXPAND | wx.TOP, 10)
        navigation.SetSizer(navigation_sizer)
        body.Add(navigation, 0, wx.EXPAND | wx.ALL, 10)

        self.book = wx.Simplebook(self, style=wx.BORDER_SIMPLE)
        self.page_hosts = []
        self.pages = []
        for title in steps:
            host = wx.Panel(self.book)
            host.SetSizer(wx.BoxSizer(wx.VERTICAL))
            panel = wx.ScrolledWindow(host)
            panel.SetScrollRate(8, 8)
            panel.SetSizer(wx.BoxSizer(wx.VERTICAL))
            host.GetSizer().Add(panel, 1, wx.EXPAND)
            self.book.AddPage(host, title)
            self.page_hosts.append(host)
            self.pages.append(panel)
        body.Add(self.book, 1, wx.EXPAND | wx.TOP | wx.RIGHT | wx.BOTTOM, 10)
        outer.Add(body, 1, wx.EXPAND)

        if messages is not None:
            messages.SetMinSize((-1, messages_height))
            messages.Hide()
            outer.Add(messages, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 10)
        self.SetSizer(outer)
        display_index = wx.Display.GetFromPoint(wx.GetMousePosition())
        if display_index == wx.NOT_FOUND:
            display_index = 0
        display_area = wx.Display(display_index).GetClientArea()
        width = min(self.DEFAULT_SIZE[0], int(display_area.width * .95))
        height = min(self.DEFAULT_SIZE[1], int(display_area.height * .92))
        self.SetMinSize((min(980, width), min(640, height)))
        self.SetSize((width, height))
        self.CentreOnScreen()
        if self._guidance_sizes:
            self._base_min = self.GetMinSize()
            self.about_box.Bind(wx.EVT_SIZE, self._guidance_metrics_changed)
            self.Bind(wx.EVT_DPI_CHANGED, self._guidance_metrics_changed)
            self.Bind(wx.EVT_SYS_COLOUR_CHANGED, self._guidance_metrics_changed)

    def measure_guidance(self, description, line_count, width):
        """Wrap the description as displayed and measure the complete bordered box."""
        from wx.lib.wordwrap import wordwrap
        dc = wx.ClientDC(self.about_text)
        dc.SetFont(self.about_text.GetFont())
        text = '\n'.join(line.rstrip() for line in wordwrap(description, width, dc).split('\n'))
        text_height = dc.GetMultiLineTextExtent(text)[1] + 4
        # The three sizer items carry top, top, and all-side padding.
        title, body, checks = self.about_box.GetSizer().GetChildren()
        padding = title.GetBorder() + body.GetBorder() + 2 * checks.GetBorder()
        height = (self.about_title.GetBestSize().height + text_height + padding +
                  self.checklist.row_height() * max(1, line_count))
        return text, text_height, self.about_box.ClientToWindowSize((0, height)).height

    def _guidance_metrics_changed(self, event):
        event.Skip()
        if isinstance(event, wx.SizeEvent):
            width = event.GetSize().width
            if getattr(self, '_last_rail_width', None) == width:
                return
            self._last_rail_width = width
        if hasattr(self, '_current_guidance'):
            wx.CallAfter(self.refresh_guidance_layout)

    def refresh_guidance_layout(self):
        if self and not self.IsBeingDeleted():
            self.describe_step(*self._current_guidance)

    def theme_navigation(self, palette):
        self.step_list.apply_theme()
        self.about_box.SetBackgroundColour(palette.info)
        for control in (self.about_title, self.about_text):
            control.SetBackgroundColour(palette.info)
            control.SetForegroundColour(palette.text)
        self.checklist.Refresh()

    def describe_step(self, current, description):
        if self.about_title.GetLabel() != current:
            self.about_title.SetLabel(current)
        width = max(120, self.about_box.GetClientSize().width - 22)
        self._current_guidance = (current, description)
        metrics = (width, self.about_title.GetBestSize().height, self.about_text.GetFont().GetNativeFontInfoDesc(),
                   self.GetDPI().height, self.checklist.row_height())
        if self._guidance_sizes and getattr(self, '_guidance_metrics', None) != metrics:
            self._guidance_metrics = metrics
            box_height = max(self.measure_guidance(desc, rows, width)[2]
                             for desc, rows in self._guidance_sizes)
            self.about_box.SetMinSize((self.about_box.GetMinSize().width, box_height))
            self.about_box.GetParent().Layout()
        if getattr(self, '_about_wrapped', None) != (current, description, metrics):
            self._about_wrapped = (current, description, metrics)
            text, height, _ = self.measure_guidance(description, len(self.checklist.lines), width)
            self.about_text.SetLabel(text)
            self.about_text.SetMinSize((-1, height))
        self.about_box.Layout()
        if self._guidance_sizes:
            rail = self.about_box.GetParent().GetSizer().CalcMin().height
            toolbar, body, *accessories = self.GetSizer().GetChildren()
            needed = toolbar.CalcMin().height + rail + 2 * body.GetSizer().GetItem(0).GetBorder()
            for item in accessories:
                if item.IsShown():
                    needed += item.CalcMin().height
            minimum = max(self._base_min.height, self.ClientToWindowSize((0, needed)).height)
            if self.GetMinSize().height != minimum:
                self.SetMinSize((self._base_min.width, minimum))
                if self.GetSize().height < minimum:
                    self.SetSize((self.GetSize().width, minimum))
