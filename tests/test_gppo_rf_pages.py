"""Native checks for the RF Designer's Connector and Layers pages."""

import os
from pathlib import Path
import shutil
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "plugins"))

try:
    import pcbnew
except ModuleNotFoundError:
    pcbnew = None


@unittest.skipUnless(pcbnew, "native KiCad runtime required")
class RFPageTests(unittest.TestCase):
    def test_catalog_preserves_library_alias_and_indexes_unique_default_signal(self):
        from gppo_rf_transition.catalog import connector_catalog, default_pin_type
        from gppo_rf_transition.native import read_base_part

        with tempfile.TemporaryDirectory() as temporary:
            settings = Path(temporary)
            library = settings / "Sources.pretty"
            library.mkdir()
            example = (ROOT / "examples/gppo_demo/library/Example.pretty"
                       / "GPPO_B012_L13_01_EXPERIMENTAL.kicad_mod")
            approved = library / example.name
            shutil.copyfile(example, approved)
            cases = {
                "SMD": ('(pad "1" smd circle (at 0 0))', "SMD"),
                "Duplicate": ('(pad "1" smd circle (at 0 0)) (pad "1" thru_hole circle (at 0 0))', None),
                "Renumbered": ('(pad "S" smd circle (at 0 0))', None),
                "Off-center": ('(pad "1" smd circle (at 1 0))', None),
            }
            for name, (pads, _) in cases.items():
                (library / f"{name}.kicad_mod").write_text(f'(footprint "{name}" {pads})', encoding="utf-8")
            (settings / "fp-lib-table").write_text(
                '(fp_lib_table (lib (name "Approved RF") (type "KiCad") (uri "Sources.pretty")))',
                encoding="utf-8",
            )
            with (
                patch.object(pcbnew.SETTINGS_MANAGER, "GetUserSettingsPath", return_value=str(settings)),
                patch.object(pcbnew, "GetBoard", return_value=None),
            ):
                parts, findings = connector_catalog()
            self.assertEqual(findings, [])
            expected_id = f"Approved RF:{approved.stem}"
            self.assertEqual(parts[(expected_id, approved)], "Global")
            self.assertEqual(default_pin_type(approved), "PTH")
            self.assertEqual(read_base_part(approved, approved=True, part_id=expected_id)["part_id"], expected_id)
            for name, (_, expected) in cases.items():
                with self.subTest(footprint=name):
                    self.assertEqual(default_pin_type(library / f"{name}.kicad_mod"), expected)

    @unittest.skipUnless(os.environ.get("DISPLAY"), "native wx pages require a display")
    def test_connector_combines_filters_after_indexing_and_layers_preserve_physical_exit(self):
        import wx
        from gppo_rf_transition.pages import ConnectorPage, LayersPage

        app = wx.GetApp() or wx.App(False)
        frame = wx.Frame(None, size=(1200, 750))
        self.addCleanup(app.Yield)
        self.addCleanup(frame.Destroy)
        tabs = wx.Notebook(frame)
        changes = []
        connector = ConnectorPage(tabs, lambda: changes.append("connector"))
        layers = LayersPage(tabs, lambda: changes.append("layers"))
        tabs.AddPage(connector, "Connector")
        tabs.AddPage(layers, "Layers")
        frame.Show()

        with tempfile.TemporaryDirectory() as temporary:
            catalog = {}
            for name, library, pad_type in (("GPPO-SMD", "Approved", "smd"),
                                            ("GPPO-PTH", "Approved", "thru_hole"),
                                            ("GPPO-Other", "Other", "thru_hole"),
                                            ("Other", "Approved", "thru_hole")):
                source = Path(temporary) / f"{name}.kicad_mod"
                source.write_text(f'(footprint "{name}" (pad "1" {pad_type} circle (at 0 0)))', encoding="utf-8")
                catalog[(f"{library}:{name}", source)] = "Global"
            with patch("gppo_rf_transition.pages.connector_catalog", return_value=(catalog, [])):
                connector.refresh_catalog()
            query, libraries, pin_type = connector.table.filters
            query.SetValue("gppo")
            libraries.SetStringSelection("Approved")
            pin_type.SetStringSelection("Through-hole")
            connector._filter()
            deadline = time.monotonic() + 5
            while connector.index_timer.IsRunning() and time.monotonic() < deadline:
                app.Yield()
                time.sleep(.02)
            self.assertEqual([row[1] for row in connector.table.rows.rows], [
                ("GPPO-PTH", "Approved", "Through-hole"),
            ])

        tabs.SetSelection(1)
        layers.set_connector(None, "back")
        self.assertEqual(layers.preview.side, "back")
        self.assertEqual(layers.get_layers(), (4, 3))
        for count, expected in ((7, (7, 3)), (3, (3, None))):
            layers.count.SetValue(count)
            layers._change_count(wx.CommandEvent(wx.EVT_SPINCTRL.typeId))
            self.assertEqual(layers.get_layers(), expected)
        self.assertTrue(layers.required.IsShown())
        self.assertEqual(layers.exit.GetItems(), ["L2"])
        layers.exit.SetSelection(0)
        layers._change_exit(None)
        self.assertEqual(layers.preview._rows(), [
            (1, "Top · L1"), (2, "Signal exit · L2"), (3, "Bottom · L3"),
        ])
        self.assertFalse(layers.required.IsShown())
        self.assertEqual(changes, ["layers", "layers", "layers"])


if __name__ == "__main__":
    unittest.main()
