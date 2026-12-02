"""RF recipes, declarative geometry and the transition library. No pcbnew or Workflow imports.

All coordinates are millimetres, +X right, +Y up; positive angles are CCW.
Physical copper layers are numbered from 1 at the top to N at the bottom.
"""

from copy import deepcopy
import hashlib
import json
import math
import os
from pathlib import Path
import re
import uuid

VERSION = "0.6.0"
SCHEMA = "gppo.artifact/3.0"
PAYLOAD_SCHEMA = "gppo.rf/3.0"
RECIPE_SCHEMA = "gppo.rf-recipe/5.0"
CAPABILITIES = {"native-vias", "net-copper-shapes", "layer-rule-areas",
                "adjacent-microvia-stacks", "native-tracks", "filled-vias"}
TOLERANCE_MM = 0.001
# Every transition via is copper plated shut. This is a fixed property of the
# payload, never a recipe setting.
VIA_FILL = "copper"
# Annular rings strictly under these limits are reported as warnings. The
# limit follows the hole type: 5 mil for a mechanically drilled plated hole
# (the through-hole signal pin and through vias), 2.5 mil for a microvia.
MIN_ANNULAR_RING_MM = {"drilled": 0.127, "microvia": 0.0635}
MIL_MM = 0.0254  # Exact. Defaults are authored in mils and stored in millimetres.
MIN_COPPER_LAYERS = 3
MAX_COPPER_LAYERS = 30


FILE_SUFFIX = ".gppo-rf.json"
NAME_PATTERN = r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}"


class RFError(ValueError):
    """A reviewable blocking authoring/compatibility error."""


class RFExistsError(RFError):
    """A different transition is already saved under this name."""


def copper_layers(count):
    """Physical copper layer numbers in top-to-bottom order."""
    if type(count) is not int or not MIN_COPPER_LAYERS <= count <= MAX_COPPER_LAYERS:
        raise RFError(
            f"copper layer count must be an integer from {MIN_COPPER_LAYERS} to {MAX_COPPER_LAYERS}"
        )
    return list(range(1, count + 1))


def _is_layer(value, layers):
    return type(value) is int and value in layers


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, allow_nan=False).encode("utf-8")


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def number(value, label, positive=False):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise RFError(f"{label}: a finite number is required")
    if positive and value <= 0:
        raise RFError(f"{label}: must be greater than zero")
    return float(value)


def _keys(value, allowed, label):
    if not isinstance(value, dict):
        raise RFError(f"{label}: expected an object")
    unknown = set(value) - set(allowed)
    if unknown:
        raise RFError(f"{label}: unsupported fields {sorted(unknown)}")


def _arc(start, end, count):
    start = number(start, "arc start")
    end = number(end, "arc end")
    _arc_count(count)
    sweep, full = _arc_sweep(start, end)
    return start, sweep, _arc_steps(full, count)


def _arc_count(count):
    if isinstance(count, bool) or not isinstance(count, int) or count < 1 or count > 10000:
        raise RFError("via count: integer 1–10000 required")


def _arc_sweep(start, end):
    raw = end - start
    if abs(raw) > 360 or raw == 0:
        raise RFError("arc sweep must be nonzero and at most one revolution")
    full = abs(raw) == 360
    return (360 if full else raw % 360), full


def _arc_steps(full, count):
    if not full and count < 2:
        raise RFError("partial arc requires at least two vias to include both endpoints")
    return count if full else count - 1


def _radial_angles(start, sweep, steps, count, offset=0):
    return [round((start + sweep * (index + offset) / steps) % 360, 12)
            for index in range(count)]


def arc_angles(start, end, count):
    """Exact count, CCW partial endpoints; ±360° means full circle.

    An equal start/end is ambiguous and rejected rather than guessed full-circle.
    A decreasing endpoint crosses zero, e.g. 310→50 yields 310,335,0,25,50.
    """
    start, sweep, steps = _arc(start, end, count)
    return _radial_angles(start, sweep, steps, count)


def arc_midpoints(start, end, count):
    """Angular midpoints of the same pattern, for a staggered microvia ring.

    A partial arc of N positions has N−1 midpoints; a full circle keeps N.
    """
    start, sweep, steps = _arc(start, end, count)
    return _radial_angles(start, sweep, steps, steps, 0.5)


def arc_pitch(start, end, count):
    """Angular pitch of the entered ring pattern, in degrees."""
    _, sweep, steps = _arc(start, end, count)
    return sweep / steps


def _point(value, label="point"):
    if not isinstance(value, list) or len(value) != 2:
        raise RFError(f"{label}: [x,y] required")
    return [number(v, label) for v in value]


def _circle_points(at, radius, tolerance=TOLERANCE_MM):
    # Circumscribe, never undersize an antipad. Corner radial error <= tolerance.
    half_angle = math.acos(radius / (radius + tolerance))
    if not half_angle:
        raise RFError("antipad exceeds polygon resolution limit")
    count = max(16, math.ceil(math.pi / half_angle))
    if count > 10000:
        raise RFError("antipad exceeds polygon resolution limit")
    outer = radius / math.cos(math.pi / count)
    return [[round(at[0] + outer * math.cos(2 * math.pi * i / count), 12),
             round(at[1] + outer * math.sin(2 * math.pi * i / count), 12)]
            for i in range(count)]


def circle_intrudes_corridor(at, radius, corridor):
    """Circle/closed rectangle distance: touching is permitted."""
    x, y = _point(at)
    x0, x1, half_width = corridor
    distance = math.hypot(max(x0 - x, 0, x - x1), max(abs(y) - half_width, 0))
    return distance < radius - 1e-9


def ground_ring_default_radius(part=None):
    """Via-in-pad: the mid-radius of the footprint's annular ground pad.

    Without a part this is the example-library GPPO's 43.75 mil.
    """
    if not isinstance(part, dict) or not isinstance(part.get("ground_annulus"), dict):
        return round(43.75 * MIL_MM, 9)
    annulus = part["ground_annulus"]
    return round((annulus["inner_diameter"] + annulus["outer_diameter"]) / 4, 9)


def via_layers(via, layers):
    span = via.get("layers")
    if not isinstance(span, list) or len(span) != 2 or any(not _is_layer(layer, layers) for layer in span):
        raise RFError("via span requires two physical copper layer numbers")
    first, last = span
    if first >= last:
        raise RFError("via span must follow top-to-bottom stackup order")
    via_type = via.get("via_type")
    if via_type == "microvia":
        if last != first + 1:
            raise RFError("microvia span must connect adjacent layers")
    elif via_type == "through":
        if first != layers[0] or last != layers[-1]:
            raise RFError("through via must span the entire board")
    else:
        raise RFError("unsupported via type: only through and one-layer microvia exist")
    if via.get("fill") != VIA_FILL:
        raise RFError("every transition via must be marked copper plated shut")
    drill = number(via.get("drill"), "via drill", True)
    diameter = number(via.get("diameter"), "via diameter", True)
    _via_annulus(drill, diameter)
    return range(first, last + 1)


def _via_annulus(drill, diameter):
    if drill >= diameter:
        raise RFError("via diameter must exceed drill")


def validate_ground_corridor(objects, layers, signal_layer, corridor):
    """Check ground copper and drilled barrels present on the signal layer."""
    intrusion = _ground_corridor_intrusion(objects, signal_layer, corridor,
                                           lambda via: via_layers(via, layers))
    if intrusion:
        raise RFError(_corridor_message(intrusion))


def _ground_corridor_intrusion(objects, signal_layer, corridor, via_span):
    for obj in objects:
        if obj.get("net") != "ground":
            continue
        if obj["type"] == "via":
            if signal_layer not in via_span(obj):
                continue
            radius = max(obj["diameter"] or 0, obj["drill"] or 0) / 2
        elif obj["type"] == "copper" and obj["layer"] == signal_layer:
            radius = obj["diameter"] / 2
        else:
            continue
        if circle_intrudes_corridor(obj["at"], radius, corridor):
            return obj
    return None


def _corridor_message(obj):
    return f"{obj['id']}: ground pad/barrel/copper intrudes on signal-layer exit corridor"


def default_recipe(part=None, copper_layer_count=4, signal_layer=3):
    """Editable starting point. A validated approved base part is mandatory.

    The starting values follow the part's mount: an SMD pin gets a signal
    microvia stack and antipads from the mount layer to the exit layer; a
    through-hole pin uses its own barrel and gets an antipad on every layer.
    """
    pth = isinstance(part, dict) and part.get("mount") == "PTH"

    def mil(value):
        return round(value * MIL_MM, 9)

    # 5 mil drill and 10 mil pad microvias; the ground ring is via-in-pad.
    drill, pad = mil(5), mil(10)
    antipad = mil(43)
    return {
        "schema": RECIPE_SCHEMA,
        "generator": {"id": "gppo-rf-transition", "version": VERSION},
        "units": "mm", "dependencies": {"base_part": deepcopy(part)},
        "parameters": {
            "copper_layer_count": copper_layer_count,
            "signal_layer": signal_layer,
            "signal_via": None if pth else {"diameter": pad, "drill": drill},
            "ground_via": {"via_type": "microvia", "diameter": pad, "drill": drill,
                           "construction": "stacked"},
            "ground_ring": {"radius": ground_ring_default_radius(part),
                            "start_deg": 30.0, "end_deg": 330.0, "count": 11},
            "signal_pads": {"mount": None, "exit": mil(25), "inner": None, "overrides": []},
            "antipads": {"mount": antipad, "exit": antipad, "overrides": []},
            "trace_width": mil(10), "ground_pour_gap": mil(8),
            "clock_deg": 0.0,
        },
    }


def _validate_part(part):
    if not isinstance(part, dict) or part.get("approval") != "librarian-approved":
        raise RFError("select and explicitly approve a read-only central GPPO footprint")
    if not part.get("part_id") or not re.fullmatch(r"[0-9a-f]{64}", part.get("sha256", "")):
        raise RFError("base part requires identity and exact source SHA-256")
    if part.get("mount") not in ("SMD", "PTH") or part.get("side") not in ("front", "back"):
        raise RFError("base part requires SMD/PTH mount and front/back side")
    _validate_pin_roles({"signal": part.get("signal_pad"), "ground": part.get("ground_pad")})
    if part.get("signal_at") != [0, 0] or part.get("signal_shape") != "circle":
        raise RFError("only a circular signal land centered at footprint origin is supported")
    land = number(part.get("signal_land"), "base signal land diameter", True)
    if part["mount"] == "PTH":
        if number(part.get("signal_drill"), "base signal drill", True) >= land:
            raise RFError("through-hole signal land must exceed its plated hole")
    elif part.get("signal_drill") is not None:
        raise RFError("an SMD signal pad has no drill")
    # One SMD annular ground pad on the mount side, centred on the signal.
    annulus = part.get("ground_annulus")
    _keys(annulus, ["inner_diameter", "outer_diameter"], "ground pad annulus")
    if not 0 < number(annulus["inner_diameter"], "ground pad inner diameter", True) < number(
            annulus["outer_diameter"], "ground pad outer diameter", True):
        raise RFError("invalid annular ground pad geometry")
    if part.get("ground_zone_connection") != "solid":
        raise RFError("the footprint ground pad must have a solid zone connection")


def _validate_pin_roles(roles):
    if (not isinstance(roles, dict) or set(roles) != {"signal", "ground"} or
            any(not isinstance(value, str) or not value.strip() for value in roles.values()) or
            roles["signal"] == roles["ground"]):
        raise RFError("signal and ground pad identifiers must be distinct nonempty strings")


def _via(identity, net, at, pair, config, via_type):
    return {"id": identity, "type": "via", "net": net, "at": at,
            "layers": list(pair), "diameter": config["diameter"],
            "drill": config["drill"], "via_type": via_type, "fill": VIA_FILL}


def _annular_warning(subject, land, drill, hole_type):
    """Warn when (land − drill) / 2 is strictly under the hole type's limit.

    A ring exactly at the limit does not warn; the tolerance absorbs the
    floating-point error of mil values stored in millimetres.
    """
    limit = MIN_ANNULAR_RING_MM[hole_type]
    ring = (land - drill) / 2
    if ring >= limit - 1e-9:
        return []
    return [{"code": "annular-ring", "subject": subject,
             "value_mm": round(ring, 6), "limit_mm": limit, "measured_mm": ring,
             "message": f"{subject}: annular ring {ring:.9g} mm is under the "
                        f"{limit} mm ({limit / MIL_MM:g} mil) limit for a "
                        f"{'microvia' if hole_type == 'microvia' else 'mechanically drilled hole'}"}]


def review_recipe(recipe):
    """Validate a recipe and return its payload and non-blocking warnings."""
    draft = review_draft(recipe)
    if draft["findings"]:
        raise RFError(draft["findings"][0]["message"])
    warnings = [{key: value for key, value in warning.items()
                 if key not in ("targets", "hole_type", "measured_mm")} for warning in draft["warnings"]]
    return {"payload": draft["payload"], "warnings": warnings}


def generate_payload(recipe):
    """Validate all parameters then return deterministic board-native geometry."""
    return review_recipe(recipe)["payload"]


def recipe_warnings(recipe):
    """Non-blocking findings for a valid recipe; an invalid one raises RFError."""
    return review_recipe(recipe)["warnings"]


def _signal_span(part, layers, mount, exit_layer):
    if part is None or mount is None:
        return []
    if part["mount"] == "PTH":
        return layers
    if exit_layer is None:
        return [mount]
    return list(range(min(mount, exit_layer), max(mount, exit_layer) + 1))


def _eligible_overrides(span, mount, exit_layer):
    return tuple(layer for layer in span if layer not in (mount, exit_layer))


def override_layers(part, count, exit_layer):
    """Physical layers eligible for tuning and antipad overrides."""
    if part is None:
        return ()
    try:
        layers = copper_layers(count)
    except RFError:
        return ()
    if not _is_layer(exit_layer, layers[1:-1]):
        return ()
    mount = layers[-1] if part.get("side") == "back" else layers[0]
    return _eligible_overrides(_signal_span(part, layers, mount, exit_layer), mount, exit_layer)


def review_draft(recipe):
    """Review independent checks and return every drawable feature of the draft.

    Findings include a code, message and navigation targets in recipe key order.
    Geometry uses the same objects as the payload, with incomplete via diameters
    represented by None. The payload is available only after all checks pass.
    """
    draft = _DraftReview()
    draft.read(recipe)
    return {"payload": draft.payload if not draft.findings else None,
            "geometry": draft.geometry, "findings": draft.findings, "warnings": draft.warnings}


class _DraftReview:
    def __init__(self):
        self.payload = None
        self.findings = []
        self.warnings = []
        self.objects = []
        self.geometry = {
            "objects": self.objects, "layers": [], "part": None, "mount_layer": None,
            "signal_layer": None, "disc_layer": None, "ring_radius": None, "ring_pitch": None,
            "trace_width": None, "gap": None, "channel_width": None,
        }

    def finding(self, code, message, *targets):
        self.findings.append({"code": code, "message": message, "targets": targets})

    def checked(self, code, targets, function, *args):
        try:
            return function(*args)
        except RFError as error:
            self.finding(code, str(error), *targets)
        except (KeyError, TypeError, IndexError, OverflowError) as error:
            self.finding(code, f"incomplete/malformed RF recipe: {error}", *targets)
        return None

    def fields(self, value, names, label, target=None):
        targets = (target,) if target else ()
        self.checked("recipe", targets, _keys, value, names, label)
        if not isinstance(value, dict):
            return {}
        missing = set(names) - value.keys()
        if missing:
            self.finding("recipe", f"{label}: missing fields {sorted(missing)}", *targets)
        return value

    def numeric(self, value, label, target, positive=True, code="dimension"):
        if self.checked(code, (target,), number, value, label, positive) is not None:
            return value
        return None

    def annular(self, subject, land, drill, hole_type, *targets):
        if land is not None and drill is not None and land > drill:
            for warning in _annular_warning(subject, land, drill, hole_type):
                self.warnings.append({**warning, "hole_type": hole_type, "targets": targets})

    def read(self, recipe):
        self.checked("recipe", (), _keys, recipe,
                     ("schema", "generator", "units", "dependencies", "parameters"), "recipe")
        if not isinstance(recipe, dict):
            return
        if recipe.get("schema") != RECIPE_SCHEMA or recipe.get("generator") != {
                "id": "gppo-rf-transition", "version": VERSION}:
            self.finding("recipe", "recipe requires a different generator/schema; saved payload may still be consumable")
        if recipe.get("units") != "mm":
            self.finding("recipe", "only millimetre recipes are supported")
        deps = recipe.get("dependencies")
        part = deps.get("base_part") if isinstance(deps, dict) else None
        connector_findings = len(self.findings)
        self.checked("connector", ("connector",), _validate_part, part)
        if len(self.findings) != connector_findings:
            part = None
        self.geometry["part"] = part
        params = self.fields(recipe.get("parameters"), default_recipe()["parameters"], "parameters")
        if not params:
            return
        layers = self.checked("layers", ("copper_layer_count",),
                              copper_layers, params.get("copper_layer_count")) or []
        exit_layer = params.get("signal_layer")
        if layers and not _is_layer(exit_layer, layers):
            self.finding("layers", "exit layer must be a physical copper layer number in the stackup", "signal_layer")
        elif layers and exit_layer in (layers[0], layers[-1]):
            self.finding("layers", f"exit layer L{exit_layer} is an outer layer; routing on outer layers "
                         "is never allowed, so the exit layer must be an inner layer", "signal_layer")
        exit_layer = exit_layer if _is_layer(exit_layer, layers[1:-1]) else None
        order = layers[::-1] if part and part["side"] == "back" else layers
        mount = order[0] if order else None
        exit_depth = order.index(exit_layer) if exit_layer is not None else None
        pth = bool(part and part["mount"] == "PTH")
        disc_layer = order[exit_depth + 1] if part and not pth and exit_depth is not None else None
        row_by_layer = {layer: {"layer": layer, "base": None, "hole": None,
                                "tuned": None, "antipad": None, "tuned_target": None,
                                "antipad_target": None} for layer in layers}
        self.geometry.update(layers=list(row_by_layer.values()), mount_layer=mount,
                             signal_layer=exit_layer, disc_layer=disc_layer)
        radius, angles, middle_angles = self.read_ring(params.get("ground_ring"))
        width = self.numeric(params.get("trace_width"), "trace width", "trace_width")
        gap = self.numeric(params.get("ground_pour_gap"), "ground-pour gap", "ground_pour_gap", False)
        if gap is not None and gap < 0:
            self.finding("dimension", "ground-pour gap must be nonnegative", "ground_pour_gap")
            gap = None
        clock = self.checked("dimension", ("clock_deg",), number, params.get("clock_deg"), "clock")
        channel = width + 2 * gap if width is not None and gap is not None else None
        if channel is not None and not math.isfinite(channel):
            self.finding("dimension", "channel width must be finite", "trace_width", "ground_pour_gap")
            channel = None
        self.geometry.update(ring_radius=radius, trace_width=width, gap=gap, channel_width=channel)

        span = _signal_span(part, layers, mount, exit_layer)
        eligible = _eligible_overrides(span, mount, exit_layer)
        tuned, antipads = self.read_layer_settings(params, span, eligible, mount, exit_layer,
                                                   order[-1] if pth and order else None)
        self.draw_signal(part, params.get("signal_via"), order, exit_depth, row_by_layer)
        self.draw_tuning(part, tuned, row_by_layer, gap)
        ground_exit = exit_depth if part else None
        lands, ground, ground_vias = self.draw_ground(params.get("ground_via"), order, ground_exit,
                                                     pth, radius, angles, middle_angles)
        half_width = width / 2 + gap if channel is not None else None
        corridor = [0, radius, half_width] if radius is not None and half_width is not None else None
        if corridor and exit_layer is not None:
            intrusion = _ground_corridor_intrusion(
                ground_vias, exit_layer, corridor, lambda via: range(via["layers"][0], via["layers"][1] + 1))
            if intrusion:
                self.corridor_finding(intrusion, ground, radius, half_width)
        self.draw_antipads(antipads, row_by_layer, lands, gap)
        if disc_layer is not None and radius is not None and ground["diameter"] is not None:
            self.draw_disc(part, disc_layer, radius, ground["diameter"], lands, row_by_layer)
        self.draw_exit(exit_layer, radius, width, corridor)
        if not self.findings:
            self.payload = {
                "units": "mm", "coordinates": "x-right-y-up-ccw",
                "anchors": {"signal": [0, 0], "exit_direction_deg": 0, "handoff": [radius, 0]},
                "net_roles": ["signal", "ground"],
                "pin_roles": {"signal": part["signal_pad"], "ground": part["ground_pad"]},
                "layer_roles": {"mount": mount, "signal": exit_layer},
                "default_clock_deg": clock, "objects": self.objects,
            }

    def corridor_finding(self, intrusion, ground, radius, half_width):
        field = "drill" if (ground["drill"] or 0) > (ground["diameter"] or 0) else "diameter"
        message = _corridor_message(intrusion)
        x, y = intrusion["at"]
        required_offset = half_width + ground[field] / 2
        angle = minimum_angle = None
        if x >= 0 and required_offset <= radius:
            # Along the forward half of the ring, the centre's distance to the
            # trace axis determines clearance from the side of the corridor.
            angle = abs(math.degrees(math.atan2(y, x)))
            minimum_angle = math.degrees(math.asin(required_offset / radius))
            message += f". At {angle:.3g}° off the exit axis, the via needs at least {minimum_angle:.3g}°."
        self.finding("exit-corridor", message, "ground_ring.start_deg", "ground_ring.end_deg",
                     f"ground_via.{field}", "trace_width", "ground_pour_gap")
        if minimum_angle is not None:
            self.findings[-1].update(value_deg=angle, limit_deg=minimum_angle)

    def read_ring(self, value):
        ring = self.fields(value, ("radius", "start_deg", "end_deg", "count"), "ground ring", "ground_ring.radius")
        radius = self.checked("ground-ring", ("ground_ring.radius",),
                              number, ring.get("radius"), "ground radius", True)
        start = self.numeric(ring.get("start_deg"), "arc start", "ground_ring.start_deg", False, "ground-ring")
        end = self.numeric(ring.get("end_deg"), "arc end", "ground_ring.end_deg", False, "ground-ring")
        count = ring.get("count")
        previous = len(self.findings)
        self.checked("ground-ring", ("ground_ring.count",), _arc_count, count)
        count = count if len(self.findings) == previous else None
        arc = None
        if start is not None and end is not None:
            arc = self.checked("ground-ring", ("ground_ring.start_deg", "ground_ring.end_deg"),
                               _arc_sweep, float(start), float(end))
        if arc is None or count is None:
            return radius, [], []
        sweep, full = arc
        steps = self.checked("ground-ring", ("ground_ring.count",), _arc_steps, full, count)
        if steps is None:
            return radius, [], []
        self.geometry["ring_pitch"] = sweep / steps
        start = float(start)
        return radius, _radial_angles(start, sweep, steps, count), _radial_angles(start, sweep, steps, steps, 0.5)

    def read_via(self, value, name, label, fields):
        config = self.fields(value, fields, label, f"{name}.diameter")
        drill = self.numeric(config.get("drill"), f"{label} drill", f"{name}.drill")
        diameter = self.numeric(config.get("diameter"), f"{label} pad diameter", f"{name}.diameter")
        if drill is not None and diameter is not None:
            self.checked("via-annulus", (f"{name}.diameter", f"{name}.drill"), _via_annulus, drill, diameter)
        return {**config, "drill": drill, "diameter": diameter}

    def read_layer_settings(self, params, span, eligible, mount, exit_layer, opposite):
        settings = []
        for name, label, fields in (
                ("signal_pads", "signal pad", ("mount", "exit", "inner", "overrides")),
                ("antipads", "antipad", ("mount", "exit", "overrides"))):
            config = self.fields(params.get(name), fields, label, f"{name}.mount")
            overrides = self.read_overrides(config.get("overrides"), name, label,
                                            eligible if exit_layer is not None and span else None)
            values = {}
            parsed = {}
            for layer in span:
                if layer == mount or layer == exit_layer:
                    key = "mount" if layer == mount else "exit"
                    target = source = f"{name}.{key}"
                    value = config.get(key)
                else:
                    target = f"{name}.overrides.{layer}"
                    if layer in overrides:
                        source = target
                        value = overrides[layer]
                    elif name == "antipads":
                        source = f"{name}.exit"
                        value = config.get("exit")
                    elif layer != opposite:
                        source = f"{name}.inner"
                        value = config.get("inner")
                    else:
                        source = target
                        value = None
                if source not in parsed:
                    description = f"{label} L{layer}"
                    parsed[source] = (None if value is None and name == "signal_pads" else
                                      self.numeric(value, description, source if name == "antipads" else target))
                values[layer] = (parsed[source], target)
            # A uniform setting must be valid even when no other inner layers use it.
            if name == "signal_pads" and f"{name}.inner" not in parsed and config.get("inner") is not None:
                self.numeric(config["inner"], "uniform inner signal pad diameter", f"{name}.inner")
            settings.append(values)
        return settings

    def read_overrides(self, entries, name, label, eligible):
        if not isinstance(entries, list):
            self.finding("recipe", f"{label} overrides require a list of physical layer and diameter entries")
            return {}
        overrides = {}
        for entry in entries:
            config = self.fields(entry, ("layer", "diameter"), f"{label} override")
            layer = config.get("layer")
            if type(layer) is not int or (eligible is not None and layer not in eligible):
                self.finding("layers", f"{label} override layer {layer!r} is ineligible for this transition",
                             f"{name}.overrides.{layer}")
            elif layer in overrides:
                self.finding("layers", f"{label}: duplicate override for layer {layer}", f"{name}.overrides.{layer}")
            else:
                overrides[layer] = config.get("diameter")
        return overrides

    def draw_signal(self, part, value, order, exit_depth, rows):
        if part is None:
            return
        if part["mount"] == "PTH":
            if value is not None:
                self.finding("recipe", "PTH center pin already supplies the signal barrel; signal_via must be null",
                             "signal_via.diameter")
            for layer in order:
                rows[layer]["hole"] = part["signal_drill"]
            land_layers = order[:1] + order[-1:]
            if exit_depth is not None:
                land_layers.append(order[exit_depth])
            for layer in land_layers:
                rows[layer]["base"] = part["signal_land"]
            return

        config = self.read_via(value, "signal_via", "signal via", ("diameter", "drill"))
        if order:
            rows[order[0]]["base"] = part["signal_land"]
        if exit_depth is None or (config["diameter"] is None and config["drill"] is None):
            return
        self.annular("signal via", config["diameter"], config["drill"], "microvia",
                     "signal_via.diameter", "signal_via.drill")
        for depth in range(exit_depth):
            pair = sorted(order[depth:depth + 2])
            self.objects.append(_via(f"signal-{depth}", "signal", [0, 0], pair, config, "microvia"))
            for layer in pair:
                rows[layer]["base"] = max(rows[layer]["base"] or 0, config["diameter"] or 0) or None
                rows[layer]["hole"] = config["drill"]

    def draw_tuning(self, part, tuned, rows, gap):
        for layer, (diameter, target) in tuned.items():
            row = rows[layer]
            row.update(tuned=diameter, tuned_target=target)
            if diameter is None or diameter == row["base"]:
                continue
            base, drill = row["base"], row["hole"]
            if base is not None and diameter < base:
                self.finding("signal-tuning", f"L{layer}: tuned copper cannot shrink the approved base/via minimum", target)
            elif base is None and part["mount"] == "PTH" and diameter <= drill:
                self.finding("signal-tuning", f"L{layer}: tuned copper must exceed the plated signal hole", target)
            else:
                self.annular(f"signal copper L{layer}", diameter, drill,
                             "drilled" if part["mount"] == "PTH" else "microvia", target)
            self.objects.append({"id": f"signal-copper-{layer}", "type": "copper", "shape": "circle",
                                 "purpose": "signal-overlay", "net": "signal", "at": [0, 0],
                                 "layer": layer, "diameter": diameter})

        mount = self.geometry["mount_layer"]
        if mount in rows and gap is not None and part:
            row = rows[mount]
            signal_size = max(row[key] or 0 for key in ("base", "hole", "tuned"))
            if signal_size + 2 * gap > part["ground_annulus"]["inner_diameter"] + 2e-9:
                self.finding("footprint-ground-clearance",
                             f"L{mount}: signal copper or required gap reaches the footprint ground pad",
                             "signal_pads.mount", "ground_pour_gap")

    def draw_ground(self, value, order, exit_depth, pth, radius, angles, middle):
        ground = self.read_via(value, "ground_via", "ground via",
                               ("via_type", "diameter", "drill", "construction"))
        via_type, construction = ground.get("via_type"), ground.get("construction")
        spans = []
        if via_type == "through":
            if construction is not None:
                self.finding("recipe", "through ground vias span the whole board; construction must be null",
                             "ground_via.construction")
            if order:
                spans.append((sorted((order[0], order[-1])), sorted(order), angles, ""))
        elif via_type == "microvia":
            if construction not in ("stacked", "staggered"):
                self.finding("recipe", "microvia ground ring construction must be stacked or staggered",
                             "ground_via.construction")
            elif pth or exit_depth is not None:
                ring_depth = len(order) - 1 if pth else exit_depth + 1
                for depth in range(ring_depth):
                    pair = sorted(order[depth:depth + 2])
                    staggered = construction == "staggered" and depth % 2
                    spans.append((pair, pair, middle if staggered else angles, f"-{depth}"))
        else:
            self.finding("recipe", "ground via type must be through or microvia", "ground_via.via_type")

        lands = {}
        vias = []
        if radius is None or (ground["diameter"] is None and ground["drill"] is None):
            return lands, ground, vias
        for depth, (span, occupied, positions, suffix) in enumerate(spans):
            prefix = "m" if construction == "staggered" and depth % 2 else ""
            for index, angle in enumerate(positions):
                name = f"{prefix}{index}"
                at = [round(radius * math.cos(math.radians(angle)), 12),
                      round(radius * math.sin(math.radians(angle)), 12)]
                via = _via(f"ground-{name}{suffix}", "ground", at, span, ground, via_type)
                vias.append(via)
                for layer in occupied:
                    lands.setdefault(layer, {}).setdefault(name, (angle, via))
        self.objects.extend(vias)

        if vias:
            self.annular("ground via", ground["diameter"], ground["drill"],
                         "microvia" if via_type == "microvia" else "drilled",
                         "ground_via.diameter", "ground_via.drill")
        diameter = ground["diameter"]
        if diameter is not None:
            for layer, positions in sorted(lands.items()):
                # All centres lie on one circle. Angular neighbours are the closest.
                ordered = sorted(positions.values(), key=lambda entry: entry[0])
                if len(ordered) < 2:
                    continue
                spacing = min(math.dist(previous[1]["at"], current[1]["at"])
                              for previous, current in zip(ordered[-1:] + ordered[:-1], ordered))
                if spacing < diameter - 1e-9:
                    self.finding("ground-land-overlap", f"L{layer}: ground via lands overlap. "
                                 f"Pad diameter {diameter:g} mm exceeds {spacing:.6g} mm spacing.",
                                 "ground_ring.count", "ground_via.diameter", "ground_ring.radius")
                    break
        return lands, ground, vias

    def draw_antipads(self, antipads, rows, lands, gap):
        for layer, (diameter, target) in antipads.items():
            row = rows[layer]
            row.update(antipad=diameter, antipad_target=target)
            signal_size = max(row[key] or 0 for key in ("base", "hole", "tuned"))
            minimum = signal_size + 2 * gap if signal_size and gap is not None else None
            row["minimum_antipad"] = minimum
            if diameter is None:
                continue
            if minimum is not None and diameter < minimum:
                self.finding("antipad", f"L{layer}: antipad must include signal copper and configured "
                             f"ground-pour gap ({signal_size + 2 * gap:g} mm minimum).",
                             target, "ground_pour_gap", row["tuned_target"])
            for _, via in lands.get(layer, {}).values():
                if via["diameter"] is not None and math.hypot(*via["at"]) - via["diameter"] / 2 < diameter / 2 - 1e-9:
                    self.finding("antipad", f"{via['id']}: ground copper intrudes on L{layer} antipad",
                                 target, "ground_via.diameter", "ground_ring.radius")
                    break
            points = self.checked("antipad", (target,), _circle_points, [0, 0], diameter / 2)
            if points is not None:
                self.objects.append({"id": f"antipad-{layer}", "type": "keepout", "net": "ground",
                                     "shape": "polygon", "layers": [layer], "purpose": "antipad",
                                     "points": points, "prohibit": ["copperpour"], "tolerance_mm": TOLERANCE_MM})

    def draw_disc(self, part, layer, radius, diameter, lands, rows):
        disc_diameter = 2 * radius + diameter
        if not math.isfinite(disc_diameter):
            self.finding("dimension", "ground disc diameter must be finite", "ground_ring.radius", "ground_via.diameter")
            return
        self.objects.append({"id": "ground-disc", "type": "copper", "shape": "circle",
                             "purpose": "ground-disc", "net": "ground", "at": [0, 0],
                             "layer": layer, "diameter": disc_diameter})
        rows[layer]["base"] = disc_diameter
        if not lands:
            return
        reach = diameter / 2
        annulus = part["ground_annulus"]
        on_pad = (radius + reach > annulus["inner_diameter"] / 2 + 1e-9 and
                  radius - reach < annulus["outer_diameter"] / 2 - 1e-9)
        if not (on_pad and layer in lands):
            self.warnings.append({
                "code": "ground-disc-not-tied-to-pad", "subject": "ground disc",
                "targets": ("ground_ring.radius", "ground_via.diameter"),
                "message": "ground disc: the ground ring does not land on both the footprint "
                           "ground pad and the disc, so the disc relies on the board's flood "
                           "for its connection"})

    def draw_exit(self, layer, radius, width, corridor):
        if layer is None or radius is None:
            return
        if corridor:
            half_width = corridor[2]
            self.objects.append({"id": "exit-corridor", "type": "keepout", "net": "ground",
                                 "shape": "polygon", "layers": [layer], "purpose": "exit-corridor",
                                 "points": [[0, -half_width], [radius, -half_width],
                                            [radius, half_width], [0, half_width]], "prohibit": ["copperpour"]})
        if width is not None:
            self.objects.append({"id": "exit-trace", "type": "track", "net": "signal",
                                 "layer": layer, "width": float(width), "start": [0, 0], "end": [radius, 0]})


def _name(name):
    if not isinstance(name, str) or not re.fullmatch(NAME_PATTERN, name):
        raise RFError("a transition name starts with a letter or digit and uses only letters, "
                      "digits, '.', '_' and '-', at most 128 characters")
    return name


def make_artifact(recipe, name, *, review=None):
    """Build the saved form of a transition, identified by its name.

    A transition is netclass-agnostic and has no revision or lineage. It
    stores no timestamp: "last saved" is its file's modification time.
    Pass the live review of this recipe to reuse its validated payload.
    """
    if review is None:
        payload = generate_payload(recipe)
    else:
        if review["findings"]:
            raise RFError(review["findings"][0]["message"])
        payload = review["payload"]
        if payload is None:
            raise RFError("a valid transition is required")
    _name(name)
    params = recipe["parameters"]
    part = recipe["dependencies"]["base_part"]
    caps = ["native-vias", "net-copper-shapes", "layer-rule-areas",
            "native-tracks", "filled-vias"]
    if any(o.get("via_type") == "microvia" for o in payload["objects"]):
        caps.append("adjacent-microvia-stacks")
    artifact = {"schema": SCHEMA, "name": name,
                "kind": "rf-transition", "payload_schema": PAYLOAD_SCHEMA,
                "recipe": deepcopy(recipe), "payload": payload,
                "compatibility": {"part_id": part["part_id"], "part_sha256": part["sha256"],
                                  "mount": part["mount"], "side": part["side"],
                                  "copper_layer_count": params["copper_layer_count"]},
                "required_capabilities": sorted(caps)}
    artifact["hashes"] = {"payload": digest(payload), "recipe": digest(recipe),
                          "artifact": digest(artifact)}
    return artifact


def _supported_schema(value, prefix):
    return isinstance(value, str) and re.fullmatch(re.escape(prefix) + r"/3\.\d+", value)


def _validate_saved_payload(artifact):
    """Consume supported data independently of understanding its recipe."""
    payload = artifact["payload"]
    if payload.get("units") != "mm" or payload.get("coordinates") != "x-right-y-up-ccw":
        raise RFError("unsupported payload units or coordinate convention")
    anchors = payload.get("anchors")
    if payload.get("net_roles") != ["signal", "ground"] or not isinstance(anchors, dict) or set(anchors) != {"signal", "exit_direction_deg", "handoff"} or anchors["signal"] != [0, 0] or anchors["exit_direction_deg"] != 0:
        raise RFError("unsupported RF anchors or net roles")
    handoff = _point(anchors["handoff"], "handoff")
    _validate_pin_roles(payload.get("pin_roles"))
    compatibility = artifact["compatibility"]
    layers = copper_layers(compatibility["copper_layer_count"])
    roles = payload.get("layer_roles")
    side = compatibility["side"]
    if side not in ("front", "back") or compatibility["mount"] not in ("SMD", "PTH"):
        raise RFError("unsupported mount type or side")
    mount = layers[0] if side == "front" else layers[-1]
    if (not isinstance(roles, dict) or set(roles) != {"mount", "signal"} or
            not _is_layer(roles["mount"], [mount]) or not _is_layer(roles["signal"], layers[1:-1])):
        raise RFError("saved layer roles require the physical mount and inner exit layer")
    traces = [obj for obj in payload["objects"] if obj.get("type") == "track"]
    if len(traces) != 1 or traces[0].get("id") != "exit-trace":
        raise RFError("a saved transition carries exactly one exit trace")
    seen = set()
    for obj in payload["objects"]:
        identity = obj.get("id")
        if not isinstance(identity, str) or not identity or identity in seen:
            raise RFError("saved board objects require unique nonempty identities")
        seen.add(identity)
        if obj.get("net") not in payload["net_roles"]:
            raise RFError("saved object has an unknown net role")
        if obj.get("type") == "via":
            _point(obj["at"])
            via_layers(obj, layers)
        elif obj.get("type") == "copper":
            if (obj.get("shape") != "circle" or not _is_layer(obj.get("layer"), layers) or
                    (obj.get("purpose"), obj["net"]) not in
                    (("signal-overlay", "signal"), ("ground-disc", "ground"))):
                raise RFError("unsupported saved copper geometry")
            _point(obj["at"])
            number(obj["diameter"], "copper diameter", True)
        elif obj.get("type") == "keepout":
            if obj.get("shape") != "polygon" or obj.get("prohibit") != ["copperpour"]:
                raise RFError("unsupported keepout semantics")
            span = obj.get("layers")
            if not isinstance(span, list) or not span or any(not _is_layer(layer, layers) for layer in span):
                raise RFError("saved keepout requires physical copper layer numbers")
            points = obj.get("points")
            if not isinstance(points, list) or not 3 <= len(points) <= 10000:
                raise RFError("keepout requires 3–10000 polygon vertices")
            for point in points:
                _point(point)
            area = sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(points, points[1:] + points[:1]))
            if abs(area) < 1e-12:
                raise RFError("keepout polygon has no area")
        elif obj.get("type") == "track":
            if obj["net"] != "signal" or not _is_layer(obj.get("layer"), [roles["signal"]]):
                raise RFError("the exit trace must be signal copper on the exit layer")
            number(obj["width"], "exit trace width", True)
            if _point(obj["start"], "exit trace start") != [0, 0] or _point(obj["end"], "exit trace end") != handoff:
                raise RFError("the exit trace must run from the signal centre to the handoff")
        else:
            raise RFError("unsupported saved object type")


def validate_artifact(artifact, reopen=False):
    if not isinstance(artifact, dict) or not _supported_schema(artifact.get("schema"), "gppo.artifact") or artifact.get("payload_schema") != PAYLOAD_SCHEMA or artifact.get("kind") != "rf-transition":
        raise RFError("unsupported artifact envelope or RF payload schema")
    hashes = artifact.get("hashes", {})
    body = {k: v for k, v in artifact.items() if k != "hashes"}
    if hashes != {"payload": digest(artifact["payload"]), "recipe": digest(artifact["recipe"]), "artifact": digest(body)}:
        raise RFError("artifact integrity failure (payload, recipe or metadata)")
    if set(artifact.get("required_capabilities", [])) - CAPABILITIES:
        raise RFError("unsupported required native capability")
    if set(artifact) != {"schema", "name", "kind", "payload_schema", "recipe", "payload",
                         "compatibility", "required_capabilities", "hashes"}:
        raise RFError("unsupported artifact envelope fields")
    _name(artifact["name"])
    if set(artifact["compatibility"]) != {"part_id", "part_sha256", "mount", "side", "copper_layer_count"}:
        raise RFError("unsupported artifact compatibility fields")
    _validate_saved_payload(artifact)
    if reopen:
        expected = generate_payload(artifact["recipe"])
        if expected != artifact["payload"]:
            raise RFError("recipe does not reproduce the saved exact payload")
    return artifact


def load_artifact(path, reopen=False):
    try:
        artifact = json.loads(Path(path).read_text(encoding="utf-8"))
        return validate_artifact(artifact, reopen=reopen)
    except (OSError, ValueError, KeyError, TypeError) as error:
        if isinstance(error, RFError):
            raise
        raise RFError(f"cannot read RF transition: {error}") from error


def artifact_path(directory, name):
    """The one library file a transition of this name is saved in."""
    return Path(directory) / (_name(name) + FILE_SUFFIX)


def save_artifact(directory, artifact, overwrite=False):
    """Save a transition as ``<name>.gppo-rf.json`` in a library directory.

    Saving again under the same name replaces the file, but only when
    ``overwrite`` is true; otherwise RFExistsError is raised so a caller can
    ask first. Identical content leaves the file's bytes and modification
    time untouched. The file is written whole and put in place atomically.
    """
    validate_artifact(artifact, reopen=True)
    root = Path(directory)
    root.mkdir(parents=True, exist_ok=True)
    target = artifact_path(root, artifact["name"])
    data = canonical(artifact) + b"\n"
    if target.exists():
        if target.read_bytes() == data:
            return target
        if not overwrite:
            raise RFExistsError(f"a different transition named {artifact['name']} is already saved in this library")
    # Same-directory staging, so a failed write cannot expose a truncated file.
    staging = root / f".{artifact['name']}-{uuid.uuid4()}.tmp"
    try:
        with staging.open("xb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        if overwrite:
            staging.replace(target)
        else:
            try:
                os.link(staging, target)  # Exclusive: never replaces a concurrent save.
            except FileExistsError as error:
                raise RFExistsError(f"a transition named {artifact['name']} was saved meanwhile") from error
    finally:
        staging.unlink(missing_ok=True)
    return target


def list_library(directory):
    """One row per transition file in a library directory, for a listing UI.

    The directory itself is the catalog. Each row has ``name``, ``connector``
    (the footprint's part id), ``pin_type`` (``through-hole`` or ``SMD``), ``side`` (front or back),
    ``copper_layer_count``, ``exit_layer``, ``last_modified`` (the file's
    modification time, seconds since the epoch), ``path`` and ``error``. A
    file that cannot be loaded keeps its file name as ``name``, has ``None``
    for the transition fields and carries the reason in ``error``.
    """
    rows = []
    root = Path(directory)
    try:
        paths = [path for path in root.iterdir() if path.name.endswith(FILE_SUFFIX)]
    except FileNotFoundError:
        return rows
    for path in paths:
        row = {"name": path.name[:-len(FILE_SUFFIX)], "connector": None, "pin_type": None, "side": None,
               "copper_layer_count": None, "exit_layer": None, "last_modified": None,
               "path": str(path), "error": None}
        try:
            row["last_modified"] = path.stat().st_mtime
            artifact = load_artifact(path)
            if artifact["name"] != row["name"]:
                raise RFError(f"the file is named for {row['name']} but holds the transition {artifact['name']}")
            compatibility = artifact["compatibility"]
            row.update(connector=compatibility["part_id"],
                       pin_type="through-hole" if compatibility["mount"] == "PTH" else "SMD",
                       side=compatibility["side"],
                       copper_layer_count=compatibility["copper_layer_count"],
                       exit_layer=artifact["payload"]["layer_roles"]["signal"])
        except (OSError, RFError) as error:
            row["error"] = str(error)
        rows.append(row)
    return sorted(rows, key=lambda row: (row["name"].casefold(), row["name"]))


def capability_report(version):
    text = str(version)
    match = re.match(r"(\d+)\.(\d+)\.(\d+)", text)
    supported = bool(match and (10, 0, 0) <= tuple(map(int, match.groups())) <= (10, 0, 8))
    return {"runtime": text, "supported": supported,
            "capabilities": sorted(CAPABILITIES) if supported else [],
            "limitations": ["No impedance, electromagnetic or manufacturing qualification",
                            "Every via is copper plated shut; drill and aspect-ratio feasibility is not checked",
                            "Circular centered signal lands; through-hole pads must remove unused layers and keep start and end",
                            "Straight exit traces only",
                            "Native copper connectivity and fabrication require project review"]}
