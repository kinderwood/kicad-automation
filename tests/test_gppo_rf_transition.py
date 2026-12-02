"""Independent librarian RF authoring and native source-read integration tests."""

from copy import deepcopy
import ast
import hashlib
import importlib
import json
import math
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "plugins"))

from gppo_rf_transition import model as rf

try:
    import pcbnew
except ModuleNotFoundError:
    pcbnew = None


def smd_part():
    return {"part_id": "Approved:GPPO", "sha256": "a" * 64,
            "approval": "librarian-approved", "mount": "SMD", "side": "front",
            "signal_pad": "1", "ground_pad": "2", "signal_at": [0, 0],
            "signal_shape": "circle", "signal_land": 0.45, "signal_drill": None,
            "ground_annulus": {"inner_diameter": 1.27, "outer_diameter": 3.175},
            "ground_zone_connection": "solid"}


def pth_part():
    return {**smd_part(), "mount": "PTH", "signal_land": 0.508, "signal_drill": 0.381}


def wide_ring(recipe):
    """A through-via ring outside the ground pad, with larger vias.

    Most geometry tests use these round millimetre values rather than the
    mil defaults, which have their own test.
    """
    params = recipe["parameters"]
    params["trace_width"], params["ground_pour_gap"] = 0.25, 0.2
    params["antipads"].update(mount=1.1, exit=1.1)
    params["signal_pads"].update(exit=0.65, inner=0.55 if params["signal_via"] else None)
    if params["signal_via"] is not None:
        params["signal_via"] = {"diameter": 0.45, "drill": 0.2}
    params["ground_via"] = {"via_type": "through", "diameter": 0.6, "drill": 0.3,
                            "construction": None}
    params["ground_ring"] = {"radius": 2.0, "start_deg": 40.0, "end_deg": 320.0, "count": 9}
    return recipe


def resize(recipe, count, signal_layer):
    """Give a recipe another copper layer count, with no tuned copper."""
    params = recipe["parameters"]
    params.update(copper_layer_count=count, signal_layer=signal_layer)
    params["signal_pads"] = {"mount": None, "exit": None, "inner": None, "overrides": []}
    params["antipads"] = {"mount": 1.1, "exit": 1.1, "overrides": []}
    return list(range(1, count + 1))


def rehash(artifact):
    artifact.pop("hashes", None)
    artifact["hashes"] = {"payload": rf.digest(artifact["payload"]),
                          "recipe": rf.digest(artifact["recipe"]),
                          "artifact": rf.digest(artifact)}
    return artifact


def objects(payload, **match):
    return [o for o in payload["objects"] if all(o.get(k) == v for k, v in match.items())]


class RFRecipeTests(unittest.TestCase):
    def recipe(self):
        return wide_ring(rf.default_recipe(smd_part()))

    def pth_recipe(self):
        return wide_ring(rf.default_recipe(pth_part()))

    def test_cross_zero_endpoints_and_full_circle_exact_count(self):
        self.assertEqual(rf.arc_angles(310, 50, 5), [310, 335, 0, 25, 50])
        self.assertEqual(rf.arc_angles(0, 360, 4), [0, 90, 180, 270])
        self.assertEqual(rf.arc_angles(15, -345, 4), [15, 105, 195, 285])
        for start, end, count in [(0, 0, 4), (0, 720, 4), (0, 10, 1), (0, 10, True)]:
            with self.assertRaises(rf.RFError):
                rf.arc_angles(start, end, count)

    def test_midpoints_partial_arc_has_one_fewer_and_full_circle_keeps_count(self):
        self.assertEqual(rf.arc_midpoints(40, 320, 9), [57.5 + 35 * i for i in range(8)])
        self.assertEqual(rf.arc_midpoints(310, 50, 5), [322.5, 347.5, 12.5, 37.5])
        self.assertEqual(rf.arc_midpoints(0, 360, 4), [45, 135, 225, 315])
        self.assertEqual(rf.arc_midpoints(0, 360, 1), [180])
        with self.assertRaises(rf.RFError):
            rf.arc_midpoints(0, 10, 1)

    def test_deterministic_exact_saved_payload_and_roles(self):
        recipe = self.recipe()
        a = rf.make_artifact(recipe, "test-rf")
        b = rf.make_artifact(recipe, "test-rf")
        self.assertEqual(rf.canonical(a), rf.canonical(b))
        self.assertEqual(len(objects(a["payload"], type="via", net="ground")), 9)
        self.assertEqual({o["type"] for o in a["payload"]["objects"]}, {"via", "copper", "keepout", "track"})
        self.assertEqual(a["payload"]["layer_roles"], {"mount": 1, "signal": 3})
        self.assertEqual(a["hashes"]["payload"], hashlib.sha256(rf.canonical(a["payload"])).hexdigest())
        self.assertEqual((a["schema"], a["payload_schema"], a["recipe"]["schema"]),
                         ("gppo.artifact/3.0", "gppo.rf/3.0", "gppo.rf-recipe/5.0"))
        self.assertEqual(a["required_capabilities"],
                         ["adjacent-microvia-stacks", "filled-vias", "layer-rule-areas",
                          "native-tracks", "native-vias", "net-copper-shapes"])
        rf.validate_artifact(a, reopen=True)

    def test_every_via_is_copper_plated_shut_and_it_is_not_a_setting(self):
        for recipe in (self.recipe(), self.pth_recipe()):
            vias = objects(rf.generate_payload(recipe), type="via")
            self.assertTrue(vias)
            self.assertEqual({via["fill"] for via in vias}, {"copper"})
        for name in ("signal_via", "ground_via"):
            for field, value in (("treatment", "untreated"), ("fill", "copper"), ("fill", "none")):
                recipe = self.recipe()
                recipe["parameters"][name][field] = value
                with self.subTest(name=name, field=field), self.assertRaisesRegex(rf.RFError, "unsupported fields"):
                    rf.generate_payload(recipe)
        artifact = rf.make_artifact(self.recipe(), "fill")
        for change in ({"fill": "epoxy"}, {"fill": None}):
            bad = deepcopy(artifact)
            objects(bad["payload"], type="via")[0].update(change)
            with self.assertRaisesRegex(rf.RFError, "plated shut"):
                rf.validate_artifact(rehash(bad))

    def test_only_through_and_one_layer_microvia_exist(self):
        recipe = self.recipe()
        recipe["parameters"]["ground_via"]["via_type"] = "blind_buried"
        with self.assertRaisesRegex(rf.RFError, "through or microvia"):
            rf.generate_payload(recipe)
        layers = [1, 2, 3, 4]
        via = {"layers": [1, 3], "diameter": 0.45, "drill": 0.2, "fill": "copper"}
        for via_type, message in (("blind_buried", "only through and one-layer microvia"),
                                  ("microvia", "adjacent"), ("through", "entire board")):
            with self.subTest(via_type=via_type), self.assertRaisesRegex(rf.RFError, message):
                rf.via_layers({**via, "via_type": via_type}, layers)
        artifact = rf.make_artifact(self.recipe(), "types")
        objects(artifact["payload"], type="via", net="ground")[0]["via_type"] = "blind_buried"
        with self.assertRaisesRegex(rf.RFError, "only through and one-layer microvia"):
            rf.validate_artifact(rehash(artifact))

    def test_tangency_allowed_and_true_intrusion_blocked(self):
        corridor = [0, 3, 0.4]
        self.assertFalse(rf.circle_intrudes_corridor([2, 0.7], 0.3, corridor))
        self.assertTrue(rf.circle_intrudes_corridor([2, 0.699], 0.3, corridor))
        self.assertFalse(rf.circle_intrudes_corridor([3.3, 0], 0.3, corridor))
        recipe = self.recipe()
        recipe["parameters"]["ground_ring"].update(start_deg=310, end_deg=50, count=5)
        with self.assertRaisesRegex(rf.RFError, "intrudes"):
            rf.generate_payload(recipe)

    def test_exit_trace_handoff_and_corridor_stop_at_the_ring_radius(self):
        for recipe in (self.recipe(), self.pth_recipe()):
            recipe["parameters"]["ground_ring"]["radius"] = 2.25
            payload = rf.generate_payload(recipe)
            self.assertEqual(objects(payload, type="track"), [
                {"id": "exit-trace", "type": "track", "net": "signal", "layer": 3,
                 "width": 0.25, "start": [0, 0], "end": [2.25, 0]}])
            self.assertEqual(payload["anchors"],
                             {"signal": [0, 0], "exit_direction_deg": 0, "handoff": [2.25, 0]})
            corridor = objects(payload, purpose="exit-corridor")[0]
            self.assertEqual(corridor["layers"], [3])
            # Half-width is trace_width / 2 + ground_pour_gap; it ends at the trace end.
            self.assertEqual(corridor["points"],
                             [[0, -0.325], [2.25, -0.325], [2.25, 0.325], [0, 0.325]])

    def test_ground_land_may_be_tangent_to_the_corridor_but_not_inside(self):
        # Half-width 0.325 plus land radius 0.3: a land centred 0.625 from the
        # centreline touches the corridor edge.
        angle = math.degrees(math.asin(0.625 / 2.0))
        recipe = self.recipe()
        recipe["parameters"]["ground_ring"].update(start_deg=angle + 1e-7, end_deg=180, count=3)
        rf.generate_payload(recipe)
        recipe["parameters"]["ground_ring"]["start_deg"] = angle - 0.01
        with self.assertRaisesRegex(rf.RFError, "ground-0: ground pad/barrel/copper intrudes"):
            rf.generate_payload(recipe)
        # A land beyond the trace end is outside the corridor even on the axis:
        # the corridor stops at the ring radius.
        self.assertFalse(rf.circle_intrudes_corridor([2.3, 0], 0.3, [0, 2.0, 0.325]))
        self.assertTrue(rf.circle_intrudes_corridor([2.29, 0], 0.3, [0, 2.0, 0.325]))

    def test_smd_signal_stack_is_derived_from_mount_to_exit_at_any_depth(self):
        recipe = self.recipe()
        layers = resize(recipe, 8, 6)
        payload = rf.generate_payload(recipe)
        signal = objects(payload, type="via", net="signal")
        self.assertEqual([via["layers"] for via in signal],
                         [[a, b] for a, b in zip(layers[:5], layers[1:6])])
        self.assertEqual({(via["via_type"], tuple(via["at"])) for via in signal}, {("microvia", (0, 0))})
        recipe["parameters"]["signal_via"]["spans"] = [[1, 2]]
        with self.assertRaisesRegex(rf.RFError, "unsupported fields"):
            rf.generate_payload(recipe)

    def test_back_mount_stack_runs_upward_from_the_back_layer(self):
        recipe = wide_ring(rf.default_recipe({**smd_part(), "side": "back"}))
        resize(recipe, 6, 4)
        recipe["parameters"]["ground_via"].update(via_type="microvia", construction="stacked")
        payload = rf.generate_payload(recipe)
        self.assertEqual(payload["layer_roles"], {"mount": 6, "signal": 4})
        self.assertEqual([via["layers"] for via in objects(payload, type="via", net="signal")],
                         [[5, 6], [4, 5]])
        self.assertEqual({o["layers"][0] for o in objects(payload, purpose="antipad")},
                         {6, 5, 4})
        # Directly below the exit, further from the back mount side.
        self.assertEqual(objects(payload, purpose="ground-disc")[0]["layer"], 3)
        # The ring runs from the mount layer to the ground disc layer.
        self.assertEqual({tuple(via["layers"]) for via in objects(payload, type="via", net="ground")},
                         {(5, 6), (4, 5), (3, 4)})

    def test_straight_l3_m6_escape_omits_crossed_l3_segments(self):
        layers = [1, 2, 3, 4]
        # M5…M1 are crossed by the same +X corridor. Only L1–L2
        # segments remain; L2–L3 and L3–L4 must be explicitly absent.
        retained = [{"id": f"M{i}-L1-L2", "type": "via", "net": "ground",
                     "at": [i, 0], "diameter": 0.254, "drill": 0.127,
                     "via_type": "microvia", "layers": [1, 2], "fill": "copper"}
                    for i in range(1, 6)]
        rf.validate_ground_corridor(retained, layers, 3, [0, 6, 0.5])
        for span in [[2, 3], [3, 4]]:
            forbidden = {**retained[0], "layers": span}
            with self.assertRaisesRegex(rf.RFError, "intrudes"):
                rf.validate_ground_corridor(retained + [forbidden], layers, 3, [0, 6, 0.5])
        overlay = {"id": "unexpected-L3-overlay", "type": "copper", "net": "ground",
                   "at": [1, 0], "diameter": 0.3, "layer": 3}
        with self.assertRaisesRegex(rf.RFError, "intrudes"):
            rf.validate_ground_corridor(retained + [overlay], layers, 3, [0, 6, 0.5])

    def test_exit_layer_must_be_an_inner_layer_for_both_mount_types(self):
        for make in (self.recipe, self.pth_recipe):
            for count in (3, 4, 30):
                for layer in (1, count):
                    recipe = make()
                    resize(recipe, count, layer)
                    with self.subTest(mount=recipe["dependencies"]["base_part"]["mount"], layer=layer), \
                            self.assertRaisesRegex(rf.RFError, f"exit layer L{layer} is an outer layer; "
                                                   "routing on outer layers is never allowed"):
                        rf.generate_payload(recipe)
            # A two-layer board falls outside the contract.
            recipe = make()
            resize(recipe, 2, 2)
            with self.assertRaisesRegex(rf.RFError, "integer from 3 to 30"):
                rf.generate_payload(recipe)
            for layer in (2, 5):
                recipe = make()
                resize(recipe, 6, layer)
                rf.generate_payload(recipe)

    def test_ground_ring_extent_is_derived_never_chosen(self):
        # SMD pin: a microvia ring runs from the mount layer to the ground
        # disc layer, one below the exit.
        recipe = self.recipe()
        layers = resize(recipe, 8, 3)
        ground = recipe["parameters"]["ground_via"]
        ground.update(via_type="microvia", construction="stacked")
        payload = rf.generate_payload(recipe)
        ring = objects(payload, type="via", net="ground")
        self.assertEqual(objects(payload, purpose="ground-disc")[0]["layer"], 4)
        self.assertEqual({tuple(via["layers"]) for via in ring}, set(zip(layers[:3], layers[1:4])))
        self.assertEqual(len(ring), 9 * 3)
        # Every layer pair sits at the same nine positions.
        self.assertEqual(len({tuple(via["at"]) for via in ring}), 9)
        # Through-hole pin: microvias on every layer pair of the board.
        recipe = self.pth_recipe()
        layers = resize(recipe, 8, 3)
        recipe["parameters"]["ground_via"].update(via_type="microvia", construction="stacked")
        ring = objects(rf.generate_payload(recipe), type="via", net="ground")
        self.assertEqual({tuple(via["layers"]) for via in ring}, set(zip(layers, layers[1:])))
        # Through vias span the board for either pin.
        for make in (self.recipe, self.pth_recipe):
            recipe = make()
            layers = resize(recipe, 8, 3)
            ring = objects(rf.generate_payload(recipe), type="via", net="ground")
            self.assertEqual({(via["via_type"], tuple(via["layers"])) for via in ring},
                             {("through", (1, 8))})
        # There is no setting for the extent.
        recipe = self.recipe()
        recipe["parameters"]["ground_via"]["stop_layer"] = 2
        with self.assertRaisesRegex(rf.RFError, "unsupported fields \\['stop_layer'\\]"):
            rf.generate_payload(recipe)
        ground = self.recipe()["parameters"]["ground_via"]
        for change, message in (({"via_type": "microvia", "construction": "spiral"}, "stacked or staggered"),
                                ({"via_type": "microvia", "construction": None}, "stacked or staggered"),
                                ({"construction": "stacked"}, "must be null")):
            recipe = self.recipe()
            recipe["parameters"]["ground_via"] = {**ground, **change}
            with self.subTest(change=change), self.assertRaisesRegex(rf.RFError, message):
                rf.generate_payload(recipe)

    def test_staggered_ring_alternates_pairs_between_pattern_and_midpoints(self):
        recipe = self.pth_recipe()
        layers = resize(recipe, 6, 3)
        ground = recipe["parameters"]["ground_via"]
        ground.update(via_type="microvia", diameter=0.3, drill=0.1, construction="staggered")
        payload = rf.generate_payload(recipe)
        vias = objects(payload, type="via", net="ground")
        entered = rf.arc_angles(40, 320, 9)
        middle = rf.arc_midpoints(40, 320, 9)

        def angle(via):
            return round(math.degrees(math.atan2(via["at"][1], via["at"][0])) % 360, 6)
        for depth, pair in enumerate(zip(layers, layers[1:])):
            here = [via for via in vias if tuple(via["layers"]) == pair]
            # The entered pattern applies to the pair at the mount layer; a
            # partial arc of nine has eight midpoints.
            expected = middle if depth % 2 else entered
            self.assertEqual(sorted(angle(via) for via in here), sorted(expected), pair)
            self.assertEqual({round(math.hypot(*via["at"]), 9) for via in here}, {2.0})
        self.assertEqual(len(vias), 9 * 3 + 8 * 2)
        self.assertEqual(len({via["id"] for via in vias}), len(vias))
        # A full circle keeps the count at the midpoints. An SMD ring with the
        # exit on L2 has two pairs: L1–L2 and L2–L3.
        recipe = self.recipe()
        resize(recipe, 6, 2)
        recipe["parameters"]["ground_via"].update(via_type="microvia", diameter=0.3, drill=0.1,
                                                  construction="staggered")
        recipe["parameters"]["ground_ring"].update(start_deg=20, end_deg=380, count=5)
        full = objects(rf.generate_payload(recipe), type="via", net="ground")
        self.assertEqual(len(full), 5 + 5)
        self.assertEqual(sorted(angle(via) for via in full if via["layers"] == [2, 3]),
                         [56, 128, 200, 272, 344])
        # A midpoint land is held out of the exit corridor like any other.
        recipe["parameters"]["ground_ring"].update(start_deg=30, end_deg=390, count=6)
        with self.assertRaisesRegex(rf.RFError, "ground-m5-1: ground pad/barrel/copper intrudes"):
            rf.generate_payload(recipe)

    def test_ground_lands_may_be_tangent_never_overlapping_on_every_shared_layer(self):
        # Two positions 90° apart on radius 2: neighbours are 2·2·sin(45°) apart.
        chord = 2 * 2.0 * math.sin(math.radians(45))
        recipe = self.recipe()
        ground = recipe["parameters"]["ground_via"]
        recipe["parameters"]["ground_ring"].update(start_deg=90, end_deg=270, count=3)
        ground.update(diameter=chord - 1e-10, drill=0.3)
        rf.generate_payload(recipe)  # Tangent lands pass.
        ground["diameter"] = chord + 1e-6
        with self.assertRaisesRegex(rf.RFError, "ground via lands overlap"):
            rf.generate_payload(recipe)
        # Staggered: each set alone is clear, but on the shared layer the
        # midpoint lands fall between the entered ones, 45° apart. The SMD
        # ring with the exit on L2 has the pairs L1–L2 and
        # L2–L3, which share L2.
        recipe = self.recipe()
        resize(recipe, 6, 2)
        ground = recipe["parameters"]["ground_via"]
        recipe["parameters"]["ground_ring"].update(start_deg=90, end_deg=270, count=3)
        half = 2 * 2.0 * math.sin(math.radians(22.5))
        ground.update(via_type="microvia", drill=0.1, construction="stacked", diameter=half + 0.01)
        rf.generate_payload(recipe)  # Stacked: only the entered positions exist.
        ground["construction"] = "staggered"
        with self.assertRaisesRegex(rf.RFError, "L2: ground via lands overlap"):
            rf.generate_payload(recipe)
        ground["diameter"] = half - 1e-10
        rf.generate_payload(recipe)  # Tangent on the shared layer passes.
        recipe["parameters"]["tuned_ground_copper"] = {}
        with self.assertRaisesRegex(rf.RFError, "unsupported fields"):
            rf.generate_payload(recipe)

    def test_draft_shows_overlapping_ground_lands_and_an_obstructed_exit(self):
        recipe = rf.default_recipe(pth_part())
        ground = recipe["parameters"]["ground_via"]
        ground.update(via_type="through", construction=None, diameter=0.66, drill=0.3)
        review = rf.review_draft(recipe)
        self.assertIsNone(review["payload"])
        by_code = {finding["code"]: finding for finding in review["findings"]}
        self.assertEqual(by_code["ground-land-overlap"]["targets"][0], "ground_ring.count")
        self.assertEqual(by_code["exit-corridor"]["targets"][0], "ground_ring.start_deg")
        corridor = by_code["exit-corridor"]
        self.assertAlmostEqual(corridor["value_deg"], 30.0)
        self.assertAlmostEqual(corridor["limit_deg"], math.degrees(math.asin(0.6602 / 1.11125)))
        drawn = review["geometry"]
        self.assertEqual(len(objects(drawn, type="via", net="ground", diameter=0.66)), 11)
        self.assertTrue(objects(drawn, purpose="exit-corridor"))
        with self.assertRaisesRegex(rf.RFError, "ground via lands overlap"):
            rf.generate_payload(recipe)
        with self.assertRaisesRegex(rf.RFError, "ground via lands overlap"):
            rf.make_artifact(recipe, "reviewed", review=review)
        ground["diameter"] = 0.36
        review = rf.review_draft(recipe)
        self.assertEqual(review["findings"], [])
        self.assertEqual(review["geometry"]["objects"], review["payload"]["objects"])
        self.assertEqual(review["warnings"][0]["code"], "annular-ring")
        self.assertEqual(review["warnings"][0]["hole_type"], "drilled")
        self.assertEqual(review["warnings"][0]["targets"], ("ground_via.diameter", "ground_via.drill"))
        self.assertEqual(rf.make_artifact(recipe, "reviewed", review=review), rf.make_artifact(recipe, "reviewed"))

    def test_draft_keeps_drawable_shapes_when_fields_are_missing(self):
        recipe = rf.default_recipe(smd_part())
        params = recipe["parameters"]
        params["signal_via"]["drill"] = None
        params["ground_via"]["diameter"] = None
        params["antipads"]["mount"] = None
        params["ground_pour_gap"] = None
        review = rf.review_draft(recipe)
        self.assertIsNone(review["payload"])
        targets = {target for finding in review["findings"] for target in finding["targets"]}
        self.assertEqual(targets, {"signal_via.drill", "ground_via.diameter", "antipads.mount", "ground_pour_gap"})
        drawn = review["geometry"]
        self.assertEqual(drawn["ring_pitch"], 30)
        self.assertEqual(drawn["ring_pitch"], rf.arc_pitch(30, 330, 11))
        self.assertIsNone(drawn["channel_width"])
        self.assertEqual(len(objects(drawn, type="via", net="signal", drill=None)), 2)
        self.assertTrue(objects(drawn, type="via", net="ground", diameter=None))
        self.assertEqual([obj["layers"] for obj in objects(drawn, purpose="antipad")], [[2], [3]])
        self.assertTrue(objects(drawn, type="track"))
        self.assertFalse(objects(drawn, purpose="exit-corridor"))
        self.assertFalse(objects(drawn, purpose="ground-disc"))

    def test_draft_layer_rows_follow_physical_roles_and_inheritance(self):
        part = {**smd_part(), "side": "back"}
        recipe = rf.default_recipe(part, copper_layer_count=6, signal_layer=3)
        params = recipe["parameters"]
        params["signal_pads"].update(inner=0.5, overrides=[{"layer": 4, "diameter": None}])
        params["antipads"]["overrides"] = [{"layer": 4, "diameter": 1.2}]
        params["clock_deg"] = 27.0
        review = rf.review_draft(recipe)
        self.assertEqual(review["findings"], [])
        self.assertEqual(rf.override_layers(part, 6, 3), (4, 5))
        rows = {row["layer"]: row for row in review["geometry"]["layers"]}
        self.assertEqual((rows[5]["tuned"], rows[4]["tuned"]), (0.5, None))
        self.assertEqual((rows[5]["antipad"], rows[4]["antipad"]), (1.0922, 1.2))
        self.assertEqual(rows[5]["tuned_target"], "signal_pads.overrides.5")
        self.assertEqual(rows[3]["antipad_target"], "antipads.exit")
        self.assertEqual(rows[6]["tuned_target"], "signal_pads.mount")
        self.assertEqual(rows[2]["base"], 2 * 1.11125 + 0.254)
        self.assertIsNone(rows[2]["tuned_target"])
        self.assertIsNone(rows[1]["antipad_target"])
        artifact = rf.make_artifact(recipe, "historical-clock")
        self.assertEqual(rf.validate_artifact(artifact, reopen=True)["payload"]["default_clock_deg"], 27.0)
        self.assertEqual(artifact["payload"]["anchors"]["exit_direction_deg"], 0)

    def test_omission_never_shrinks_base_or_via(self):
        recipe = self.recipe()
        recipe["parameters"]["signal_pads"].update(exit=None, inner=None)
        payload = rf.generate_payload(recipe)
        self.assertFalse(objects(payload, purpose="signal-overlay"))
        recipe["parameters"]["signal_pads"]["inner"] = 0.3
        with self.assertRaisesRegex(rf.RFError, "cannot shrink"):
            rf.generate_payload(recipe)

    def test_smd_antipads_run_from_mount_layer_to_exit_layer_only(self):
        recipe = self.recipe()
        payload = rf.generate_payload(recipe)
        self.assertEqual([o["layers"] for o in objects(payload, purpose="antipad")],
                         [[1], [2], [3]])
        recipe["parameters"]["antipads"]["overrides"] = [{"layer": 4, "diameter": 1.1}]
        with self.assertRaises(rf.RFError):
            rf.generate_payload(recipe)
        recipe = self.recipe()
        recipe["parameters"]["antipad_span"] = [1, 4]
        with self.assertRaisesRegex(rf.RFError, "unsupported fields"):
            rf.generate_payload(recipe)
        # No signal copper where there is no antipad.
        recipe = self.recipe()
        recipe["parameters"]["signal_pads"]["overrides"] = [{"layer": 4, "diameter": 0.6}]
        with self.assertRaisesRegex(rf.RFError, "ineligible|beyond"):
            rf.generate_payload(recipe)

    def test_antipad_dimensions_and_gap(self):
        recipe = self.recipe()
        recipe["parameters"]["antipads"]["exit"] = 0.7
        with self.assertRaisesRegex(rf.RFError, "ground-pour gap"):
            rf.generate_payload(recipe)
        recipe = self.recipe()
        recipe["parameters"]["antipads"]["mount"] = 3.5
        with self.assertRaisesRegex(rf.RFError, "intrudes on L1 antipad"):
            rf.generate_payload(recipe)
        for radius in [0.1, 1, 100]:
            points = rf._circle_points([0, 0], radius)
            self.assertLessEqual(max(math.hypot(*point) for point in points) - radius, rf.TOLERANCE_MM + 1e-9)
            # Circumscribed edges remain outside the exact circular antipad.
            for a, b in zip(points, points[1:] + points[:1]):
                cross = abs(a[0] * b[1] - a[1] * b[0])
                self.assertGreaterEqual(cross / math.dist(a, b), radius - 1e-9)

    def test_smd_ground_disc_sits_directly_below_the_exit_layer(self):
        recipe = self.recipe()
        payload = rf.generate_payload(recipe)
        self.assertEqual(objects(payload, purpose="ground-disc"), [
            {"id": "ground-disc", "type": "copper", "shape": "circle", "purpose": "ground-disc",
             "net": "ground", "at": [0, 0], "layer": 4, "diameter": 4.6}])
        # It is solid ground: no antipad opens that layer.
        self.assertFalse([o for o in objects(payload, purpose="antipad") if 4 in o["layers"]])
        resize(recipe, 6, 2)
        self.assertEqual(objects(rf.generate_payload(recipe), purpose="ground-disc")[0]["layer"], 3)
        # A through-hole pin has no ground disc: its barrel passes every layer.
        self.assertFalse(objects(rf.generate_payload(self.pth_recipe()), purpose="ground-disc"))

    def test_ground_disc_not_tied_to_the_ground_pad_is_a_warning(self):
        # Ground pad annulus: radius 0.635 to 1.5875. The default ring is
        # via-in-pad, so its lands tie the disc to the pad.
        def codes(recipe):
            return [w["code"] for w in rf.recipe_warnings(recipe) if w["code"] != "annular-ring"]
        recipe = rf.default_recipe(smd_part())
        self.assertEqual(codes(recipe), [])
        ring = recipe["parameters"]["ground_ring"]
        land = recipe["parameters"]["ground_via"]["diameter"] / 2
        # A land that overlaps the pad's outer edge still ties it.
        ring["radius"] = 1.5875 + land - 0.001
        self.assertEqual(codes(recipe), [])
        # Tangent to the outer edge or beyond it: the disc relies on the flood.
        for radius in (1.5875 + land, 2.0):
            ring["radius"] = radius
            warnings = [w for w in rf.recipe_warnings(recipe) if w["code"] != "annular-ring"]
            self.assertEqual([(w["code"], w["subject"]) for w in warnings],
                             [("ground-disc-not-tied-to-pad", "ground disc")], radius)
            self.assertIn("relies on the board's flood", warnings[0]["message"])
        # The same holds for through vias, and it never blocks.
        self.assertEqual(codes(self.recipe()), ["ground-disc-not-tied-to-pad"])
        rf.make_artifact(self.recipe(), "untied")
        # A through-hole pin has no disc, so there is nothing to warn about.
        self.assertEqual(codes(self.pth_recipe()), [])

    def test_unsupported_and_incomplete_recipe_blocks(self):
        cases = []
        recipe = self.recipe()
        recipe["parameters"]["embedded_python"] = "do_something()"
        cases.append(recipe)
        recipe = self.recipe()
        recipe["parameters"]["ground_ring"]["radius"] = float("nan")
        cases.append(recipe)
        cases.append(rf.default_recipe())
        recipe = self.recipe()
        del recipe["parameters"]["trace_width"]
        cases.append(recipe)
        recipe = self.recipe()
        del recipe["parameters"]["ground_via"]["construction"]
        cases.append(recipe)
        recipe = self.recipe()
        recipe["schema"] = "gppo.rf-recipe/2.0"
        cases.append(recipe)
        recipe = self.recipe()
        recipe["dependencies"]["base_part"]["signal_drill"] = 0.2
        cases.append(recipe)
        for recipe in cases:
            with self.assertRaises(rf.RFError):
                rf.generate_payload(recipe)

    def test_pth_lands_only_on_outer_and_exit_layers_and_antipads_on_every_layer(self):
        recipe = self.pth_recipe()
        layers = resize(recipe, 6, 3)
        params = recipe["parameters"]
        self.assertIsNone(params["signal_via"])
        payload = rf.generate_payload(recipe)
        self.assertFalse(objects(payload, type="via", net="signal"))
        self.assertEqual([o["layers"] for o in objects(payload, purpose="antipad")], [[l] for l in layers])
        # Gap 0.2. Land layers (outers and the exit) must clear the 0.508 land;
        # other inner layers carry the bare 0.381 barrel only.
        for layer, passes, blocks in ((1, 0.908, 0.907), (6, 0.908, 0.907),
                                      (3, 0.908, 0.907), (2, 0.781, 0.780),
                                      (4, 0.781, 0.780), (5, 0.781, 0.780)):
            for diameter, valid in ((passes, True), (blocks, False)):
                settings = {"mount": 1.1, "exit": 1.1, "overrides": []}
                if layer == 1:
                    settings["mount"] = diameter
                elif layer == 3:
                    settings["exit"] = diameter
                else:
                    settings["overrides"] = [{"layer": layer, "diameter": diameter}]
                params["antipads"] = settings
                if valid:
                    rf.generate_payload(recipe)
                else:
                    with self.subTest(layer=layer), self.assertRaisesRegex(rf.RFError, "antipad must include"):
                        rf.generate_payload(recipe)
        params["antipads"] = {"mount": 1.1, "exit": 1.1, "overrides": []}
        # Overlay copper: never smaller than the land where one exists; on a
        # bare-barrel layer it is a tuning disc that must exceed the hole.
        params["signal_pads"]["exit"] = 0.5
        with self.assertRaisesRegex(rf.RFError, "L3: tuned copper cannot shrink"):
            rf.generate_payload(recipe)
        params["signal_pads"]["exit"] = 0.508
        self.assertFalse(objects(rf.generate_payload(recipe), purpose="signal-overlay"))
        params["signal_pads"]["exit"] = None
        params["signal_pads"]["overrides"] = [{"layer": 4, "diameter": 0.381}]
        with self.assertRaisesRegex(rf.RFError, "L4: tuned copper must exceed the plated signal hole"):
            rf.generate_payload(recipe)
        params["signal_pads"]["overrides"] = [{"layer": 4, "diameter": 0.45}]
        self.assertEqual([o["id"] for o in objects(rf.generate_payload(recipe), purpose="signal-overlay")],
                         ["signal-copper-4"])
        params["signal_via"] = {"diameter": 0.45, "drill": 0.2}
        with self.assertRaisesRegex(rf.RFError, "signal_via must be null"):
            rf.generate_payload(recipe)

    def test_annular_ring_under_the_hole_type_limit_is_a_warning_not_a_block(self):
        def rings(recipe):
            return [(w["subject"], w["value_mm"], w["limit_mm"])
                    for w in rf.recipe_warnings(recipe) if w["code"] == "annular-ring"]
        # Microvias: 2.5 mil (0.0635 mm). A ring exactly at the limit, such as
        # the 5 mil drill / 10 mil pad default, does not warn.
        recipe = rf.default_recipe(smd_part())
        review = rf.review_recipe(recipe)
        self.assertEqual(review["payload"], rf.generate_payload(recipe))
        self.assertEqual(rf.recipe_warnings(recipe), review["warnings"])
        self.assertEqual(review["warnings"], [])
        for mil in (4, 6, 7.5, 8, 10, 12.5):  # Exact-limit rings at other mil sizes.
            exact = rf.default_recipe(smd_part())
            exact["parameters"]["signal_via"] = {"drill": mil * 0.0254, "diameter": (mil + 5) * 0.0254}
            exact["parameters"]["ground_via"].update(drill=mil * 0.0254, diameter=(mil + 5) * 0.0254)
            self.assertEqual(rings(exact), [], mil)
        recipe["parameters"]["signal_via"]["diameter"] = 0.2539
        self.assertEqual(rf.recipe_warnings(recipe), [
            {"code": "annular-ring", "subject": "signal via", "value_mm": 0.06345, "limit_mm": 0.0635,
             "message": "signal via: annular ring 0.06345 mm is under the 0.0635 mm (2.5 mil) "
                        "limit for a microvia"}])
        recipe = rf.default_recipe(smd_part())
        recipe["parameters"]["ground_via"]["diameter"] = 0.25
        self.assertEqual(rings(recipe), [("ground via", 0.0615, 0.0635)])
        # A tuning disc is measured against the microvia it surrounds.
        recipe = rf.default_recipe(smd_part())
        recipe["parameters"]["signal_via"] = {"drill": 0.5, "diameter": 0.56}
        recipe["parameters"]["signal_pads"].update(inner=0.6, exit=0.65)
        self.assertEqual(rings(recipe), [("signal via", 0.03, 0.0635), ("signal copper L2", 0.05, 0.0635)])
        # Mechanically drilled holes: 5 mil (0.127 mm). Through ground vias:
        recipe = self.recipe()
        self.assertEqual(rings(recipe), [])
        recipe["parameters"]["ground_via"].update(diameter=0.554, drill=0.3)
        self.assertEqual(rings(recipe), [])  # Exactly 5 mil.
        recipe["parameters"]["ground_via"]["diameter"] = 0.55
        self.assertEqual(rings(recipe), [("ground via", 0.125, 0.127)])
        # The same 0.125 mm ring on a microvia is well inside its 2.5 mil limit.
        recipe = self.recipe()
        recipe["parameters"]["ground_via"].update(via_type="microvia", construction="stacked",
                                                  diameter=0.55, drill=0.3)
        self.assertEqual(rings(recipe), [])
        # The transition check excludes the footprint's existing annulus.
        recipe = self.pth_recipe()
        self.assertEqual(rf.recipe_warnings(recipe), [])
        # Tuning discs around the barrel, on a land layer (the L3 exit) and
        # on an inner layer with no connection (L2), use the drilled limit.
        recipe["parameters"]["signal_pads"].update(inner=0.5, exit=0.6)
        self.assertEqual(rings(recipe), [("signal copper L2", 0.0595, 0.127),
                                         ("signal copper L3", 0.1095, 0.127)])
        recipe["parameters"]["signal_pads"].update(inner=0.635, exit=0.7)
        recipe["parameters"]["antipads"].update(mount=1.2, exit=1.2)
        self.assertEqual(rings(recipe), [])
        recipe["dependencies"]["base_part"]["signal_land"] = 0.635
        self.assertEqual(rf.recipe_warnings(recipe), [])
        # Warnings never change the payload or block publication; blocks still raise.
        warned = rf.default_recipe(smd_part())
        warned["parameters"]["signal_via"]["diameter"] = 0.25
        self.assertTrue(rf.recipe_warnings(warned))
        rf.make_artifact(warned, "warned")
        warned["parameters"]["signal_via"]["drill"] = 0.25
        with self.assertRaisesRegex(rf.RFError, "via diameter must exceed drill"):
            rf.recipe_warnings(warned)

    def test_defaults_are_five_mil_microvias_with_the_ground_ring_in_the_pad(self):
        for part in (smd_part(), pth_part()):
            recipe = rf.default_recipe(part)
            params = recipe["parameters"]
            # 5 mil drill and 10 mil pad, stored as exact millimetres.
            self.assertEqual(params["ground_via"], {"via_type": "microvia", "diameter": 0.254,
                                                    "drill": 0.127, "construction": "stacked"})
            self.assertEqual(params["signal_via"],
                             None if part["mount"] == "PTH" else {"diameter": 0.254, "drill": 0.127})
            # Via-in-pad: the mid-radius of the 0.635–1.5875 mm ground annulus.
            self.assertEqual(params["ground_ring"],
                             {"radius": 1.11125, "start_deg": 30.0, "end_deg": 330.0, "count": 11})
            # The remaining defaults are mil values too: 10 mil trace, 8 mil
            # gap, 43 mil antipads, a 25 mil exit land.
            pth = part["mount"] == "PTH"
            self.assertEqual((params["trace_width"], params["ground_pour_gap"]), (0.254, 0.2032))
            self.assertEqual(params["antipads"], {"mount": 1.0922, "exit": 1.0922, "overrides": []})
            self.assertEqual(params["signal_pads"],
                             {"mount": None, "exit": 0.635, "inner": None, "overrides": []})
            review = rf.review_recipe(recipe)
            corridor = objects(review["payload"], purpose="exit-corridor")[0]
            self.assertEqual(corridor["points"][2], [1.11125, 0.3302])
            # A 10 mil pad on a 5 mil drill is exactly the 2.5 mil microvia
            # limit, so the defaults themselves raise no warning.
            self.assertEqual(review["warnings"], [])
            self.assertEqual(review["payload"]["anchors"]["handoff"], [1.11125, 0])
            # The same pattern also validates as a staggered ring.
            params["ground_via"]["construction"] = "staggered"
            rf.generate_payload(recipe)
        self.assertEqual(rf.ground_ring_default_radius(), 1.11125)
        self.assertEqual(rf.default_recipe()["parameters"]["ground_ring"]["radius"], 1.11125)
        wide = {**smd_part(), "ground_annulus": {"inner_diameter": 2.0, "outer_diameter": 4.0}}
        self.assertEqual(rf.default_recipe(wide)["parameters"]["ground_ring"]["radius"], 1.5)

    def test_pth_starting_pattern_uses_mount_and_shared_exit_antipads(self):
        for side, mount, opposite in (("front", 1, 6), ("back", 6, 1)):
            with self.subTest(side=side):
                part = {**pth_part(), "side": side}
                recipe = rf.default_recipe(part, copper_layer_count=6, signal_layer=3)
                params = recipe["parameters"]
                params["antipads"].update(mount=1.25, exit=1.4)
                payload = rf.generate_payload(recipe)
                rings = {o["layers"][0]: o["points"] for o in objects(payload, purpose="antipad")}
                self.assertEqual(set(rings), set(range(1, 7)))
                self.assertNotEqual(rings[mount], rings[3])
                self.assertTrue(all(rings[layer] == rings[3] for layer in rings if layer != mount))
                self.assertEqual([o["layer"] for o in objects(payload, purpose="signal-overlay")], [3])
                params["signal_pads"].update(inner=0.6, overrides=[{"layer": 2, "diameter": None}])
                payload = rf.generate_payload(recipe)
                tuned = {o["layer"]: o["diameter"] for o in objects(payload, purpose="signal-overlay")}
                self.assertEqual(tuned, {3: 0.635, 4: 0.6, 5: 0.6})
                self.assertNotIn(opposite, tuned)

    def test_stackup_identity_is_the_copper_layer_count(self):
        part = smd_part()
        # One inspected part serves any layer count: nothing in it names a stackup.
        self.assertNotIn("inspection_stackup", part)
        for count, exit_layer in ((3, 2), (5, 4), (30, 2), (30, 29)):
            with self.subTest(count=count, exit_layer=exit_layer):
                recipe = rf.default_recipe(part)
                resize(recipe, count, exit_layer)
                artifact = rf.make_artifact(recipe, f"layers-{count}")
                self.assertEqual(artifact["compatibility"]["copper_layer_count"], count)
                self.assertEqual(artifact["payload"]["layer_roles"]["signal"], exit_layer)
                self.assertNotIn("stackup", artifact["compatibility"])
                rf.validate_artifact(artifact, reopen=True)
        recipe = rf.default_recipe(part)
        recipe["parameters"]["signal_layer"] = "In2.Cu"
        with self.assertRaises(rf.RFError):
            rf.generate_payload(recipe)
        for count in (2, 31, "4", 4.0, True):
            with self.subTest(count=count), self.assertRaisesRegex(rf.RFError, "integer from 3 to 30"):
                rf.copper_layers(count)
            artifact["compatibility"]["copper_layer_count"] = count
            with self.subTest(count=count), self.assertRaisesRegex(rf.RFError, "integer from 3 to 30"):
                rf.validate_artifact(rehash(artifact))

    def test_signal_copper_plus_gap_cannot_reach_the_footprint_ground_pad(self):
        part = pth_part()
        part["ground_annulus"] = {"inner_diameter": 1.2, "outer_diameter": 3.175}
        recipe = wide_ring(rf.default_recipe(part))
        rf.generate_payload(recipe)  # Signal land + gap fits inside the annular bore.
        recipe["parameters"]["signal_pads"]["mount"] = 1.5
        recipe["parameters"]["antipads"]["mount"] = 1.9
        with self.assertRaisesRegex(rf.RFError, "L1: signal copper or required gap reaches the footprint ground pad"):
            rf.make_artifact(recipe, "shorted")
        # Tangency at the required ground clearance is accepted.
        recipe["parameters"]["signal_pads"]["mount"] = 0.8
        rf.generate_payload(recipe)
        recipe["parameters"]["signal_pads"]["mount"] = 0.801
        with self.assertRaisesRegex(rf.RFError, "reaches the footprint ground pad"):
            rf.generate_payload(recipe)
        self.assertEqual(recipe["dependencies"]["base_part"], part)
        # The ground pad is mount-side copper only: other layers are unaffected.
        recipe["parameters"]["signal_pads"].update(mount=None, overrides=[{"layer": 4, "diameter": 1.5}])
        recipe["parameters"]["antipads"]["overrides"] = [{"layer": 4, "diameter": 1.9}]
        rf.generate_payload(recipe)

    def test_base_part_needs_one_solid_annular_ground_pad(self):
        for change, message in (
                ({"ground_pad": "1"}, "must be distinct"),
                ({"ground_pad": ""}, "must be distinct"),
                ({"ground_annulus": None}, "expected an object"),
                ({"ground_annulus": {"inner_diameter": 3.2, "outer_diameter": 3.175}}, "invalid annular"),
                ({"ground_annulus": {"inner_diameter": 1.27, "outer_diameter": 3.175, "at": [0, 0]}},
                 "unsupported fields"),
                ({"ground_zone_connection": "thermal"}, "solid zone connection"),
                ({"ground_zone_connection": None}, "solid zone connection")):
            for part in (smd_part(), pth_part()):
                recipe = rf.default_recipe({**part, **change})
                with self.subTest(change=change, mount=part["mount"]), self.assertRaisesRegex(rf.RFError, message):
                    rf.generate_payload(recipe)

    def test_transition_is_netclass_agnostic_and_has_no_revision_or_lineage(self):
        recipe = self.recipe()
        self.assertNotIn("netclasses", recipe["parameters"])
        a = rf.make_artifact(recipe, "launch")
        self.assertEqual(set(a), {"schema", "name", "kind", "payload_schema", "recipe", "payload",
                                  "compatibility", "required_capabilities", "hashes"})
        self.assertEqual(a["name"], "launch")
        self.assertEqual(a["compatibility"], {"part_id": "Approved:GPPO", "part_sha256": "a" * 64,
                                              "mount": "SMD", "side": "front", "copper_layer_count": 4})
        self.assertEqual(set(a["hashes"]), {"payload", "recipe", "artifact"})
        for name in ("clone_artifact", "revise_artifact", "publish_bundle", "pin"):
            self.assertFalse(hasattr(rf, name), name)
        recipe["parameters"]["netclasses"] = ["RF"]
        with self.assertRaisesRegex(rf.RFError, "unsupported fields \\['netclasses'\\]"):
            rf.generate_payload(recipe)
        for field, value in (("revision", 1), ("artifact_id", "launch"), ("provenance", {}), ("saved", "now")):
            bad = deepcopy(a)
            bad[field] = value
            with self.subTest(field=field), self.assertRaisesRegex(rf.RFError, "envelope fields"):
                rf.validate_artifact(rehash(bad))
        bad = deepcopy(a)
        bad["compatibility"]["netclasses"] = ["RF"]
        with self.assertRaisesRegex(rf.RFError, "compatibility fields"):
            rf.validate_artifact(rehash(bad))
        for name in ("", "has space", "../escape", "a/b", ".hidden", "x" * 129, None, 7):
            with self.subTest(name=name), self.assertRaisesRegex(rf.RFError, "transition name"):
                rf.make_artifact(self.recipe(), name)
        with self.assertRaises(TypeError):
            rf.make_artifact(self.recipe())  # The name is required.

    def test_save_by_name_replaces_only_on_request_and_is_atomic(self):
        a = rf.make_artifact(self.recipe(), "library-rf")
        changed = deepcopy(a["recipe"])
        changed["parameters"]["ground_ring"]["radius"] = 2.2
        different = rf.make_artifact(changed, "library-rf")
        with tempfile.TemporaryDirectory() as temporary:
            library = Path(temporary) / "rf"
            path = rf.save_artifact(library, a)
            # One JSON file named from the transition name; no catalog file.
            self.assertEqual(path, library / "library-rf.gppo-rf.json")
            self.assertEqual(path, rf.artifact_path(library, "library-rf"))
            self.assertEqual([p.name for p in library.iterdir()], ["library-rf.gppo-rf.json"])
            self.assertEqual(rf.load_artifact(path, reopen=True), a)
            # Saving identical content leaves bytes and mtime untouched,
            # with or without the overwrite flag.
            os.utime(path, ns=(1_000_000_000, 1_000_000_000))
            before = path.read_bytes()
            for overwrite in (False, True):
                self.assertEqual(rf.save_artifact(library, a, overwrite=overwrite), path)
                self.assertEqual((path.read_bytes(), path.stat().st_mtime_ns), (before, 1_000_000_000))
            # Different content under the same name is refused until the
            # caller asks to overwrite; nothing is changed by the refusal.
            with self.assertRaises(rf.RFExistsError) as refused:
                rf.save_artifact(library, different)
            self.assertIsInstance(refused.exception, rf.RFError)
            self.assertEqual((path.read_bytes(), path.stat().st_mtime_ns), (before, 1_000_000_000))
            self.assertEqual(rf.save_artifact(library, different, overwrite=True), path)
            self.assertEqual(rf.load_artifact(path, reopen=True), different)
            self.assertGreater(path.stat().st_mtime_ns, 1_000_000_000)
            # No staging file is left behind, and a failed save leaves the
            # saved transition intact.
            self.assertEqual([p.name for p in library.iterdir()], ["library-rf.gppo-rf.json"])
            saved = path.read_bytes()
            broken = deepcopy(a)
            broken["payload"]["objects"].pop()
            with self.assertRaises(rf.RFError):
                rf.save_artifact(library, broken, overwrite=True)
            self.assertEqual(path.read_bytes(), saved)
            self.assertEqual([p.name for p in library.iterdir()], ["library-rf.gppo-rf.json"])
            # Duplicate: load, give a new name, save.
            loaded = rf.load_artifact(path, reopen=True)
            copy = rf.make_artifact(loaded["recipe"], "library-rf-copy")
            self.assertEqual(rf.save_artifact(library, copy).name, "library-rf-copy.gppo-rf.json")
            self.assertEqual(copy["payload"], loaded["payload"])
            self.assertNotEqual(copy["hashes"]["artifact"], loaded["hashes"]["artifact"])

    def test_library_listing_scans_the_directory_one_row_per_transition(self):
        with tempfile.TemporaryDirectory() as temporary:
            library = Path(temporary)
            self.assertEqual(rf.list_library(library / "missing"), [])
            self.assertEqual(rf.list_library(library), [])
            smd_recipe = self.recipe()
            smd_recipe["dependencies"]["base_part"]["side"] = "back"
            smd = rf.save_artifact(library, rf.make_artifact(smd_recipe, "b-smd"))
            recipe = self.pth_recipe()
            resize(recipe, 6, 4)
            pth = rf.save_artifact(library, rf.make_artifact(recipe, "A-through"))
            os.utime(smd, ns=(5_000_000_000, 5_000_000_000))
            os.utime(pth, ns=(7_500_000_000, 7_500_000_000))
            (library / "broken.gppo-rf.json").write_text("{not json")
            tampered = json.loads(smd.read_text())
            tampered["name"] = "renamed-inside"
            (library / "tampered.gppo-rf.json").write_text(json.dumps(tampered))
            misnamed = rf.make_artifact(self.recipe(), "other-name")
            (library / "misnamed.gppo-rf.json").write_bytes(rf.canonical(misnamed))
            (library / "notes.txt").write_text("not a transition")
            (library / "manifest.json").write_text("{}")
            rows = rf.list_library(library)
            self.assertEqual([row["name"] for row in rows],
                             ["A-through", "b-smd", "broken", "misnamed", "tampered"])
            self.assertEqual(set(rows[0]), {"name", "connector", "pin_type", "side", "copper_layer_count",
                                            "exit_layer", "last_modified", "path", "error"})
            self.assertEqual(rows[0], {
                "name": "A-through", "connector": "Approved:GPPO", "pin_type": "through-hole", "side": "front",
                "copper_layer_count": 6, "exit_layer": 4, "last_modified": 7.5,
                "path": str(pth), "error": None})
            self.assertEqual(rows[1], {
                "name": "b-smd", "connector": "Approved:GPPO", "pin_type": "SMD", "side": "back",
                "copper_layer_count": 4, "exit_layer": 3, "last_modified": 5.0,
                "path": str(smd), "error": None})
            # Files that fail to load are listed with the reason.
            for row, message in zip(rows[2:], ("cannot read RF transition", "holds the transition other-name",
                                               "integrity failure")):
                self.assertIn(message, row["error"])
                self.assertEqual((row["connector"], row["pin_type"], row["side"],
                                  row["copper_layer_count"], row["exit_layer"]),
                                 (None, None, None, None, None))
                self.assertIsNotNone(row["last_modified"])
            # "Last saved" is the file's own modification time: nothing in
            # the artifact records one.
            self.assertNotIn("7.5", smd.read_text())
            os.utime(pth, ns=(9_000_000_000, 9_000_000_000))
            self.assertEqual(rf.list_library(library)[0]["last_modified"], 9.0)

    def test_integrity_capability_and_opaque_recipe_compatibility(self):
        a = rf.make_artifact(self.recipe(), "test")
        for field in ["payload", "recipe", "compatibility"]:
            bad = deepcopy(a)
            bad[field]["tampered"] = True
            with self.assertRaisesRegex(rf.RFError, "integrity"):
                rf.validate_artifact(bad)
        bad = deepcopy(a)
        bad["required_capabilities"].append("execute-embedded-code")
        with self.assertRaisesRegex(rf.RFError, "capability"):
            rf.validate_artifact(rehash(bad))
        newer = deepcopy(a)
        newer["recipe"]["generator"]["version"] = "99.0.0"
        newer["schema"] = "gppo.artifact/3.1"
        rf.validate_artifact(rehash(newer))
        with self.assertRaisesRegex(rf.RFError, "different generator"):
            rf.validate_artifact(newer, reopen=True)
        unsupported = deepcopy(a)
        unsupported["payload"]["objects"].append({"id": "extra", "type": "pad", "net": "signal"})
        with self.assertRaisesRegex(rf.RFError, "object type"):
            rf.validate_artifact(rehash(unsupported))
        older = deepcopy(a)
        for schema in ("gppo.artifact/1.0", "gppo.artifact/2.0"):
            older = deepcopy(a)
            older["schema"] = schema
            with self.assertRaisesRegex(rf.RFError, "unsupported artifact envelope"):
                rf.validate_artifact(rehash(older))
        for change in ("second", "moved", "layer", "handoff"):
            bad = deepcopy(a)
            trace = objects(bad["payload"], type="track")[0]
            if change == "second":
                bad["payload"]["objects"].append({**trace, "id": "route"})
            elif change == "moved":
                trace["end"] = [1.0, 0]
            elif change == "layer":
                trace["layer"] = 2
            else:
                del bad["payload"]["anchors"]["handoff"]
            with self.subTest(change=change), self.assertRaisesRegex(rf.RFError, "exit trace|anchors"):
                rf.validate_artifact(rehash(bad))

    def test_runtime_capability_range(self):
        for version in ["10.0.0", "10.0.4", "10.0.8"]:
            self.assertTrue(rf.capability_report(version)["supported"])
        for version in ["8.0.9", "10.0.9", "11.0.0", "unknown"]:
            self.assertFalse(rf.capability_report(version)["supported"])


@unittest.skipUnless(pcbnew, "native KiCad runtime required")
class RFNativeTests(unittest.TestCase):
    def test_registered_action_plugin_is_independent_and_read_only(self):
        import gppo_rf_transition
        self.assertIsInstance(gppo_rf_transition.PLUGIN, pcbnew.ActionPlugin)
        self.assertEqual(gppo_rf_transition.PLUGIN.name, "GPPO RF Transition Designer")
        for source in (ROOT / "plugins" / "gppo_rf_transition").glob("*.py"):
            tree = ast.parse(source.read_text())
            for node in ast.walk(tree):
                names = ([alias.name for alias in node.names] if isinstance(node, ast.Import)
                         else [node.module or ""] if isinstance(node, ast.ImportFrom) else [])
                self.assertFalse(any("connector_interposer_workflow" in name for name in names))

    # Native library sources, with the actual user-drawing minimum dimensions.
    SIGNAL = """(pad "1" thru_hole circle (at 0 0) (size 0.508 0.508)
                (drill 0.381) (layers "*.Cu" "*.Mask")
                (remove_unused_layers yes) (keep_end_layers yes))"""
    GROUND = """(pad "2" smd custom (at 1.11125 0) (size 0.2 0.2)
                (layers "F.Cu" "F.Mask" "F.Paste") (zone_connect 2)
                (options (clearance outline) (anchor circle))
                (primitives (gr_circle (center -1.11125 0) (end 0 0)
                  (width 0.9525) (fill no))))"""

    @staticmethod
    def write_footprint(library, name, *pads, footprint_options=""):
        library.mkdir(exist_ok=True)
        path = library / f"{name}.kicad_mod"
        path.write_text(f'''(footprint "{name}" (version 20241229) (generator "pcbnew")
              (layer "F.Cu") {footprint_options} {" ".join(pads)})''')
        return path

    def choose(self, control, value):
        import wx

        self.assertTrue(control.SetStringSelection(value))
        self.send_control_event(control, wx.EVT_CHOICE)

    @staticmethod
    def send_control_event(control, binder):
        import wx

        event = wx.CommandEvent(binder.typeId, control.GetId())
        event.SetEventObject(control)
        control.GetEventHandler().ProcessEvent(event)

    @staticmethod
    def edit_layer_cell(table, layer, column, text):
        row = layer - 1
        table.on_layer(layer)
        table.edit_cell(row, column)
        editor = table.GetCellEditor(row, column)
        try:
            editor.GetControl().SetValue(text)
            table.SaveEditControlValue()
            table.DisableCellEditControl()
        finally:
            editor.DecRef()

    def click_checklist_finding(self, dialog, phrase, status):
        import wx

        checklist = dialog.checklist
        index = next((index for index, line in enumerate(checklist.lines)
                      if phrase in line.label and line.status == status), None)
        self.assertIsNotNone(index, checklist.lines)
        row = sum(1 + bool(line.detail) for line in checklist.lines[:index])
        event = wx.MouseEvent(wx.EVT_LEFT_UP.typeId)
        event.SetPosition((4, row * checklist.row_height() + checklist.row_height() // 2))
        event.SetEventObject(checklist)
        checklist.GetEventHandler().ProcessEvent(event)

    def test_native_plated_signal_and_annular_ground_pad_roundtrip(self):
        from gppo_rf_transition.native import read_base_part
        with tempfile.TemporaryDirectory() as temporary:
            path = self.write_footprint(Path(temporary) / "Approved.pretty", "GPPO",
                                        self.SIGNAL, self.GROUND)
            before = path.read_bytes()
            with self.assertRaisesRegex(rf.RFError, "approval"):
                read_base_part(path)
            part = read_base_part(path, approved=True)
            self.assertEqual(part["mount"], "PTH")
            # Pin 1 signal, pin 2 ground and front mounting are the defaults.
            self.assertEqual((part["signal_pad"], part["ground_pad"], part["side"]), ("1", "2", "front"))
            # One land diameter and the hole; nothing names a board stackup.
            self.assertEqual((part["signal_land"], part["signal_drill"]), (0.508, 0.381))
            self.assertNotIn("inspection_stackup", part)
            self.assertEqual(part["ground_annulus"], {"inner_diameter": 1.27, "outer_diameter": 3.175})
            self.assertEqual(part["ground_zone_connection"], "solid")
            recipe = rf.default_recipe(part)
            self.assertIsNone(recipe["parameters"]["signal_via"])
            # Via-in-pad default: the ring sits on the annulus mid-radius.
            self.assertEqual(recipe["parameters"]["ground_ring"]["radius"], 1.11125)
            artifact = rf.make_artifact(recipe, "native-read")
            rf.save_artifact(Path(temporary) / "RF", artifact)
            self.assertEqual(path.read_bytes(), before)
            self.assertEqual(part["sha256"], hashlib.sha256(before).hexdigest())
            # The same inspection serves a board with another layer count.
            expanded = deepcopy(recipe)
            resize(expanded, 6, 4)
            payload = rf.generate_payload(expanded)
            self.assertEqual(len(objects(payload, purpose="antipad")), 6)

    def test_native_through_hole_pad_must_remove_unused_layers_and_keep_ends(self):
        from gppo_rf_transition.native import read_base_part
        signal = """(pad "1" thru_hole circle (at 0 0) (size 0.508 0.508)
                (drill 0.381) (layers "*.Cu" "*.Mask") %s)"""
        cases = {
            "keep-all": (signal % "", "remove unused layers and keep start and end"),
            "remove-all": (signal % "(remove_unused_layers yes) (keep_end_layers no)",
                           "remove unused layers and keep start and end"),
            "custom-padstack": (
                """(pad "1" thru_hole circle (at 0 0) (size 0.508 0.508)
                (drill 0.381) (layers "*.Cu" "*.Mask")
                (remove_unused_layers yes) (keep_end_layers yes)
                (padstack (mode front_inner_back)
                  (layer "Inner" (shape circle) (size 0.45 0.45))
                  (layer "B.Cu" (shape circle) (size 0.508 0.508))))""",
                "ordinary padstack"),
        }
        with tempfile.TemporaryDirectory() as temporary:
            for name, (pad, message) in cases.items():
                path = self.write_footprint(Path(temporary) / "Approved.pretty", name, pad, self.GROUND)
                with self.subTest(name=name), self.assertRaisesRegex(rf.RFError, message):
                    read_base_part(path, approved=True)

    def test_native_footprint_has_exactly_one_signal_and_one_annular_ground_pad(self):
        from gppo_rf_transition.native import read_base_part
        annulus = """(pad "%s" smd custom (at %s 0) (size 0.2 0.2)
                (layers %s) (zone_connect 2)
                (options (clearance outline) (anchor circle))
                (primitives (gr_circle (center -1.11125 0) (end 0 0)
                  (width 0.9525) (fill no))))"""
        front = '"F.Cu" "F.Mask" "F.Paste"'
        cases = {
            "third-pad": ([self.GROUND, '(pad "3" smd circle (at 3 0) (size 0.4 0.4) (layers "F.Cu"))'],
                          "exactly two electrical pads"),
            "two-ground-pads": ([self.GROUND, '(pad "2" smd circle (at 3 0) (size 0.4 0.4) (layers "F.Cu"))'],
                                "exactly one physical ground pad"),
            "no-ground-pad": ([], "exactly one physical ground pad"),
            "through-hole-ground": (
                ['(pad "2" thru_hole circle (at 2 0) (size 1 1) (drill 0.5) (layers "*.Cu" "*.Mask"))'],
                "ground pad must be SMD copper on the front source layer"),
            "back-side-ground": ([annulus % ("2", "1.11125", '"B.Cu" "B.Mask"')],
                                 "ground pad must be SMD copper on the front source layer"),
            "round-ground": (['(pad "2" smd circle (at 2 0) (size 1 1) (layers "F.Cu") (zone_connect 2))'],
                             "one annular \\(donut\\) pad"),
            "off-centre-ground": ([annulus % ("2", "1.2", front)], "centred on the signal pad"),
        }
        with tempfile.TemporaryDirectory() as temporary:
            library = Path(temporary) / "Approved.pretty"
            for name, (grounds, message) in cases.items():
                path = self.write_footprint(library, name, self.SIGNAL, *grounds)
                with self.subTest(name=name), self.assertRaisesRegex(rf.RFError, message):
                    read_base_part(path, approved=True)
            # The pad numbers are defaults that a caller can override, and a
            # mechanical non-plated hole is not an electrical pad.
            path = self.write_footprint(
                library, "renumbered", self.SIGNAL.replace('"1"', '"S"'), annulus % ("G", "1.11125", front),
                '(pad "" np_thru_hole circle (at 4 0) (size 1 1) (drill 1) (layers "*.Cu" "*.Mask"))')
            part = read_base_part(path, "S", "G", approved=True)
            self.assertEqual((part["signal_pad"], part["ground_pad"]), ("S", "G"))
            with self.assertRaisesRegex(rf.RFError, "exactly one physical center signal pad"):
                read_base_part(path, approved=True)
            with self.assertRaisesRegex(rf.RFError, "its own pad identifier"):
                read_base_part(path, "S", "S", approved=True)

    def test_native_ground_pad_zone_connection_must_resolve_to_solid(self):
        from gppo_rf_transition.native import read_base_part
        ground = """(pad "2" smd custom (at 1.11125 0) (size 0.2 0.2)
                (layers "F.Cu" "F.Mask" "F.Paste") %s
                (options (clearance outline) (anchor circle))
                (primitives (gr_circle (center -1.11125 0) (end 0 0)
                  (width 0.9525) (fill no))))"""
        # (pad setting, footprint setting) -> blocking message, or None when solid.
        cases = {
            "pad-solid": ("(zone_connect 2)", "", None),
            "pad-solid-over-footprint-thermal": ("(zone_connect 2)", "(zone_connect 1)", None),
            "inherits-footprint-solid": ("", "(zone_connect 2)", None),
            "pad-thermal": ("(zone_connect 1)", "(zone_connect 2)", "the pad is set to thermal relief"),
            "pad-none": ("(zone_connect 0)", "", "the pad is set to none"),
            "inherits-footprint-thermal": ("", "(zone_connect 1)", "the footprint is set to thermal relief"),
            "inherits-footprint-none": ("", "(zone_connect 0)", "the footprint is set to none"),
            "inherits-zone-default": ("", "", "both\\s+inherit, which leaves it to each zone's default"),
        }
        with tempfile.TemporaryDirectory() as temporary:
            for name, (pad, footprint, message) in cases.items():
                path = self.write_footprint(Path(temporary) / "Approved.pretty", name,
                                            self.SIGNAL, ground % pad, footprint_options=footprint)
                with self.subTest(name=name):
                    if message is None:
                        self.assertEqual(read_base_part(path, approved=True)["ground_zone_connection"], "solid")
                    else:
                        with self.assertRaisesRegex(rf.RFError, "zone connection must be solid.*" + message):
                            read_base_part(path, approved=True)

    def test_native_smd_source_and_mount_side(self):
        from gppo_rf_transition.native import read_base_part
        with tempfile.TemporaryDirectory() as temporary:
            path = self.write_footprint(
                Path(temporary) / "Approved.pretty", "GPPO_SMD",
                '(pad "1" smd circle (at 0 0) (size 0.45 0.45) (layers "F.Cu" "F.Mask" "F.Paste"))',
                self.GROUND)
            part = read_base_part(path, approved=True)
            self.assertEqual((part["mount"], part["signal_land"], part["signal_drill"]), ("SMD", 0.45, None))
            review = rf.review_recipe(rf.default_recipe(part))
            self.assertAlmostEqual(objects(review["payload"], purpose="ground-disc")[0]["diameter"],
                                   97.5 * rf.MIL_MM)
            self.assertEqual(review["warnings"], [])
            back = read_base_part(path, side="back", approved=True)
            self.assertEqual(back["sha256"], part["sha256"])
            payload = rf.generate_payload(rf.default_recipe(back))
            self.assertEqual(payload["layer_roles"], {"mount": 4, "signal": 3})
            self.assertEqual(objects(payload, purpose="ground-disc")[0]["layer"], 2)
            self.assertEqual([o["layer"] for o in objects(payload, purpose="signal-overlay")], [3])

    @unittest.skipUnless(os.environ.get("DISPLAY"), "native wx preview requires a display")
    def test_native_transition_live_preview_and_findings(self):
        import wx
        from gppo_rf_transition.kicad_ui.status import CAUTION, MISSING
        from gppo_rf_transition.plugin import RFDesignerDialog

        app = wx.GetApp() or wx.App(False)
        with tempfile.TemporaryDirectory() as temporary:
            library = Path(temporary)
            config = wx.FileConfig(localFilename=str(library / "config"), style=wx.CONFIG_USE_LOCAL_FILE)
            config.Write("library_folder", str(library))
            source = rf.save_artifact(library, rf.make_artifact(rf.default_recipe(smd_part()), "live"))
            dialog = RFDesignerDialog(config=config, connector_catalog=lambda: {})
            editor = dialog.recipe_editor
            try:
                dialog.Show()
                app.Yield()
                self.assertFalse(dialog.save_button.IsEnabled())
                self.assertFalse(editor.IsEnabled())
                dialog.open_transition(source)
                dialog.show_step(3)
                app.Yield()
                self.assertEqual([editor.pages.GetPageText(i) for i in range(editor.pages.GetPageCount())],
                                 ["Signal vias", "Ground vias", "Signal exit", "Layers"])
                self.assertEqual(editor.pages.GetSelection(), 0)
                self.assertTrue(editor.fields["signal_via.drill"].IsEnabled())
                self.assertEqual(editor.preview.geometry["objects"], dialog.candidate["payload"]["objects"])

                editor.pages.SetSelection(1)
                self.choose(editor.fields["ground_via.via_type"], "Through")
                diameter = editor.fields["ground_via.diameter"]
                diameter.SetFocus()
                diameter.SetValue("0.66 mm")
                app.Yield()
                self.assertFalse(dialog.save_button.IsEnabled())
                self.assertIsNone(dialog.candidate)
                self.assertEqual(editor.pages.GetSelection(), 1)
                self.assertIs(wx.Window.FindFocus(), diameter)
                self.assertEqual(diameter.GetValue(), "0.66 mm")
                preview = editor.preview.geometry
                self.assertTrue(objects(preview, type="track"))
                self.assertEqual({via["diameter"] for via in objects(preview, type="via", net="ground")}, {0.66})
                count = editor.fields["ground_ring.count"]
                start = editor.fields["ground_ring.start_deg"]
                end = editor.fields["ground_ring.end_deg"]
                self.assertIn("lands overlap", count.GetToolTipText())
                for angle in (start, end):
                    self.assertIn("exit corridor", angle.GetToolTipText())
                self.click_checklist_finding(dialog, "lands overlap", MISSING)
                self.assertIs(dialog.spotlight.target, count)
                self.click_checklist_finding(dialog, "Exit channel", MISSING)
                self.assertIs(dialog.spotlight.target, start)

                # Recovery can leave warnings on independently editable fields.
                diameter.SetValue("0.36 mm")
                editor.fields["ground_via.drill"].SetValue("0.2 mm")
                editor.pages.SetSelection(0)
                editor.fields["signal_via.drill"].SetValue("0.18 mm")
                self.assertTrue(dialog.save_button.IsEnabled(), dialog.checklist.lines)
                self.assertTrue(all(not control.GetToolTipText() for control in (count, start, end)))
                self.assertEqual({warning["subject"] for warning in dialog.review["warnings"]},
                                 {"signal via", "ground via"})
                warning_targets = {}
                for _ in range(2):
                    self.click_checklist_finding(dialog, "Annular rings", CAUTION)
                    warning_targets[editor.pages.GetSelection()] = dialog.spotlight.target
                self.assertEqual(warning_targets, {0: editor.fields["signal_via.diameter"], 1: diameter})
                with patch.object(dialog, "confirm_replace", return_value=True):
                    self.assertTrue(dialog.save_transition())
                saved = rf.load_artifact(source, reopen=True)
                self.assertEqual(saved["recipe"]["parameters"]["ground_via"],
                                 {"via_type": "through", "construction": None, "drill": 0.2, "diameter": 0.36})
                self.assertFalse(dialog.save_button.IsEnabled())
            finally:
                dialog.Destroy()
                app.Yield()

    @unittest.skipUnless(os.name == "nt" or os.environ.get("DISPLAY"), "native wx connector requires a display")
    def test_native_connector_selection_pinout_and_findings(self):
        import wx
        from gppo_rf_transition.catalog import ConnectorPart
        from gppo_rf_transition.kicad_ui.status import DONE, MISSING, OPTIONAL
        from gppo_rf_transition.native import read_base_part
        from gppo_rf_transition.plugin import RFDesignerDialog

        example = ROOT / "examples/gppo_demo/library/Example.pretty/GPPO_B012_L13_01_EXPERIMENTAL.kicad_mod"
        self.assertEqual(read_base_part(example, approved=True)["ground_zone_connection"], "solid")

        app = wx.GetApp() or wx.App(False)
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            smd_args = '(pad "S" smd circle (at 0 0) (size 0.45 0.45) (layers "F.Cu" "F.Mask" "F.Paste"))'
            smd = self.write_footprint(root / "Source.pretty", "renumbered", smd_args,
                                       self.GROUND.replace('"2"', '"G"'))
            pth = self.write_footprint(root / "Other.pretty", "standard", self.SIGNAL, self.GROUND)
            standard_smd = self.write_footprint(root / "Other.pretty", "standard-smd",
                                               smd_args.replace('"S"', '"1"'), self.GROUND)
            invalid_signal = self.SIGNAL.replace("0.508", "0.6096").replace("0.381", "0.4064")
            invalid = self.write_footprint(root / "Other.pretty", "geometry", invalid_signal,
                                           self.GROUND.replace("(zone_connect 2)", "(zone_connect 1)"))
            entries = [ConnectorPart(smd, "Approved alias", "renumbered", "SMD", ("S", "G")),
                       ConnectorPart(pth, "Other", "standard", "Through-hole", ("1", "2")),
                       ConnectorPart(invalid, "Other", "geometry", "Through-hole", ("1", "2")),
                       ConnectorPart(standard_smd, "Other", "standard-smd", "SMD", ("1", "2"))]
            provider = lambda: {name: lambda cancel, name=name: [e for e in entries if e.library == name]
                                for name in ("Other", "Approved alias")}
            library = root / "transitions"
            config = wx.FileConfig(localFilename=str(root / "config"), style=wx.CONFIG_USE_LOCAL_FILE)
            config.Write("library_folder", str(library))
            dialog = RFDesignerDialog(config=config, connector_catalog=provider)
            connector = dialog.connector
            editor = dialog.recipe_editor

            try:
                dialog.Show()
                dialog.replace_draft("launch-L3")
                dialog.show_step(1)
                app.Yield()
                self.assertEqual(dialog.book.GetSelection(), 1)
                self.assertEqual(connector.table.results.GetItemCount(), 0)
                self.assertFalse(dialog.layers.mount_side.IsShownOnScreen())
                self.assertEqual(dialog.layers.mount_side.GetStringSelection(), "Front")
                self.assertEqual(dialog.checklist.lines[1].status, OPTIONAL)
                self.assertEqual(connector.pinout_values, ("1", "2"))

                # Each filter narrows the browser, and the native row selection applies.
                name_filter = connector.table.filters["name"]
                name_filter.SetValue("NUMBERED")
                self.choose(connector.table.filters["library"], "Approved alias")
                self.choose(connector.table.filters["pin_type"], "SMD")
                self.assertEqual(connector.table.results.GetItemCount(), 1)
                connector.table.results.Select(0)
                app.Yield()
                self.assertEqual(connector.table.results.GetItemFont(0).GetWeight(), wx.FONTWEIGHT_BOLD)
                self.assertEqual(connector.base_path, smd)
                self.assertEqual(connector.pinout_values, ("1", "2"))
                self.assertEqual(dialog.checklist.lines[0].status, DONE)
                self.assertEqual(dialog.checklist.lines[1].label, "Signal pad 1 missing")
                self.assertEqual(dialog.checklist.lines[1].status, MISSING)
                self.assertEqual(dialog.step_list.statuses[1], MISSING)
                self.assertFalse(dialog.save_button.IsEnabled())

                with patch.object(wx, "MessageDialog") as prompt:
                    modal = prompt.return_value.__enter__.return_value
                    modal.ShowModal.return_value = wx.ID_CANCEL
                    self.assertFalse(dialog.can_leave_draft(exiting=True))
                    self.assertIn('unsaved transition "launch-L3"', prompt.call_args.args[1])
                    modal.SetOKCancelLabels.assert_called_with("Exit", "Cancel")
                    modal.ShowModal.return_value = wx.ID_OK
                    self.assertTrue(dialog.can_leave_draft(exiting=True))

                # A filter can hide the chosen connector without clearing its mapping.
                name_filter.SetValue("no match")
                self.assertIsNone(connector.table.selected_key)
                self.assertEqual(connector.source_id, "Approved alias:renumbered")
                name_filter.SetValue("numbered")
                self.assertEqual(connector.table.results.GetItemFont(0).GetWeight(), wx.FONTWEIGHT_BOLD)
                self.assertEqual(connector.table.selected_key, connector.source_id)
                self.assertEqual(connector.pinout_values, ("1", "2"))

                dialog.go_to_finding(1, dialog.checklist.lines[1])
                self.assertEqual(connector.notebook.GetSelection(), 1)
                self.assertIs(dialog.spotlight.target, connector.signal_pad)
                self.assertTrue(connector.pad_markers["signal"].error)
                self.choose(connector.signal_pad, "S")
                self.assertEqual(connector.pinout_values, ("S", "2"))
                self.assertEqual(dialog.checklist.lines[1].label, "Ground pad 2 missing")
                self.assertEqual(connector.notebook.GetSelection(), 1)
                dialog.go_to_finding(1, dialog.checklist.lines[1])
                self.assertIs(dialog.spotlight.target, connector.ground_pad)
                self.choose(connector.ground_pad, "G")
                self.assertFalse(connector.pad_markers["ground"].error)
                self.assertEqual(dialog.checklist.lines[1].status, DONE)
                self.assertTrue(dialog.save_button.IsEnabled(), dialog.review["findings"])
                self.assertEqual(dialog.candidate["compatibility"]["part_id"], "Approved alias:renumbered")
                self.assertEqual(dialog.candidate["payload"]["pin_roles"], {"signal": "S", "ground": "G"})
                self.assertEqual(connector.notebook.GetSelection(), 1)

                dialog.show_step(3)
                editor.pages.SetSelection(3)
                self.edit_layer_cell(editor.layer_table, 2, 2, "0.5 mm")
                override = [{"layer": 2, "diameter": 0.5}]
                self.assertEqual(editor.draft_parameters()["signal_pads"]["overrides"], override)
                dialog.show_step(2)
                app.Yield()
                self.assertTrue(dialog.layers.mount_side.IsShownOnScreen())
                self.assertFalse(editor.IsShownOnScreen())
                self.choose(dialog.layers.mount_side, "Back")
                self.assertEqual(dialog.step_list.statuses[1], DONE)
                payload = dialog.candidate["payload"]
                self.assertEqual(payload["layer_roles"], {"mount": 4, "signal": 3})
                self.assertEqual(objects(payload, purpose="ground-disc")[0]["layer"], 2)
                self.assertEqual([via["layers"] for via in objects(payload, type="via", net="signal")],
                                 [[3, 4]])
                self.assertEqual(editor.draft_parameters()["signal_pads"]["overrides"], [])
                dialog.show_step(3)
                self.assertFalse(dialog.layers.mount_side.IsShownOnScreen())
                editor.pages.SetSelection(3)
                self.assertTrue(editor.layer_table.IsReadOnly(1, 2))
                self.assertTrue(editor.layer_table.IsReadOnly(1, 3))
                dialog.show_step(2)
                self.choose(dialog.layers.mount_side, "Front")
                self.assertEqual(editor.draft_parameters()["signal_pads"]["overrides"], override)

                # Opening restores the pinned identity through the library nickname and exact bytes.
                pinned = rf.make_artifact(rf.default_recipe(read_base_part(pth, approved=True)), "saved")
                pinned_path = rf.save_artifact(library, pinned)
                front_path = rf.save_artifact(library, rf.make_artifact(pinned["recipe"], "front"))
                dialog.replace_draft("saved", pinned, pinned_path)
                dialog.show_step(1)
                self.assertEqual(connector.base_path, pth)
                self.assertEqual(connector.pinout_values, ("1", "2"))
                self.assertEqual(dialog.checklist.lines[1].status, DONE)
                self.assertEqual(dialog.checklist.lines[1].count, "default")
                name_filter.SetValue("")
                self.assertEqual(connector.table.filters["library"].GetStringSelection(), "Other")
                self.choose(connector.table.filters["pin_type"], "All pin types")
                self.assertEqual(connector.table.selected_key, pinned["compatibility"]["part_id"])

                # Only Layers shows Mount side, and Save/Open restores the selected mount face.
                dialog.show_step(2)
                self.assertEqual(dialog.layers.mount_side.GetStringSelection(), "Front")
                self.choose(dialog.layers.mount_side, "Back")
                self.assertEqual(dialog.candidate["compatibility"]["side"], "back")
                with patch.object(dialog, "confirm_replace", return_value=True):
                    self.assertTrue(dialog.save_transition())
                saved_back = rf.load_artifact(pinned_path, reopen=True)
                self.assertEqual(saved_back["compatibility"]["side"], "back")
                self.assertEqual(saved_back["payload"]["layer_roles"]["mount"], 4)
                dialog.open_transition(front_path)
                self.assertEqual(dialog.layers.mount_side.GetStringSelection(), "Front")
                dialog.open_transition(pinned_path)
                self.assertEqual(dialog.layers.mount_side.GetStringSelection(), "Back")
                self.assertEqual(connector.side, "back")
                dialog.open_transition(front_path)
                dialog.show_step(1)

                # Geometry errors belong to Transition while the connector and pinout stay chosen.
                connector.select_source("Other:geometry")
                self.assertEqual(dialog.step_list.statuses[1], DONE)
                self.assertEqual(dialog.step_list.statuses[3], MISSING)
                self.assertIsNone(connector.part)
                self.assertEqual(connector.source_id, "Other:geometry")
                self.assertEqual(connector.pinout_values, ("1", "2"))
                self.assertFalse(dialog.save_button.IsEnabled())
                dialog.show_step(3)
                self.assertIsNone(editor.draft_parameters()["signal_via"])
                for path in ("signal_via.drill", "signal_via.diameter"):
                    self.assertFalse(editor.fields[path].IsEnabled())
                    self.assertFalse(editor.dimensions[path].units.IsEnabled())
                self.click_checklist_finding(dialog, "Review source geometry", MISSING)
                self.assertTrue(dialog.messages.IsShown())
                self.assertEqual(dialog.current_step, 3)
                self.assertTrue(any("ground pad zone connection must be solid" in issue["message"]
                                    for issue in dialog.review["findings"]))
                self.assertTrue(any(line.status == MISSING for line in dialog.checklist.lines))

                dialog.show_step(1)
                trace_width = editor.fields["trace_width"]
                before = trace_width.GetValue()
                connector.select_source("Other:standard-smd")
                self.assertIsNone(connector.geometry_error)
                self.assertTrue(editor.fields["signal_via.drill"].IsEnabled())
                self.assertEqual(trace_width.GetValue(), before)
                field = editor.dimensions["trace_width"]
                field.text.SetValue("250 microns")
                self.assertEqual(dialog.parameters["trace_width"], 0.25)
                self.send_control_event(field.text, wx.EVT_TEXT_ENTER)
                self.assertEqual((field.GetValue(), field.units.GetStringSelection()), ("250", "um"))
                self.choose(field.units, "mil")
                self.assertEqual(dialog.parameters["trace_width"], 6.35)
                self.assertEqual(editor.dimensions["ground_pour_gap"].units.GetStringSelection(), "mil")
                field.text.SetValue("-")
                self.choose(field.units, "mm")
                self.assertEqual(field.GetValue(), "-")
                self.assertFalse(dialog.save_button.IsEnabled())
                dialog.go_to_finding(1, dialog.checklist.lines[1])
                self.assertIs(dialog.spotlight.target, connector.signal_pad)
            finally:
                dialog.Destroy()
                app.Yield()

    @unittest.skipUnless(os.environ.get("DISPLAY"), "native wx Layers requires a display")
    def test_native_layers_hold_exit_and_round_trip_recipe(self):
        import wx
        from gppo_rf_transition.kicad_ui.status import DONE, MISSING
        from gppo_rf_transition.plugin import RFDesignerDialog

        app = wx.GetApp() or wx.App(False)
        with tempfile.TemporaryDirectory() as temporary:
            library = Path(temporary)
            config = wx.FileConfig(localFilename=str(library / "config"), style=wx.CONFIG_USE_LOCAL_FILE)
            config.Write("library_folder", str(library))
            recipe = rf.default_recipe(pth_part(), 10, 5)
            recipe["parameters"]["clock_deg"] = 12.0
            source = rf.save_artifact(library, rf.make_artifact(recipe, "layers"))
            dialog = RFDesignerDialog(config=config, connector_catalog=lambda: {})
            layers, editor = dialog.layers, dialog.recipe_editor

            def spin_to(count):
                control = layers.copper_count
                control.SetValue(count)
                event = wx.SpinEvent(wx.EVT_SPINCTRL.typeId, control.GetId())
                event.SetPosition(count)
                event.SetEventObject(control)
                control.GetEventHandler().ProcessEvent(event)

            def type_count(text, event_type):
                control = layers.copper_count
                control.SetValue(text)
                event = wx.CommandEvent(event_type, control.GetId())
                event.SetEventObject(control)
                control.GetEventHandler().ProcessEvent(event)

            try:
                dialog.Show()
                dialog.open_transition(source)
                dialog.show_step(2)
                app.Yield()
                self.assertEqual(dialog.book.GetSelection(), 2)
                self.assertEqual((layers.copper_count.GetMin(), layers.copper_count.GetMax()), (3, 30))
                self.assertEqual(layers.copper_count.GetValue(), 10)
                self.assertEqual(layers.signal_exit.GetItems(), [f"L{n}" for n in range(2, 10)])
                self.assertEqual(layers.signal_exit.GetStringSelection(), "L5")
                self.assertEqual([line.status for line in dialog.checklist.lines], [DONE, DONE])
                self.assertFalse(dialog.save_button.IsEnabled())

                # An unfinished first digit does not commit a resize or discard the exit.
                type_count("3", wx.EVT_TEXT.typeId)
                self.assertEqual(dialog.parameters["copper_layer_count"], 10)
                self.assertEqual(layers.exit_layer, 5)
                type_count("30", wx.EVT_TEXT_ENTER.typeId)
                self.assertEqual(layers.copper_layer_count, 30)
                self.assertEqual(layers.exit_layer, 5)
                type_count("31", wx.EVT_TEXT_ENTER.typeId)
                self.assertEqual(layers.copper_layer_count, 30)
                self.assertEqual(layers.copper_count.GetTextValue(), "30")
                self.assertEqual(layers.exit_layer, 5)

                spin_to(9)
                self.assertEqual(layers.exit_layer, 5)
                self.choose(layers.mount_side, "Back")
                spin_to(4)
                self.assertEqual(layers.signal_exit.GetStringSelection(), "Select layer")
                self.assertEqual(layers.signal_exit.GetItems(), ["Select layer", "L2", "L3"])
                self.assertIsNone(dialog.parameters["signal_layer"])
                self.assertEqual((layers.cross_section.count, layers.cross_section.exit_layer,
                                  layers.cross_section.side), (4, None, "back"))
                self.assertEqual([line.status for line in dialog.checklist.lines], [DONE, MISSING])
                self.assertEqual(dialog.step_list.statuses[2:], [MISSING, DONE])
                self.assertFalse(dialog.save_button.IsEnabled())
                dialog.go_to_finding(1, dialog.checklist.lines[1])
                self.assertIs(dialog.spotlight.target, layers.signal_exit)

                spin_to(8)
                self.assertIsNone(layers.exit_layer)
                self.choose(layers.signal_exit, "L4")
                self.assertEqual(layers.signal_exit.GetItems(), [f"L{n}" for n in range(2, 8)])
                self.assertEqual(dialog.candidate["payload"]["layer_roles"], {"mount": 8, "signal": 4})
                with patch.object(dialog, "confirm_replace", return_value=True):
                    self.assertTrue(dialog.save_transition())
                saved = rf.load_artifact(source, reopen=True)
                self.assertEqual(saved["recipe"]["parameters"]["copper_layer_count"], 8)
                self.assertEqual(saved["recipe"]["parameters"]["signal_layer"], 4)
                self.assertEqual(saved["recipe"]["parameters"]["clock_deg"], 0)
                self.assertEqual(saved["payload"]["default_clock_deg"], 0)
                self.assertEqual(saved["compatibility"]["side"], "back")
                other = rf.save_artifact(library, rf.make_artifact(recipe, "other"))
                dialog.open_transition(other)
                self.assertEqual(layers.copper_count.GetValue(), 10)
                dialog.open_transition(source)
                self.assertEqual(layers.copper_count.GetValue(), 8)
                self.assertEqual(layers.signal_exit.GetStringSelection(), "L4")
                self.assertEqual(layers.mount_side.GetStringSelection(), "Back")

                dialog.show_step(3)
                editor.pages.SetSelection(2)
                trace_width = editor.fields["trace_width"]
                trace_width.SetValue("0.2m")
                self.assertFalse(dialog.save_button.IsEnabled())
                self.assertTrue(objects(editor.preview.geometry, type="via", net="ground"))
                self.assertFalse(objects(editor.preview.geometry, type="track"))
                dialog.show_step(2)
                self.assertTrue(layers.copper_count.IsEnabled())
                spin_to(6)
                self.assertEqual(layers.exit_layer, 4)
                self.assertEqual(trace_width.GetValue(), "0.2m")
                self.assertFalse(dialog.save_button.IsEnabled())
                dialog.show_step(3)
                self.assertTrue(any("Trace width" in issue["message"] for issue in dialog.review["findings"]))
                self.click_checklist_finding(dialog, "Exit channel", MISSING)
                self.assertEqual(editor.pages.GetSelection(), 2)
                self.assertIs(dialog.spotlight.target, trace_width)
                self.assertEqual(trace_width.GetValue(), "0.2m")
                trace_width.SetValue("0.24 mm")
                self.assertTrue(dialog.save_button.IsEnabled(), dialog.checklist.lines)
                self.assertEqual(dialog.candidate["recipe"]["parameters"]["trace_width"], 0.24)
                self.assertEqual(dialog.candidate["recipe"]["parameters"]["copper_layer_count"], 6)
            finally:
                dialog.Destroy()
                app.Yield()

    @unittest.skipUnless(os.environ.get("DISPLAY"), "native wx Transition table requires a display")
    def test_native_transition_table_display_units_and_exact_save(self):
        import wx
        from gppo_rf_transition.plugin import RFDesignerDialog

        app = wx.GetApp() or wx.App(False)
        with tempfile.TemporaryDirectory() as temporary:
            library = Path(temporary)
            config = wx.FileConfig(localFilename=str(library / "config"), style=wx.CONFIG_USE_LOCAL_FILE)
            config.Write("library_folder", str(library))
            recipe = rf.default_recipe({**pth_part(), "side": "back"}, 30, 16)
            params = recipe["parameters"]
            params["clock_deg"] = 12.0
            params["signal_pads"].update(inner=0.643211123, overrides=[{"layer": 3, "diameter": 0.66}])
            params["antipads"]["overrides"] = [{"layer": 5, "diameter": 1.14}]
            source = rf.save_artifact(library, rf.make_artifact(recipe, "exact"))
            before_bytes = source.read_bytes()
            before_timestamp = source.stat().st_mtime_ns
            dialog = RFDesignerDialog(config=config, connector_catalog=lambda: {})
            editor = dialog.recipe_editor
            preview, table = editor.preview, editor.layer_table
            try:
                dialog.SetSize((1280, 800))
                dialog.Show()
                dialog.open_transition(source)
                dialog.show_step(3)
                app.Yield()
                self.assertEqual(tuple(dialog.GetSize()), (1280, 800))
                editor.pages.SetSelection(3)
                app.Yield()
                editor.pages.SetSelection(2)
                app.Yield()
                def wait_for_layout(predicate):
                    # GTK commits native child positions on the next frame.
                    for _ in range(50):
                        app.Yield()
                        if predicate():
                            return
                        wx.MilliSleep(10)
                    self.assertTrue(predicate())

                exit_page = editor.pages.GetCurrentPage()
                self.assertLessEqual(exit_page.GetVirtualSize().width, exit_page.GetClientSize().width)
                for control in (editor.dimensions["trace_width"], editor.dimensions["ground_pour_gap"],
                                editor.channel_width):
                    wait_for_layout(lambda: exit_page.GetScreenRect().Contains(control.GetScreenRect()))
                # A wider window may stretch the inputs, but each keeps its row.
                for width in (980, 1600, 1280):
                    dialog.SetSize((width, 800))
                    for tab, fields in (
                        (0, ["signal_via.drill", "signal_via.diameter"]),
                        (1, ["ground_via.via_type", "ground_via.construction",
                             "ground_via.drill", "ground_via.diameter"]),
                        (2, ["trace_width", "ground_pour_gap"]),
                    ):
                        editor.pages.SetSelection(tab)
                        app.Yield()
                        borders = [editor.field_marks[path][0] for path in fields]
                        for first, second in zip(borders, borders[1:]):
                            wait_for_layout(lambda: first.GetPosition().x == second.GetPosition().x
                                            and first.GetRect().Bottom < second.GetRect().Top)
                editor.pages.SetSelection(3)
                app.Yield()
                wait_for_layout(lambda: table.GetGridWindow().GetClientSize().height >=
                                10 * table.GetDefaultRowSize())
                dialog.SetSize((980, 640))
                self.assertEqual(tuple(dialog.GetSize()), (980, 640))
                self.assertFalse(editor.fields["signal_via.drill"].IsEnabled())
                self.assertFalse(editor.fields["signal_via.diameter"].IsEnabled())
                self.assertTrue(preview.flat.GetValue())
                self.assertEqual(dialog.candidate["payload"]["layer_roles"], {"mount": 30, "signal": 16})
                before_parameters = dialog.parameters
                before_geometry = deepcopy(preview.geometry)
                for tab in range(editor.pages.GetPageCount()):
                    with self.subTest(compact_tab=editor.pages.GetPageText(tab)):
                        editor.pages.SetSelection(tab)
                        app.Yield()
                        client = wx.Rect(dialog.ClientToScreen((0, 0)), dialog.GetClientSize())
                        viewport = client.Intersect(dialog.pages[3].GetScreenRect())
                        self.assertLessEqual(preview.GetScreenRect().Right, viewport.Right)
                        for canvas in (preview.plan, preview.section):
                            self.assertTrue(canvas.IsShownOnScreen())
                            wait_for_layout(lambda: viewport.Contains(canvas.GetScreenRect()))
                editor.pages.SetSelection(1)
                original_pitch = editor.pitch.GetLabel()
                self.assertEqual(original_pitch, "30°")
                editor.pages.SetSelection(2)
                self.assertEqual(editor.channel_width.GetLabel(), "26 mil")
                editor.pages.SetSelection(3)
                app.Yield()
                self.assertEqual(table.GetNumberRows(), 30)
                self.assertEqual(table.GetCellValue(0, 0), "L1")
                self.assertEqual(table.GetCellValue(0, 2), "Use base")
                self.assertEqual(table.GetCellValue(29, 0), "L30")
                header_y = table.GetGridColLabelWindow().GetScreenPosition().y
                plan_y = preview.plan.GetScreenPosition().y
                section_y = preview.section.GetScreenPosition().y
                table.MakeCellVisible(29, 0)
                app.Yield()
                self.assertGreater(table.GetViewStart()[1], 0)
                self.assertEqual(table.GetGridColLabelWindow().GetScreenPosition().y, header_y)
                self.assertEqual(preview.plan.GetScreenPosition().y, plan_y)
                self.assertEqual(preview.section.GetScreenPosition().y, section_y)

                self.choose(preview.layer_choice, "L30")
                self.assertEqual(table.selected_layer, 30)
                self.send_control_event(preview.layer_up, wx.EVT_BUTTON)
                self.assertEqual(preview.layer, 29)
                self.assertEqual(table.selected_layer, 29)
                self.send_control_event(preview.layer_down, wx.EVT_BUTTON)
                self.assertEqual(preview.layer, 30)
                table.SetGridCursor(2, 0)
                app.Yield()
                self.assertEqual(preview.layer, 3)
                self.assertEqual(preview.layer_choice.GetStringSelection(), "L3")
                preview.dimensions.SetValue(not preview.dimensions.GetValue())
                self.send_control_event(preview.dimensions, wx.EVT_CHECKBOX)
                preview.realistic.SetValue(True)
                self.send_control_event(preview.realistic, wx.EVT_RADIOBUTTON)
                self.assertFalse(preview.flat.GetValue())
                for _ in range(3):
                    dialog.unit_button.press()
                    self.assertTrue(editor.channel_width.GetLabel().endswith(dialog.unit_button.unit))
                    self.assertEqual(editor.pitch.GetLabel(), original_pitch)
                    self.assertEqual(dialog.parameters, before_parameters)
                    self.assertFalse(dialog.modified)
                self.assertEqual(preview.geometry, before_geometry)
                self.assertEqual(dialog.identity_values[1].GetLabel(), "Saved")
                self.assertFalse(dialog.save_transition())
                self.assertEqual(source.read_bytes(), before_bytes)
                self.assertEqual(source.stat().st_mtime_ns, before_timestamp)

                # The table changes one physical layer while keeping inherited and explicit values elsewhere.
                self.edit_layer_cell(table, 2, 2, "0.654321987 mm")
                tuned = editor.draft_parameters()["signal_pads"]
                self.assertEqual(tuned["inner"], 0.643211123)
                self.assertEqual({entry["layer"]: entry["diameter"] for entry in tuned["overrides"]},
                                 {2: 0.654321987, 3: 0.66})
                self.assertEqual(editor.draft_parameters()["antipads"], params["antipads"])
                # Editing the exit antipad must never shift another physical row,
                # even while the typed value is incomplete.
                original = [row["antipad"] for row in editor.layer_rows]
                editor.layer_typing(15, 3, "")
                self.assertEqual([row["antipad"] for row in editor.layer_rows if row["layer"] != 16],
                                 original[:15] + original[16:])
                editor.layer_edit_finished("antipads.exit")
                editor.layer_edited("antipads.exit", "Use minimum")
                self.assertEqual(editor.layer_rows[15]["antipad"], editor.layer_rows[15]["minimum_antipad"])
                self.edit_layer_cell(table, 16, 3, "1.2 mm")
                expected_rows = original[:]
                expected_rows[15] = 1.2
                self.assertEqual([row["antipad"] for row in editor.layer_rows], expected_rows)
                editor.pages.SetSelection(2)
                editor.fields["trace_width"].SetValue("0.25987654321 mm")
                dialog.unit_button.press()
                self.assertTrue(dialog.save_button.IsEnabled(), dialog.checklist.lines)
                self.assertEqual(dialog.identity_values[1].GetLabel(), "Modified")
                with patch.object(dialog, "confirm_replace", return_value=True):
                    self.assertTrue(dialog.save_transition())
                dialog.open_transition(source)
                saved = rf.load_artifact(source, reopen=True)
                self.assertEqual(saved["recipe"]["parameters"]["signal_pads"], tuned)
                self.assertEqual([row["antipad"] for row in rf.review_draft(saved["recipe"])["geometry"]["layers"]],
                                 expected_rows)
                self.assertEqual(saved["recipe"]["parameters"]["trace_width"], 0.25987654321)
                self.assertEqual(saved["recipe"]["parameters"]["clock_deg"], 0)
                self.assertEqual(dialog.parameters, saved["recipe"]["parameters"])
                self.assertFalse(dialog.save_button.IsEnabled())
            finally:
                dialog.Destroy()
                app.Yield()

    @unittest.skipUnless(os.name == "nt" or os.environ.get("DISPLAY"), "native wx library requires a display")
    def test_library_fills_first_page_on_modal_open_and_return(self):
        import wx
        from gppo_rf_transition.plugin import RFDesignerDialog

        app = wx.GetApp() or wx.App(False)
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            config = wx.FileConfig(localFilename=str(root / "config"), style=wx.CONFIG_USE_LOCAL_FILE)
            config.Write("library_folder", str(root / "empty"))
            dialog = RFDesignerDialog(config=config, connector_catalog=lambda: {})
            measurements = []

            def inspect():
                try:
                    for step in (None, 2, 0):
                        if step is not None:
                            dialog.show_step(step)
                        if dialog.current_step == 0:
                            notebook = dialog.library_notebook
                            host = dialog.book.GetCurrentPage()
                            measurements.append((host.GetClientSize(), notebook.GetSize(),
                                                 dialog.new_button.IsShownOnScreen(),
                                                 dialog.table.results.IsShownOnScreen()))
                finally:
                    dialog.EndModal(wx.ID_CANCEL)

            try:
                wx.CallLater(100, inspect)
                dialog.ShowModal()
                self.assertEqual(len(measurements), 2)
                for host, notebook, new_visible, results_visible in measurements:
                    self.assertGreater(host.width, 300)
                    self.assertGreaterEqual(notebook.width, host.width - 2 * dialog.TAB_INSET)
                    self.assertGreaterEqual(notebook.height, host.height - 2 * dialog.TAB_INSET)
                    self.assertTrue(new_visible and results_visible)
            finally:
                dialog.Destroy()
                app.Yield()

    @unittest.skipUnless(os.environ.get("DISPLAY"), "native wx library requires a display")
    def test_native_library_selection_folder_and_publication(self):
        import wx
        from gppo_rf_transition.plugin import RFDesignerDialog

        app = wx.GetApp() or wx.App(False)
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            library = root / "Library"
            config_path = str(root / "config")
            config = wx.FileConfig(localFilename=config_path, style=wx.CONFIG_USE_LOCAL_FILE)
            config.Write("library_folder", str(library))
            config.Flush()
            first_recipe = rf.default_recipe(smd_part())
            second_recipe = rf.default_recipe({**pth_part(), "side": "back"}, 6, 4)
            first = rf.save_artifact(library, rf.make_artifact(first_recipe, "first"))
            second = rf.save_artifact(library, rf.make_artifact(second_recipe, "second"))
            dialog = RFDesignerDialog(config=config)
            try:
                dialog.Show()
                app.Yield()
                self.assertEqual(dialog.catalog[second]["side"], "back")
                self.assertTrue(dialog.new_button.IsEnabled())
                self.assertFalse(dialog.open_button.IsEnabled())
                self.assertFalse(dialog.duplicate_button.IsEnabled())
                dialog.open_transition(first)
                self.assertEqual(dialog.identity_values[1].GetLabel(), "Saved")
                self.assertFalse(dialog.save_button.IsEnabled())
                dialog.table.results.Select(1)
                app.Yield()
                self.assertEqual(dialog.table.selected_key, second)
                self.assertTrue(dialog.open_button.IsEnabled())
                self.assertTrue(dialog.duplicate_button.IsEnabled())
                self.assertEqual(dialog.active_path, first)
                self.assertEqual(dialog.table.results.GetItemFont(0).GetWeight(), wx.FONTWEIGHT_BOLD)
                self.assertNotEqual(dialog.table.results.GetItemFont(1).GetWeight(), wx.FONTWEIGHT_BOLD)

                editor = dialog.recipe_editor
                dialog.show_step(3)
                editor.pages.SetSelection(2)
                trace_width = editor.fields["trace_width"]
                trace_width.SetValue("0.28 mm")
                params = dialog.parameters
                self.assertEqual(dialog.identity_values[1].GetLabel(), "Modified")
                dialog.show_step(0)
                name_filter = dialog.table.filters["name"]
                side_filter = dialog.table.filters["side"]
                side_filter.SetStringSelection("Back")
                name_filter.SetValue("FIRST")
                self.assertEqual(dialog.table.results.GetItemCount(), 0)
                self.assertIsNone(dialog.table.selected_key)
                self.assertFalse(dialog.open_button.IsEnabled())
                self.assertFalse(dialog.duplicate_button.IsEnabled())
                self.assertEqual(dialog.active_path, first)
                self.assertEqual(dialog.parameters, params)
                name_filter.SetValue("OND")
                self.assertEqual(dialog.table.results.GetItemCount(), 1)
                dialog.table.results.Select(0)
                app.Yield()
                self.assertEqual(dialog.table.selected_key, second)

                # Cancelling a switch retains the active draft and authored values.
                with patch.object(dialog, "can_leave_draft", return_value=False):
                    dialog.open_transition(second)
                self.assertEqual(dialog.active_path, first)
                self.assertEqual(dialog.parameters, params)

                # A duplicate reads from the selected saved file, independent of the active draft.
                with (patch.object(dialog, "can_leave_draft", return_value=True),
                      patch("gppo_rf_transition.plugin.TransitionNameDialog") as name_dialog):
                    prompt = name_dialog.return_value.__enter__.return_value
                    prompt.ShowModal.return_value = wx.ID_OK
                    prompt.value = "selected-copy"
                    dialog.duplicate_transition(None)
                copy = rf.artifact_path(library, "selected-copy")
                self.assertEqual(rf.load_artifact(copy)["recipe"], second_recipe)
                self.assertEqual(dialog.active_path, copy)
                self.assertIn(copy, dialog.catalog)

                # New creates a draft without a row until the first successful save.
                with patch("gppo_rf_transition.plugin.TransitionNameDialog") as name_dialog:
                    prompt = name_dialog.return_value.__enter__.return_value
                    prompt.ShowModal.return_value = wx.ID_OK
                    prompt.value = "new"
                    dialog.new_transition(None)
                self.assertEqual(dialog.identity_values[1].GetLabel(), "New · unsaved")
                self.assertFalse(dialog.save_button.IsEnabled())
                self.assertNotIn(rf.artifact_path(library, "new"), dialog.catalog)
                editor.set_recipe(first_recipe)
                dialog.connector.set_part(first_recipe["dependencies"]["base_part"])
                dialog.refresh_draft()

                bad_location = root / "existing-file"
                bad_location.touch()
                dialog.library_folder = bad_location
                with patch.object(dialog, "operation_error") as error:
                    self.assertFalse(dialog.save_transition())
                self.assertIn(str(rf.artifact_path(bad_location, "new")), error.call_args.args[1])
                self.assertEqual(dialog.identity_values[1].GetLabel(), "New · unsaved")
                self.assertTrue(dialog.save_button.IsEnabled())

                other_library = root / "Other library"
                other_library.mkdir()
                with patch("gppo_rf_transition.plugin.wx.DirDialog") as folder_dialog:
                    picker = folder_dialog.return_value.__enter__.return_value
                    picker.ShowModal.return_value = wx.ID_OK
                    picker.GetPath.return_value = str(other_library)
                    dialog.choose_folder(None)
                self.assertEqual(dialog.active_name, "new")
                self.assertTrue(dialog.save_transition())
                self.assertEqual(dialog.active_path, rf.artifact_path(other_library, "new"))
                self.assertEqual(dialog.identity_values[1].GetLabel(), "Saved")
                self.assertFalse(dialog.save_button.IsEnabled())
                saved = wx.FileConfig(localFilename=config_path, style=wx.CONFIG_USE_LOCAL_FILE)
                self.assertEqual(saved.Read("library_folder"), str(other_library))

                active = dialog.active_path
                before = active.read_bytes()
                timestamp = active.stat().st_mtime_ns
                self.assertFalse(dialog.save_transition())
                self.assertEqual(active.stat().st_mtime_ns, timestamp)
                dialog.show_step(3)
                editor.pages.SetSelection(2)
                trace_width.SetValue("0.27 mm")
                params = dialog.parameters
                with patch.object(dialog, "confirm_replace", return_value=False):
                    self.assertFalse(dialog.save_transition())
                self.assertEqual(active.read_bytes(), before)
                self.assertEqual(dialog.identity_values[1].GetLabel(), "Modified")
                with patch.object(dialog, "confirm_replace", return_value=True):
                    self.assertTrue(dialog.save_transition())
                self.assertEqual(rf.load_artifact(active)["recipe"]["parameters"], params)
            finally:
                dialog.Destroy()
                app.Yield()


if __name__ == "__main__":
    unittest.main()
