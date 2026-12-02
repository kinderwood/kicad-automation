"""Draw a physical copper layer from the current Transition geometry."""

import math
from typing import NamedTuple

import wx

from .model import MIL_MM


class _LayerColors(NamedTuple):
    copper: str
    ground_land: str
    ground_hole: str
    signal_hole: str
    annulus: str
    disc: str


# Preview palette in the Transition geometry Spec.
_TOP = _LayerColors("#c83434", "#f1cccc", "#5a1717", "#641a1a", "#d87171", "#d87171")
_BOTTOM = _LayerColors("#4d7fc4", "#d2dff0", "#233958", "#233958", "#82a5d6", "#82a5d6")
_INNER = (
    _LayerColors("#7fc87f", "#dff1df", "#395a39", "#406440", "#a8daa8", "#a8daa8"),
    _LayerColors("#ce7d2c", "#f3deca", "#5d3814", "#673f16", "#dea770", "#dea770"),
    _LayerColors("#4fcbcb", "#d3f2f2", "#245b5b", "#245b5b", "#76d6d6", "#76d6d6"),
    _LayerColors("#db628b", "#f6d8e2", "#632c3f", "#632c3f", "#e58bad", "#e58bad"),
)
_CANVAS = "#001023"
_DIMENSION = "#ffffff"
_UNITS = "#9fb3c8"
_BARREL = "#d9b13b"
_BORE = "#1b1b1b"
_PLATING_OVER_BORE = .08
_UNIT_MM = {"mil": MIL_MM, "mm": 1, "in": 25.4}


def _rectangle(graphics, color, x, y, width, height):
    graphics.SetBrush(wx.Brush(color))
    graphics.DrawRectangle(x, y, width, height)


def _circle(graphics, color, x, y, radius):
    if radius > 0:
        graphics.SetBrush(wx.Brush(color))
        graphics.DrawEllipse(x - radius, y - radius, 2 * radius, 2 * radius)


def _layer_colors(layer, count):
    if layer == 1:
        return _TOP
    if layer == count:
        return _BOTTOM
    return _INNER[(layer - 2) % len(_INNER)]


def _layer_objects(geometry, layer):
    return [obj for obj in geometry["objects"]
            if obj.get("layer") == layer or
            ("layers" in obj and obj["layers"][0] <= layer <= obj["layers"][-1])]


def _fit(width, height, geometry, vias):
    annulus = (geometry.get("part") or {}).get("ground_annulus", {})
    radius = max(geometry.get("ring_radius") or 0, 2 * MIL_MM)
    via_size = max((max(via["diameter"] or 0, via["drill"] or 0) for via in vias), default=0)
    lands = (max((row["base"] or 0) / 2, (row["tuned"] or 0) / 2,
                 (row["antipad"] or 0) / 2, (row["hole"] or 0) * (.5 + _PLATING_OVER_BORE))
             for row in geometry["layers"])
    extent = max(radius + via_size / 2, annulus.get("outer_diameter", 0) / 2,
                 (geometry.get("channel_width") or 0) / 2, *lands)
    return min(height * .433 / extent, width * .296 / extent,
               height * .292 / radius, width * .25 / radius)


def paint_plan(graphics, width, height, font, geometry, layer, dimensions, unit):
    graphics.SetPen(wx.TRANSPARENT_PEN)
    _rectangle(graphics, _CANVAS, 0, 0, width, height)
    if layer is None:
        return

    colors = _layer_colors(layer, len(geometry["layers"]))
    row = geometry["layers"][layer - 1]
    part = geometry.get("part") or {}
    pth = part.get("mount") == "PTH"
    objects = _layer_objects(geometry, layer)
    ground_vias = list({tuple(obj["at"]): obj for obj in objects
                        if obj["type"] == "via" and obj["net"] == "ground"}.values())
    disc = next((obj for obj in objects if obj.get("purpose") == "ground-disc"), None)
    annulus = part.get("ground_annulus") if layer == geometry.get("mount_layer") else None
    pad = max(row["base"] or 0, row["tuned"] or 0) if disc is None else 0
    hole = row["hole"] or 0
    antipad = row["antipad"] or 0
    exit_layer = layer == geometry.get("signal_layer")
    track = next((obj for obj in objects if obj["type"] == "track"), None)
    trace_width = track["width"] if track else 0
    has_corridor = any(obj.get("purpose") == "exit-corridor" for obj in objects)
    channel = geometry["channel_width"] if has_corridor else 0

    if not (annulus or disc or pad or hole or antipad or trace_width or channel or ground_vias):
        margin = max(4, min(width, height) * .0333)
        _rectangle(graphics, colors.copper, margin, margin, width - 2 * margin,
                   height - 2 * margin)
        graphics.SetFont(font, _DIMENSION)
        label = "No transition copper"
        text_width, text_height = graphics.GetTextExtent(label)
        graphics.DrawText(label, (width - text_width) / 2, (height - text_height) / 2)
        return

    scale = _fit(width, height, geometry, ground_vias)
    cx, cy = width / 2, height / 2
    margin_x, margin_y = width * .193, height * .0333
    flood_right = width if exit_layer else width - margin_y
    _rectangle(graphics, colors.copper, margin_x, margin_y, flood_right - margin_x,
               height - 2 * margin_y)
    _circle(graphics, _CANVAS, cx, cy, antipad / 2 * scale)
    if annulus is not None:
        path = graphics.CreatePath()
        path.AddCircle(cx, cy, annulus["outer_diameter"] / 2 * scale)
        path.AddCircle(cx, cy, annulus["inner_diameter"] / 2 * scale)
        graphics.SetBrush(wx.Brush(colors.annulus))
        graphics.DrawPath(path)
    if channel:
        _rectangle(graphics, _CANVAS, cx, cy - channel / 2 * scale, width - cx, channel * scale)
    if trace_width:
        _rectangle(graphics, colors.copper, cx, cy - trace_width / 2 * scale, width - cx,
                   trace_width * scale)
    if disc is not None:
        radius = disc["diameter"] / 2 * scale
        graphics.SetPen(wx.Pen(_DIMENSION, 1))
        _circle(graphics, colors.disc, cx, cy, radius)
        graphics.SetPen(wx.TRANSPARENT_PEN)
    _circle(graphics, colors.copper, cx, cy, pad / 2 * scale)
    if pth:
        _circle(graphics, _BARREL, cx, cy, hole * (.5 + _PLATING_OVER_BORE) * scale)
    _circle(graphics, _BORE if pth else colors.signal_hole, cx, cy, hole / 2 * scale)
    for via in ground_vias:
        x, y = via["at"]
        radius = (via["diameter"] or 0) / 2 * scale
        _circle(graphics, colors.ground_hole, cx + x * scale, cy - y * scale, radius)
        _circle(graphics, colors.ground_land, cx + x * scale, cy - y * scale,
                max(0, radius - min(1, radius / 4)))
    for via in ground_vias:
        x, y = via["at"]
        _circle(graphics, colors.ground_hole, cx + x * scale, cy - y * scale,
                (via["drill"] or 0) / 2 * scale)

    if dimensions:
        _dimensions(graphics, width, height, font, unit, scale, antipad, pad, hole,
                    trace_width, channel, geometry["gap"], ground_vias, geometry["ring_radius"])


def _dimensions(graphics, width, height, font, unit, scale, antipad, pad, hole,
                trace, channel, gap, ground_vias, ring_radius):
    cx, cy = width / 2, height / 2
    font.SetPixelSize((0, max(8, min(round(width / 25), round(height / 13)))))
    graphics.SetFont(font, _DIMENSION)
    line = wx.Pen(_DIMENSION, 1)

    def size(name, value, diameter=False):
        return f"{name}{' ⌀' if diameter else ''} {value / _UNIT_MM[unit]:.5g}"

    def label(text, y, target, right=False, dot=True):
        text_w, text_h = graphics.GetTextExtent(text)
        if right:
            x = min(width * .823, width - text_w - 4)
            anchor = x - 4, y
        else:
            x = max(4, width * .185 - text_w)
            anchor = x + text_w + 4, y
        graphics.SetPen(line)
        graphics.StrokeLine(*anchor, *target)
        graphics.SetPen(wx.TRANSPARENT_PEN)
        if dot:
            _circle(graphics, _DIMENSION, *target, 1.5)
        graphics.DrawText(text, x, y - text_h / 2)

    if antipad:
        dr = antipad / 2 * scale / math.sqrt(2)
        label(size("Antipad", antipad, True), height * .135, (cx - dr, cy - dr))
    if pad:
        dr = pad / 2 * scale / math.sqrt(2)
        label(size("Pad", pad, True), height * .135, (cx + dr, cy - dr), right=True)
    if hole:
        label(size("Hole", hole, True), height * .224, (cx + 2, cy - 2), right=True)
    if ground_vias and ring_radius:
        label(size("Ring", 2 * ring_radius, True), cy, (width * .221, cy), dot=False)
        graphics.SetPen(line)
        dr = ring_radius * scale
        x = width * .221
        graphics.StrokeLine(x, cy - dr, x, cy + dr)
        graphics.StrokeLine(x - 4, cy - dr, cx, cy - dr)
        graphics.StrokeLine(x - 4, cy + dr, cx, cy + dr)
        graphics.SetPen(wx.TRANSPARENT_PEN)

        via = min(ground_vias,
                  key=lambda obj: math.hypot(obj["at"][0] / ring_radius + .5,
                                             obj["at"][1] / ring_radius + .866))
        x, y = via["at"]
        px, py = cx + x * scale, cy - y * scale
        if via["diameter"]:
            dr = via["diameter"] / 2 * scale / math.sqrt(2)
            label(size("Via pad", via["diameter"], True), height * .79, (px - dr, py - dr))
        if via["drill"]:
            label(size("Via hole", via["drill"], True), height * .88, (px, py))

    if channel:
        x = width * .728
        dr = channel / 2 * scale
        graphics.SetPen(line)
        graphics.StrokeLine(x, cy - dr, x, cy + dr)
        for y in (cy - dr, cy + dr):
            graphics.StrokeLine(x - 4, y, x + 4, y)
        label(size("Channel", channel), height * .4, (x, cy - dr), right=True, dot=False)
    if trace:
        label(size("Trace", trace), cy, (width * .658, cy), right=True)
    if channel and gap is not None:
        label(size("Gap", gap), height * .60, (width * .632, cy + (trace + gap) / 2 * scale),
              right=True)

    graphics.SetFont(font, _UNITS)
    units = f"Units: {unit}"
    unit_w, unit_h = graphics.GetTextExtent(units)
    graphics.DrawText(units, min(width * .823, width - unit_w - 4), height * .969 - unit_h)
