"""RF connector browsing against active native KiCad library tables."""
import json
from pathlib import Path
from threading import Event
import tempfile
import unittest
from unittest.mock import Mock, patch

try:
    import pcbnew
except ModuleNotFoundError:
    pcbnew = None


@unittest.skipUnless(pcbnew, "requires KiCad")
class ConnectorCatalogTests(unittest.TestCase):
    def test_nested_tables_project_alias_hidden_entries_and_mapping_failure(self):
        from plugins.gppo_rf_transition import catalog
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            project = root / "board"
            project.mkdir()
            local = project / "ActualDirectory.pretty"
            local.mkdir()
            source = local / "Specified.kicad_mod"
            source.write_text('(footprint "Specified" (pad "S" thru_hole circle (at 0 0)) '
                              '(pad "G" smd custom (at 1 0)) (pad "" np_thru_hole circle (at 0 0)))')
            (root / "fp-lib-table").write_text('(fp_lib_table (lib (name "nested") (type "Table") '
                                              '(uri "more-libraries")))')
            (root / "more-libraries").write_text('(fp_lib_table (lib (name "Loop") (type "Table") '
                                                '(uri "fp-lib-table")) (lib (name "Disabled") '
                                                '(type "KiCad") (uri "board/ActualDirectory.pretty")) '
                                                '(lib (name "Production") (type "KiCad") (uri "Other.pretty")))')
            (root / "kicad_common.json").write_text(json.dumps({"libraries": {"overrides": {
                str(root / "more-libraries"): {"Disabled": {"hidden": True}}
            }}}))
            (project / "fp-lib-table").write_text('(fp_lib_table (lib (name "Production") (type "KiCad") '
                                                  '(uri "${KIPRJMOD}/ActualDirectory.pretty")))')
            runtime = Mock()
            runtime.SETTINGS_MANAGER.GetUserSettingsPath.return_value = str(root)
            runtime.GetBoard.return_value.GetFileName.return_value = str(project / "demo.kicad_pcb")
            runtime.ResolveUriByEnvVars.side_effect = lambda value, _: value.replace("${KIPRJMOD}", str(project))
            with patch.object(catalog, "pcbnew", runtime), patch.object(catalog, "_pad_summary") as summary:
                scanners = catalog.connector_libraries()
                self.assertEqual(set(scanners), {"Production"})
                summary.assert_not_called()
                scan = scanners["Production"]
            part, = scan(Event())
            self.assertEqual((part.library_id, part.path, part.pin_type, part.pads),
                             ("Production:Specified", source, "Through-hole", ("S", "G")))
            source.write_text('(footprint "Specified" (pad "SIG" smd circle (at 0 0)))')
            part, = scan(Event())
            self.assertEqual((part.pin_type, part.pads), ("SMD", ("SIG",)))

    def test_global_table_works_without_an_open_project(self):
        from plugins.gppo_rf_transition import catalog
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            library = root / "RF.pretty"
            library.mkdir()
            (library / "Mystery.kicad_mod").write_text('(footprint "bad"')
            (root / "fp-lib-table").write_text('(fp_lib_table (lib (name "RF") (type "KiCad") '
                                              '(uri "${CUSTOM_RF}/RF.pretty")))')
            runtime = Mock()
            runtime.SETTINGS_MANAGER.GetUserSettingsPath.return_value = tmp
            runtime.GetBoard.return_value = None
            with patch.object(catalog, "pcbnew", runtime), patch.dict("os.environ", CUSTOM_RF=tmp):
                part, = catalog.connector_libraries()["RF"](Event())
            self.assertEqual((part.library_id, part.pin_type, part.pads), ("RF:Mystery", "—", ()))
