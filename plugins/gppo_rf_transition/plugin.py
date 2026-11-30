"""Native wx librarian authoring UI, independent of project Workflow."""

from copy import deepcopy
import hashlib
import json
import math
from pathlib import Path

import pcbnew
import wx
import wx.adv

from .model import (RFError, RFExistsError, capability_report, copper_layers, default_recipe,
                    load_artifact, make_artifact, review_recipe, save_artifact)
from .native import PinoutError, read_base_part


class GeometryPreview(wx.Panel):
    def __init__(self, parent):
        super().__init__(parent, size=(460, 360))
        self.payload = None
        self.layer = 3
        self.SetMinSize((320, 260))
        self.Bind(wx.EVT_PAINT, self.paint)

    def paint(self, event):
        dc = wx.PaintDC(self)
        dc.SetBackground(wx.Brush(wx.Colour(250, 250, 250)))
        dc.Clear()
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
        dc.SetTextForeground(wx.Colour(30, 30, 30))
        dc.DrawText(f"L{self.layer} · clock {self.payload.get('default_clock_deg', 0):g}° · mm", 10, 10)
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


class RFDesignerDialog(wx.Dialog):
    """Edit a complete declarative recipe and save it by name to a library."""

    def __init__(self, parent=None):
        super().__init__(parent, title="GPPO RF Transition Designer — Librarian", size=(1180, 820),
                         style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        self.recipe = default_recipe()
        self.validated = None
        self.base_path = None
        self.source_finding = None
        self.finding_control = None
        root = wx.BoxSizer(wx.VERTICAL)
        self.SetSizer(root)
        root.Add(wx.StaticText(self, label="Author reusable RF artifacts from approved central parts. Source footprints stay read-only."), 0, wx.ALL, 10)
        tools = wx.BoxSizer(wx.HORIZONTAL)
        open_button = wx.Button(self, label="Open transition…")
        open_button.Bind(wx.EVT_BUTTON, self.open_artifact)
        tools.Add(open_button, 0, wx.RIGHT, 6)
        self.source_button = wx.Button(self, label="Select approved GPPO…")
        self.source_button.Bind(wx.EVT_BUTTON, self.select_part)
        tools.Add(self.source_button, 0, wx.RIGHT, 6)
        # The name identifies the transition and names its library file.
        # A new name on a loaded transition saves a duplicate.
        tools.Add(wx.StaticText(self, label="Name"), 0, wx.ALIGN_CENTER_VERTICAL | wx.LEFT | wx.RIGHT, 6)
        self.name = wx.TextCtrl(self, value="", size=(260, -1))
        self.name.Bind(wx.EVT_TEXT, self.invalidate)
        tools.Add(self.name, 0, wx.ALIGN_CENTER_VERTICAL)
        tools.Add(wx.StaticText(self, label="Mounting side"), 0, wx.ALIGN_CENTER_VERTICAL | wx.LEFT | wx.RIGHT, 8)
        self.mount_side = wx.Choice(self, choices=["Front", "Back"])
        self.mount_side.SetSelection(0)
        self.mount_side.Bind(wx.EVT_CHOICE, self.inspect_source)
        tools.Add(self.mount_side, 0, wx.ALIGN_CENTER_VERTICAL)
        root.Add(tools, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 10)
        source_status = wx.Panel(self)
        source_status.SetBackgroundColour(wx.Colour(225, 239, 252))
        status = wx.BoxSizer(wx.HORIZONTAL)
        self.source_icon = wx.StaticText(source_status, label="•", size=(18, -1))
        self.source_status = wx.StaticText(source_status, style=wx.ST_ELLIPSIZE_END)
        self.source_status.SetForegroundColour(wx.Colour(29, 68, 106))
        self.finding_link = wx.adv.HyperlinkCtrl(source_status, label="Review finding", url="")
        self.finding_link.SetNormalColour(wx.Colour(22, 75, 140))
        self.finding_link.SetVisitedColour(wx.Colour(22, 75, 140))
        self.finding_link.Bind(wx.adv.EVT_HYPERLINK, self.open_source_finding)
        self.source_status.Bind(wx.EVT_LEFT_UP, self.open_source_finding)
        self.source_icon.Bind(wx.EVT_LEFT_UP, self.open_source_finding)
        for control, proportion in ((self.source_icon, 0), (self.source_status, 1), (self.finding_link, 0)):
            status.Add(control, proportion, wx.ALIGN_CENTER_VERTICAL | wx.ALL, 5)
        source_status.SetSizer(status)
        root.Add(source_status, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 10)
        splitter = wx.BoxSizer(wx.HORIZONTAL)
        self.pages = wx.Notebook(self)
        settings = wx.Panel(self.pages)
        left = wx.BoxSizer(wx.VERTICAL)
        left.Add(wx.StaticText(settings, label="Parameters (JSON, millimetres, local +X exit, +Y up, angles CCW)"),
                 0, wx.ALL, 5)
        self.editor = wx.TextCtrl(settings, value=json.dumps(self.recipe["parameters"], indent=2),
                                  style=wx.TE_MULTILINE | wx.TE_DONTWRAP)
        self.editor.SetFont(wx.Font(wx.FontInfo(10).Family(wx.FONTFAMILY_TELETYPE)))
        self.editor.Bind(wx.EVT_TEXT, self.invalidate)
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
        actions = wx.BoxSizer(wx.HORIZONTAL)
        validate = wx.Button(self, label="Validate / Preview")
        validate.Bind(wx.EVT_BUTTON, self.validate)
        actions.Add(validate, 0, wx.RIGHT, 6)
        self.save = wx.Button(self, label="Save…")
        self.save.Bind(wx.EVT_BUTTON, self.save_transition)
        self.save.Enable(False)
        actions.Add(self.save, 0, wx.RIGHT, 6)
        close = wx.Button(self, wx.ID_CLOSE, "Close")
        close.Bind(wx.EVT_BUTTON, lambda event: self.EndModal(wx.ID_CLOSE))
        actions.AddStretchSpacer()
        actions.Add(close)
        root.Add(actions, 0, wx.EXPAND | wx.ALL, 10)
        self.show_source_status()
        self.show_capabilities()
        self.CentreOnParent()

    def show_capabilities(self):
        self.report.SetValue(json.dumps(capability_report(pcbnew.Version()), indent=2))

    def error(self, error):
        self.save.Enable(False)
        self.validated = None
        self.report.SetValue(f"BLOCKED\n{error}\n\n" + json.dumps(capability_report(pcbnew.Version()), indent=2))

    def invalidate(self, event=None):
        self.validated = None
        if hasattr(self, "save"):
            self.save.Enable(False)
        if hasattr(self, "preview"):
            self.preview.payload = None
            self.preview.Refresh()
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
        self.editor.SetValue(json.dumps(self.recipe["parameters"], indent=2))
        self.show_source_status()

    def show_source_status(self):
        part = self.recipe["dependencies"]["base_part"]
        source = self.base_path.name if self.base_path else (part or {}).get("part_id")
        if self.source_finding:
            label = f"{source} — {self.source_finding}"
            icon, color = "✕", wx.Colour(178, 28, 45)
        elif part:
            label = f"{source} — Connector checked"
            icon, color = "✓", wx.Colour(32, 105, 67)
        else:
            label = "Select an approved connector footprint"
            icon, color = "•", wx.Colour(29, 68, 106)
        self.source_icon.SetLabel(icon)
        self.source_icon.SetForegroundColour(color)
        self.source_status.SetLabel(label)
        self.source_status.SetToolTip(label)
        self.finding_link.Show(self.source_finding is not None)
        self.Layout()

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
        self.invalidate()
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
            self.error(error)
        finally:
            self.show_source_status()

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
        self.editor.SetValue(json.dumps(edited, indent=2))

    def open_artifact(self, event):
        with wx.FileDialog(self, "Open transition", wildcard="RF transition (*.gppo-rf.json)|*.gppo-rf.json|JSON (*.json)|*.json",
                           style=wx.FD_OPEN | wx.FD_FILE_MUST_EXIST) as dialog:
            if dialog.ShowModal() != wx.ID_OK:
                return
            try:
                artifact = load_artifact(dialog.GetPath(), reopen=True)
                self.name.SetValue(artifact["name"])
                self.set_recipe(artifact["recipe"])
                self.validate(None)
            except (RFError, OSError, ValueError) as error:
                self.error(error)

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

    def validate(self, event):
        try:
            if not capability_report(pcbnew.Version())["supported"]:
                raise RFError("unsupported KiCad runtime")
            if self.source_finding:
                raise RFError(self.source_finding)
            params = json.loads(self.editor.GetValue())
            recipe = {**self.recipe, "parameters": params}
            review = review_recipe(recipe)
            payload, warnings = review["payload"], review["warnings"]
            candidate = make_artifact(recipe, self.name.GetValue().strip())
            self.set_layers(params)
            self.preview.layer = self.layer.GetSelection() + 1
            self.preview.payload = payload
            self.preview.Refresh()
            self.validated = (self.editor.GetValue(), self.name.GetValue(), candidate)
            self.save.Enable(True)
            findings = "".join(f"WARNING · {warning['message']}\n" for warning in warnings)
            self.report.SetValue(f"VALIDATED · {len(payload['objects'])} board objects · {len(warnings)} warnings\n" + findings +
                                 "Every via is copper plated shut. The exit trace ends at the handoff.\nPublication preserves source footprints.\n\n" +
                                 json.dumps(capability_report(pcbnew.Version()), indent=2))
        except (RFError, ValueError, KeyError, TypeError) as error:
            self.error(error)

    def save_transition(self, event):
        if not self.validated or self.validated[:2] != (self.editor.GetValue(), self.name.GetValue()):
            return self.error("preview is stale; validate the current recipe and name")
        with wx.DirDialog(self, "Save to an RF transition library directory") as dialog:
            if dialog.ShowModal() != wx.ID_OK:
                return
            try:
                artifact = self.validated[2]
                if self.base_path:
                    expected = artifact["recipe"]["dependencies"]["base_part"]["sha256"]
                    if hashlib.sha256(self.base_path.read_bytes()).hexdigest() != expected:
                        raise RFError("approved base source changed; select and validate again")
                try:
                    path = save_artifact(dialog.GetPath(), artifact)
                except RFExistsError:
                    if wx.MessageBox(f"A transition named {artifact['name']} is already saved there "
                                     "with different content. Replace it?", "Replace transition",
                                     wx.YES_NO | wx.NO_DEFAULT | wx.ICON_QUESTION, self) != wx.YES:
                        return
                    path = save_artifact(dialog.GetPath(), artifact, overwrite=True)
                self.report.SetValue(f"Saved {path}\n\nSource part unchanged. Native geometry needs downstream project validation.")
            except (RFError, OSError, ValueError) as error:
                self.error(error)


class GPPORFTransitionDesignerPlugin(pcbnew.ActionPlugin):
    def defaults(self):
        self.name = "GPPO RF Transition Designer"
        self.category = "Library authoring"
        self.description = "Author and save GPPO RF transition recipes and board geometry"
        self.show_toolbar_button = False

    def Run(self):
        parent = next((window for window in wx.GetTopLevelWindows() if 'PCB Editor' in window.GetTitle()), None)
        dialog = RFDesignerDialog(parent)
        try:
            dialog.ShowModal()
        finally:
            dialog.Destroy()
