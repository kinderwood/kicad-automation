"""Draw the longitudinal cut with interchangeable flat and material finishes."""

import wx


_FLAT = {
    "canvas": "#ffffff",
    "bore": "#ffffff",
    "dielectric": "#efead6",
    "clearance": "#ffffff",
    "insulator": "#e9ebee",
    "pin": "#8e959e",
    "shell": "#c5cad1",
    "disc_outline": "#1f1f1f",
    "ground_pad": "#936d36",
    "ground_plane": "#d2ab68",
    "ground_barrel": "#b1833d",
    "ground_land": "#825a29",
    "label": "#1f1f1f",
    "signal_barrel": "#cf634a",
    "signal_land": "#9e4130",
    "signal_trace": "#e79078",
}
_VIA_COPPER = ("#b3864c", (.35, "#d2a770"), "#ae8147")
_SIGNAL_COPPER = ("#ffd9a8", (.5, "#d98a3a"), "#9a5418")
_REALISTIC = {
    "canvas": "#0e1620",
    "bore": ("#c4c0b3", "#d4cfc1"),
    "inner_wall": ("#a77c50", "#c79b70"),
    "dielectric": ("#b0ba75", "#889351"),
    "clearance": ("#a1a86b", "#939b5f"),
    "insulator": ("#afa998", "#b2ad9d"),
    "pin": ("#8f6f12", (.5, "#fff2b0"), "#c9a227"),
    "shell": ("#7a5e10", (.25, "#f7e08a"), (.5, "#c9a227"), (.75, "#f2d878"), "#7a5e10"),
    "disc_outline": "#d4e1eb",
    "ground_pad": ("#fff2b0", "#c9a227"),
    "ground_plane": ("#f2c078", (.5, "#c08a2e"), "#7e5512"),
    "ground_barrel": _VIA_COPPER,
    "ground_land": ("#fff2b0", "#c9a227"),
    "label": "#d4e1eb",
    "signal_barrel": _VIA_COPPER,
    "cut_wall": ("#dba263", "#edbc84"),
    "signal_land": _SIGNAL_COPPER,
    "signal_trace": _SIGNAL_COPPER,
}


class _Section:
    def __init__(self, graphics, colors):
        self.graphics = graphics
        self.colors = colors
        graphics.SetPen(wx.TRANSPARENT_PEN)

    def brush(self, finish, left, top, right, bottom, horizontal):
        color = self.colors[finish]
        if isinstance(color, str):
            return wx.Brush(color)
        stops = wx.GraphicsGradientStops(wx.Colour(color[0]), wx.Colour(color[-1]))
        for position, shade in color[1:-1]:
            stops.Add(wx.Colour(shade), position)
        if horizontal:
            return self.graphics.CreateLinearGradientBrush(left, top, right, top, stops)
        return self.graphics.CreateLinearGradientBrush(left, top, left, bottom, stops)

    def rect(self, finish, left, top, right, bottom, horizontal=False):
        if right > left and bottom > top:
            self.graphics.SetBrush(self.brush(finish, left, top, right, bottom, horizontal))
            self.graphics.DrawRectangle(left, top, right - left, bottom - top)

    def taper(self, finish, center, top, bottom, top_diameter, bottom_diameter):
        if bottom <= top or not (top_diameter and bottom_diameter):
            return
        extent = max(top_diameter, bottom_diameter) / 2
        self.graphics.SetBrush(self.brush(finish, center - extent, top,
                                          center + extent, bottom, horizontal=True))
        path = self.graphics.CreatePath()
        path.MoveToPoint(center - top_diameter / 2, top)
        path.AddLineToPoint(center + top_diameter / 2, top)
        path.AddLineToPoint(center + bottom_diameter / 2, bottom)
        path.AddLineToPoint(center - bottom_diameter / 2, bottom)
        path.CloseSubpath()
        self.graphics.DrawPath(path)


def _cut_vias(objects):
    """Use one representative via at each negative-X ring depth.

    The nearest via to the cut gives stacked and staggered geometry without
    projecting a whole ring into the same section. On the exit side, include
    vias whose hole or land actually crosses the cut.
    """
    vias = []
    nearest = {}
    for obj in objects:
        if obj["type"] != "via":
            continue
        if obj["net"] == "signal":
            vias.append(obj)
            continue
        x, y = obj["at"]
        if x < 0:
            span = tuple(obj["layers"])
            prior = nearest.get(span)
            if prior is None or (abs(y), x) < (abs(prior["at"][1]), prior["at"][0]):
                nearest[span] = obj
        elif 2 * abs(y) < max(obj["diameter"] or 0, obj["drill"] or 0):
            vias.append(obj)
    return vias + list(nearest.values())


def _layer_labels(section, font, width, heights, signal_layer, disc_layer):
    graphics = section.graphics
    font.SetPixelSize((0, max(9, min(17, round(width / 25)))))
    graphics.SetFont(font, section.colors["label"])
    text_height = graphics.GetTextExtent("L1")[1]
    important = {1: "", len(heights) - 1: ""}
    if signal_layer is not None:
        important[signal_layer] = " · exit"
    if disc_layer is not None:
        important[disc_layer] = " · disc"
    occupied = {}
    spacing = text_height + 1
    # Keep the annotated endpoints readable even when all 30 copper layers
    # do not have room for separate labels.
    layers = sorted(important)
    for layer in layers:
        y = heights[layer]
        if occupied:
            y = max(y, max(occupied.values()) + spacing)
        occupied[layer] = y
    for index, layer in enumerate(reversed(layers)):
        occupied[layer] = min(occupied[layer], heights[-1] - index * spacing)
    for layer, y in enumerate(heights[1:], start=1):
        if layer not in occupied and all(abs(y - other) >= spacing for other in occupied.values()):
            occupied[layer] = y
    for layer, y in occupied.items():
        graphics.DrawText(f"L{layer}{important.get(layer, '')}", width * .014, y - text_height / 2)


def paint_section(graphics, width, height, font, geometry, realistic):
    section = _Section(graphics, _REALISTIC if realistic else _FLAT)
    section.rect("canvas", 0, 0, width, height)
    rows = geometry.get("layers", ())
    if len(rows) < 2:
        return
    part = geometry.get("part") or {}
    annulus = part.get("ground_annulus")
    pth = part.get("mount") == "PTH"
    mount = geometry.get("mount_layer")
    exit_layer = geometry.get("signal_layer")
    disc_layer = geometry.get("disc_layer")
    back = mount == len(rows)
    board_left = width * .188
    center = width * .58
    top = height * (.075 if back else .247)
    last = height * (.753 if back else .925)
    pitch = (last - top) / (len(rows) - 1)
    thickness = min(height * .03, pitch * .34) / 2
    heights = [None, *(top + index * pitch for index in range(len(rows)))]

    objects = geometry["objects"]
    vias = _cut_vias(objects)
    disc = next((obj for obj in objects if obj.get("purpose") == "ground-disc"), None)
    has_trace = any(obj["type"] == "track" for obj in objects)
    has_corridor = any(obj.get("purpose") == "exit-corridor" for obj in objects)
    rail = max((abs(obj["at"][0]) + max(obj["diameter"] or 0, obj["drill"] or 0) / 2
                for obj in vias if obj["net"] == "ground"), default=0)
    extent = max(.5, rail, (annulus or {}).get("outer_diameter", 0) / 2,
                 *(max(row["base"] or 0, row["antipad"] or 0, row["tuned"] or 0) / 2
                   for row in rows))
    scale = width * .328 / extent
    hole = (part.get("signal_drill") or 0) * scale
    # The pin fit and cut wall are illustrative. Keep the inspected bore
    # width intact and add the wall outward on either side.
    bore = hole / 2
    wall = hole * .09
    outside_wall = bore + wall
    pin = hole * (2 / 3) if pth else (part.get("signal_land") or 0) * scale * .55

    for lo, hi in zip(heights[1:], heights[2:]):
        section.rect("dielectric", board_left, lo + thickness, width, hi - thickness)
        if realistic and hi - lo >= 16:
            graphics.SetPen(wx.Pen(wx.Colour(255, 255, 255, 18), 1))
            for fraction in (.25, .5, .75):
                y = lo + thickness + (hi - lo - 2 * thickness) * fraction
                graphics.StrokeLine(board_left, y, width, y)
            graphics.SetPen(wx.TRANSPARENT_PEN)

    if annulus is not None and mount is not None:
        _connector(section, annulus, center, heights[mount], scale, height, thickness, back)

    for row in rows:
        layer = row["layer"]
        y = heights[layer]
        lo, hi = y - thickness, y + thickness
        opening = (row["antipad"] or 0) / 2 * scale
        if opening or (layer == exit_layer and has_corridor):
            section.rect("clearance", board_left, lo, width, hi)
            section.rect("ground_plane", board_left, lo, center - opening, hi)
            if layer != exit_layer or not has_corridor:
                section.rect("ground_plane", center + opening, lo, width, hi)
        else:
            section.rect("ground_plane", board_left, lo, width, hi)
        if layer == mount and annulus is not None:
            inner = annulus["inner_diameter"] / 2 * scale
            outer = annulus["outer_diameter"] / 2 * scale
            section.rect("ground_pad", center - outer, lo, center - inner, hi)
            section.rect("ground_pad", center + inner, lo, center + outer, hi)
        if layer == exit_layer and has_trace:
            section.rect("signal_trace", center + outside_wall, lo, width, hi)

    _draw_vias(section, vias, center, heights, thickness, scale, back)
    if pth and hole:
        for outward in (-1, 1):
            left, right = sorted((center + outward * bore, center + outward * outside_wall))
            section.rect("cut_wall" if realistic else "signal_barrel",
                         left, top - thickness, right, last + thickness, horizontal=True)
    for row in rows:
        layer = row["layer"]
        if layer == disc_layer:
            continue
        radius = max(row["base"] or 0, row["tuned"] or 0) / 2 * scale
        y = heights[layer]
        section.rect("signal_land", center - radius, y - thickness,
                     center + radius, y + thickness)
    if disc is not None:
        y = heights[disc["layer"]]
        radius = disc["diameter"] / 2 * scale
        graphics.SetPen(wx.Pen(section.colors["disc_outline"], 1, wx.PENSTYLE_SHORT_DASH))
        graphics.SetBrush(wx.TRANSPARENT_BRUSH)
        graphics.DrawRectangle(center - radius, y - thickness - 2, 2 * radius, 2 * thickness + 4)
        graphics.SetPen(wx.TRANSPARENT_PEN)

    if pth and hole:
        section.rect("bore", center - bore, top - thickness, center + bore,
                     last + thickness, horizontal=True)
        if realistic:
            inner_wall = wall / 2
            for x in (center - bore, center + bore - inner_wall):
                section.rect("inner_wall", x, top - thickness, x + inner_wall,
                             last + thickness, horizontal=True)
    if mount is not None and pin:
        pin_start = heights[mount] + height * (.212 if back else -.212)
        pin_end = (top - thickness - height * .016 if back else
                   last + thickness + height * .016) if pth else heights[mount] + (thickness if back else -thickness)
        lo, hi = sorted((pin_start, pin_end))
        section.rect("pin", center - pin / 2, lo, center + pin / 2, hi, horizontal=True)

    _layer_labels(section, font, width, heights, exit_layer, disc_layer if disc else None)


def _connector(section, annulus, center, face, scale, height, thickness, back):
    inner = annulus["inner_diameter"] / 2 * scale
    outer = annulus["outer_diameter"] / 2 * scale
    face_edge = face + (thickness if back else -thickness)
    shell_edge = face + height * (.187 if back else -.187)
    top, bottom = sorted((face_edge, shell_edge))
    section.rect("shell", center - outer, top, center + outer, bottom, horizontal=True)
    recess = height * .013
    section.rect("insulator", center - inner, top + (recess if back else 0),
                 center + inner, bottom - (0 if back else recess))


def _draw_vias(section, vias, center, heights, thickness, scale, back):
    lands = {}
    for via in vias:
        first, last = via["layers"]
        x = center + via["at"][0] * scale
        drill = (via["drill"] or 0) * scale
        land = (via["diameter"] or 0) * scale
        net = via["net"]
        if via["via_type"] == "through":
            section.rect(f"{net}_barrel", x - drill / 2, heights[first] - thickness,
                         x + drill / 2, heights[last] + thickness, horizontal=True)
            stops = range(first, last + 1)
        else:
            entrance, end = 1.44 * drill, drill
            upper, lower = (end, entrance) if back else (entrance, end)
            section.taper(f"{net}_barrel", x, heights[first] - thickness,
                          heights[last] + thickness, upper, lower)
            stops = first, last
        for layer in stops:
            key = net, layer, x
            lands[key] = max(lands.get(key, 0), land)
    for (net, layer, x), land in lands.items():
        y = heights[layer]
        section.rect(f"{net}_land", x - land / 2, y - thickness, x + land / 2, y + thickness)
