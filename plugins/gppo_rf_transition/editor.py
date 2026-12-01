"""The JSON recipe editor and native geometry preview."""

from copy import deepcopy
import json
import math

import pcbnew
import wx

from .kicad_ui.appearance import ui_palette
from .model import MIL_MM, capability_report, copper_layers, default_recipe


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
        root = wx.BoxSizer(wx.VERTICAL)
        self.SetSizer(root)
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
        root.Add(splitter, 1, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.TOP, 10)
        validate = wx.Button(self, label="Validate / Preview")
        validate.Bind(wx.EVT_BUTTON, on_validate)
        root.Add(validate, 0, wx.ALL, 10)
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
        self.editor.ChangeValue(json.dumps(self.recipe["parameters"], indent=2))
        self.preview.payload = None
        self.preview.Refresh()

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
