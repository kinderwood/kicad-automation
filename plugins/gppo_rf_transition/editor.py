"""The JSON recipe editor and native geometry preview."""

from copy import deepcopy
import json
import math
from pathlib import Path

import pcbnew
import wx
import wx.adv

from .kicad_ui.appearance import ui_palette
from .kicad_ui.status import DONE, MISSING, OPTIONAL
from .model import MIL_MM, RFError, capability_report, copper_layers, default_recipe
from .native import PinoutError, read_base_part


class GeometryPreview(wx.Panel):
    def __init__(self, parent):
        super().__init__(parent, size=(460, 360))
        self.payload = None
        self.layer = 3
        self.unit = "mil"
        self.SetMinSize((320, 260))
        self.Bind(wx.EVT_PAINT, self.paint)

    def paint(self, event):
        dc = wx.PaintDC(self)
        palette = ui_palette()
        dc.SetBackground(wx.Brush(palette.window))
        dc.Clear()
        dc.SetTextForeground(palette.text)
        if not self.payload:
            dc.DrawText("Validate a recipe to preview native geometry", 10, 12)
            return
        objects = self.payload["objects"]
        points = [o["at"] for o in objects if "at" in o] + [self.payload["anchors"]["handoff"]]
        extent = max([3.0] + [max(abs(v) for v in p) + 1 for p in points])
        width, height = self.GetClientSize()
        scale = min(width, height) / (2 * extent + 1)
        radians = math.radians(self.payload.get("default_clock_deg", 0))
        cosine, sine = math.cos(radians), math.sin(radians)
        def xy(point):
            x, y = point
            return wx.Point(round(width / 2 + (x * cosine - y * sine) * scale),
                            round(height / 2 - (x * sine + y * cosine) * scale))
        unit_mm = {"mil": MIL_MM, "mm": 1, "in": 25.4}
        handoff = math.hypot(*self.payload["anchors"]["handoff"]) / unit_mm[self.unit]
        dc.DrawText(f"L{self.layer} · clock {self.payload.get('default_clock_deg', 0):g}°"
                    f" · handoff {handoff:.5g} {self.unit}", 10, 10)
        # Keepouts first, followed by copper and drilled vias.
        for obj in sorted(objects, key=lambda item: item["type"] != "keepout"):
            if obj["type"] == "track":
                if self.layer == obj["layer"]:
                    dc.SetPen(wx.Pen(wx.Colour(185, 55, 55), max(1, round(obj["width"] * scale))))
                    dc.DrawLine(xy(obj["start"]), xy(obj["end"]))
            elif obj["type"] == "keepout":
                if self.layer not in obj["layers"]:
                    continue
                dc.SetPen(wx.Pen(wx.Colour(180, 135, 40), 1))
                dc.SetBrush(wx.Brush(wx.Colour(255, 239, 190), wx.BRUSHSTYLE_CROSSDIAG_HATCH))
                dc.DrawPolygon([xy(p) for p in obj["points"]])
            else:
                if obj["type"] == "copper" and self.layer != obj["layer"]:
                    continue
                if obj["type"] == "via" and not obj["layers"][0] <= self.layer <= obj["layers"][1]:
                    continue
                color = wx.Colour(185, 55, 55) if obj["net"] == "signal" else wx.Colour(40, 130, 95)
                dc.SetPen(wx.Pen(color, 1))
                dc.SetBrush(wx.Brush(color))
                dc.DrawCircle(xy(obj["at"]), max(1, round(obj["diameter"] * scale / 2)))
        dc.SetPen(wx.Pen(wx.Colour(40, 70, 155), 2))
        dc.DrawLine(xy([0, 0]), xy([extent * 0.85, 0]))
        dc.DrawLine(xy([extent * 0.85, 0]), xy([extent * 0.72, 0.15]))
        dc.DrawLine(xy([extent * 0.85, 0]), xy([extent * 0.72, -0.15]))


class RFRecipeEditor(wx.Panel):
    """Continue editing the recipe while the dedicated authoring steps are developed."""

    def __init__(self, parent, on_edit, on_validate):
        super().__init__(parent)
        self.on_edit = on_edit
        self.recipe = default_recipe()
        self.base_path = None
        self.source_finding = None
        self.finding_control = None
        root = wx.BoxSizer(wx.VERTICAL)
        self.SetSizer(root)
        tools = wx.BoxSizer(wx.HORIZONTAL)
        self.source_button = wx.Button(self, label="Select approved GPPO…")
        self.source_button.Bind(wx.EVT_BUTTON, self.select_part)
        tools.Add(self.source_button, 0, wx.RIGHT, 6)
        tools.Add(wx.StaticText(self, label="Mounting side"), 0, wx.ALIGN_CENTER_VERTICAL | wx.LEFT | wx.RIGHT, 8)
        self.mount_side = wx.Choice(self, choices=["Front", "Back"])
        self.mount_side.SetSelection(0)
        self.mount_side.Bind(wx.EVT_CHOICE, self.inspect_source)
        tools.Add(self.mount_side, 0, wx.ALIGN_CENTER_VERTICAL)
        root.Add(tools, 0, wx.ALL, 10)
        self.source_panel = source_status = wx.Panel(self)
        status = wx.BoxSizer(wx.HORIZONTAL)
        self.source_icon = wx.StaticText(source_status, label="•", size=(18, -1))
        self.source_status = wx.StaticText(source_status, style=wx.ST_ELLIPSIZE_END)
        self.finding_link = wx.adv.HyperlinkCtrl(source_status, label="Review finding", url="")
        self.finding_link.Bind(wx.adv.EVT_HYPERLINK, self.open_source_finding)
        self.source_status.Bind(wx.EVT_LEFT_UP, self.open_source_finding)
        self.source_icon.Bind(wx.EVT_LEFT_UP, self.open_source_finding)
        for control, proportion in ((self.source_icon, 0), (self.source_status, 1), (self.finding_link, 0)):
            status.Add(control, proportion, wx.ALIGN_CENTER_VERTICAL | wx.ALL, 5)
        source_status.SetSizer(status)
        root.Add(source_status, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 10)
        splitter = wx.BoxSizer(wx.HORIZONTAL)
        self.pages = wx.Notebook(self, size=self.FromDIP((300, 200)))
        settings = wx.Panel(self.pages)
        left = wx.BoxSizer(wx.VERTICAL)
        left.Add(wx.StaticText(settings, label="Parameters (JSON, millimetres, local +X exit, +Y up, angles CCW)"),
                 0, wx.ALL, 5)
        self.editor = wx.TextCtrl(settings, value=json.dumps(self.recipe["parameters"], indent=2),
                                  style=wx.TE_MULTILINE | wx.TE_DONTWRAP)
        self.editor.SetFont(wx.Font(wx.FontInfo(10).Family(wx.FONTFAMILY_TELETYPE)))
        self.editor.Bind(wx.EVT_TEXT, self.changed)
        left.Add(self.editor, 1, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 5)
        settings.SetSizer(left)
        self.pages.AddPage(settings, "Recipe")
        pinout = wx.Panel(self.pages)
        pins = wx.FlexGridSizer(2, 2, 8, 8)
        pins.AddGrowableCol(1)
        self.signal_pin = wx.TextCtrl(pinout, value="1")
        self.ground_pin = wx.TextCtrl(pinout, value="2")
        for label, control in (("Signal pad", self.signal_pin), ("Ground pad", self.ground_pin)):
            pins.Add(wx.StaticText(pinout, label=label), 0, wx.ALIGN_CENTER_VERTICAL)
            pins.Add(control, 1, wx.EXPAND)
            control.Bind(wx.EVT_TEXT, self.inspect_source)
        pinout_layout = wx.BoxSizer(wx.VERTICAL)
        pinout_layout.Add(pins, 0, wx.EXPAND | wx.ALL, 10)
        pinout.SetSizer(pinout_layout)
        self.pinout_page = self.pages.GetPageCount()
        self.pages.AddPage(pinout, "Pinout")
        splitter.Add(self.pages, 3, wx.EXPAND | wx.RIGHT, 10)
        right = wx.BoxSizer(wx.VERTICAL)
        self.layer = wx.Choice(self)
        self.set_layers(self.recipe["parameters"])
        self.layer.Bind(wx.EVT_CHOICE, self.change_layer)
        right.Add(self.layer, 0, wx.EXPAND | wx.BOTTOM, 5)
        self.preview = GeometryPreview(self)
        right.Add(self.preview, 1, wx.EXPAND)
        self.report = wx.TextCtrl(self, style=wx.TE_MULTILINE | wx.TE_READONLY)
        right.Add(self.report, 1, wx.EXPAND | wx.TOP, 8)
        splitter.Add(right, 2, wx.EXPAND)
        root.Add(splitter, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 10)
        validate = wx.Button(self, label="Validate / Preview")
        validate.Bind(wx.EVT_BUTTON, on_validate)
        root.Add(validate, 0, wx.ALL, 10)
        self.show_source_status()
        self.show_capabilities()

    def show_capabilities(self):
        self.report.SetValue(json.dumps(capability_report(pcbnew.Version()), indent=2))

    def show_error(self, error):
        self.report.SetValue(f"BLOCKED\n{error}\n\n" +
                             json.dumps(capability_report(pcbnew.Version()), indent=2))

    def changed(self, event=None):
        self.preview.payload = None
        self.preview.Refresh()
        self.on_edit()
        if event:
            event.Skip()

    def set_recipe(self, recipe):
        self.recipe = deepcopy(recipe)
        self.base_path = None
        self.source_finding = None
        self.finding_control = None
        part = recipe["dependencies"]["base_part"]
        self.signal_pin.ChangeValue(part["signal_pad"] if part else "1")
        self.ground_pin.ChangeValue(part["ground_pad"] if part else "2")
        self.mount_side.SetSelection(1 if part and part["side"] == "back" else 0)
        self.editor.ChangeValue(json.dumps(self.recipe["parameters"], indent=2))
        self.preview.payload = None
        self.preview.Refresh()
        self.show_source_status()

    def show_source_status(self):
        part = self.recipe["dependencies"]["base_part"]
        source = self.base_path.name if self.base_path else (part or {}).get("part_id")
        if self.source_finding:
            label = f"{source} — {self.source_finding}"
            icon, self.source_status_state = "✕", MISSING
        elif part:
            label = f"{source} — Connector checked"
            icon, self.source_status_state = "✓", DONE
        else:
            label = "Select an approved connector footprint"
            icon, self.source_status_state = "•", OPTIONAL
        self.source_icon.SetLabel(icon)
        self.source_status.SetLabel(label)
        self.source_status.SetToolTip(label)
        self.finding_link.Show(self.source_finding is not None)
        self.theme_source_status()
        self.Layout()

    def theme_source_status(self):
        palette = ui_palette()
        self.source_panel.SetBackgroundColour(palette.info)
        self.source_icon.SetForegroundColour(palette.status[self.source_status_state])
        self.source_status.SetForegroundColour(palette.text)
        self.finding_link.SetNormalColour(palette.accent)
        self.finding_link.SetVisitedColour(palette.accent)

    def open_source_finding(self, event):
        control = self.finding_control
        if control in (self.signal_pin, self.ground_pin):
            self.pages.SetSelection(self.pinout_page)
            control.SetFocus()
            control.SelectAll()
        elif control is not None:
            control.SetFocus()

    def set_source(self, path):
        self.base_path = Path(path)
        self.inspect_source()

    def inspect_source(self, event=None):
        self.preview.payload = None
        self.preview.Refresh()
        previous = self.recipe["dependencies"]["base_part"]
        side = "back" if self.mount_side.GetSelection() == 1 else "front"
        signal, ground = self.signal_pin.GetValue(), self.ground_pin.GetValue()
        self.source_finding = None
        self.finding_control = None
        try:
            if self.base_path:
                part = read_base_part(self.base_path, signal, ground, side, approved=True)
            elif previous is None:
                return
            elif (signal, ground) != (previous["signal_pad"], previous["ground_pad"]):
                raise RFError("Select the source footprint to check the edited pinout")
            else:
                part = {**previous, "side": side}
            if previous is None:
                self.apply_source_defaults(part)
            self.recipe["dependencies"]["base_part"] = part
            self.report.SetValue("Connector checked. Validate the recipe to preview geometry.")
        except (OSError, ValueError, RuntimeError) as error:
            self.source_finding = str(error)
            self.finding_control = self.source_button
            if isinstance(error, PinoutError):
                self.finding_control = self.signal_pin if error.role == "signal" else self.ground_pin
            self.show_error(error)
        finally:
            self.show_source_status()
            self.on_edit()

    def apply_source_defaults(self, part):
        initial = self.recipe["parameters"]
        defaults = default_recipe(part)["parameters"]
        try:
            edited = json.loads(self.editor.GetValue())
        except ValueError:
            return
        if not isinstance(edited, dict):
            return
        if edited.get("signal_via") == initial["signal_via"]:
            edited["signal_via"] = defaults["signal_via"]
        ring = edited.get("ground_ring")
        if isinstance(ring, dict) and ring.get("radius") == initial["ground_ring"]["radius"]:
            ring["radius"] = defaults["ground_ring"]["radius"]
        self.editor.ChangeValue(json.dumps(edited, indent=2))

    def select_part(self, event):
        with wx.FileDialog(self, "Select approved read-only GPPO", wildcard="KiCad footprint (*.kicad_mod)|*.kicad_mod",
                           style=wx.FD_OPEN | wx.FD_FILE_MUST_EXIST) as dialog:
            if dialog.ShowModal() != wx.ID_OK:
                return
            self.set_source(dialog.GetPath())

    def set_layers(self, params):
        self.layer.SetItems([f"L{layer}" for layer in copper_layers(params["copper_layer_count"])])
        self.layer.SetSelection(params["signal_layer"] - 1)

    def change_layer(self, event):
        self.preview.layer = self.layer.GetSelection() + 1
        self.preview.Refresh()

    def display_artifact(self, artifact, warnings):
        payload = artifact["payload"]
        self.set_layers(artifact["recipe"]["parameters"])
        self.preview.payload = payload
        self.change_layer(None)
        findings = "".join(f"WARNING · {warning['message']}\n" for warning in warnings)
        self.report.SetValue(
            f"VALIDATED · {len(payload['objects'])} board objects · {len(warnings)} warnings\n"
            + findings
            + "Every via is copper plated shut. The exit trace ends at the handoff.\n"
              "Publication preserves source footprints.\n\n"
            + json.dumps(capability_report(pcbnew.Version()), indent=2)
        )
