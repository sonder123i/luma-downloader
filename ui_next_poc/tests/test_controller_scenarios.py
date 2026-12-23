"""P4 checks: Scenarios S1-S6 & Keyboard Matrix K1-K8 via MockStageController."""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from ui_next_poc.mock_controller import MockStageController


def _ensure_app() -> QGuiApplication:
    return QGuiApplication.instance() or QGuiApplication([])


class TestControllerScenarios(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._app = _ensure_app()

    def test_s1_dock_mixed_parse_and_write_only_secret(self) -> None:
        ctrl = MockStageController(initial_fixture="bili-parts")
        ctrl.submitMixedText(
            "bilibili BV0000000009 提取码 ab12\n"
            "quark pan.quark.cn/s/sample1\n"
            "not a real downloadable line"
        )
        m = ctrl.parsedEntriesModel
        self.assertEqual(m.count, 3)
        self.assertEqual(m.issueCount, 1)
        self.assertGreaterEqual(m.readyCount, 1)

        # Ensure plaintext secret never appears anywhere in model data roles
        roles = m.roleNames()
        quark_key = ""
        for r in range(m.rowCount()):
            idx = m.index(r, 0)
            row_dict = {name.data().decode(): m.data(idx, role) for role, name in roles.items()}
            serialized = repr(row_dict)
            self.assertNotIn("ab12", serialized)
            self.assertNotIn("http://", serialized)
            self.assertNotIn("https://", serialized)
            if row_dict["source"] == "quark":
                quark_key = row_dict["entryKey"]

        self.assertTrue(quark_key)
        rejected_signals: list[tuple[str, str]] = []
        ctrl.secretRejected.connect(lambda ek, reason: rejected_signals.append((ek, reason)))
        ctrl.provideSecret(quark_key, "bad0")
        self.assertEqual(len(rejected_signals), 1)
        self.assertEqual(m.get_entry(quark_key)["passwordState"], "rejected")

        ctrl.provideSecret(quark_key, "ok88")
        self.assertEqual(m.get_entry(quark_key)["passwordState"], "provided")
        self.assertEqual(m.get_entry(quark_key)["status"], "ready")
        self.assertNotIn("ok88", repr(m.get_entry(quark_key)))

    def test_s2_poster_stage_ambient_and_subitems(self) -> None:
        ctrl = MockStageController(initial_fixture="bili-parts")
        self.assertTrue(ctrl.ambientPalette["contrastPassed"])
        self.assertEqual(ctrl.selectedEntryKey, "e:bili-parts")
        # Done P1 must refuse uncheck
        ctrl.setSubItemChecked("e:bili-parts", "it:bili-p1", False)
        p1 = next(s for s in ctrl.parsedEntriesModel.get_entry("e:bili-parts")["subItems"] if s["itemKey"] == "it:bili-p1")
        self.assertTrue(p1["checked"])
        self.assertFalse(p1["selectable"])

        # Todo P2 toggles cleanly
        ctrl.setSubItemChecked("e:bili-parts", "it:bili-p2", False)
        self.assertFalse(ctrl.canEnqueueSelected)
        ctrl.setSubItemChecked("e:bili-parts", "it:bili-p2", True)
        self.assertTrue(ctrl.canEnqueueSelected)

    def test_s3_pan_optical_axis_search_and_providers(self) -> None:
        ctrl = MockStageController(initial_fixture="pan-quark")
        pm = ctrl.panBrowserModel
        self.assertEqual(pm.provider, "quark")
        self.assertEqual(len(pm.breadcrumbs), 2)
        self.assertTrue(pm.canAdd)

        # Locked row refuses check mutation
        ctrl.panSetChecked("entry:f-302", True)
        idx_locked = next(
            i for i in range(pm.rowCount())
            if pm.data(pm.index(i, 0), pm._key_to_role["rowKey"]) == "entry:f-302"
        )
        self.assertFalse(pm.data(pm.index(idx_locked, 0), pm._key_to_role["checked"]))

        # Enter subfolder & go back
        ctrl.panActivateRow("entry:d-201")
        self.assertEqual(len(pm.breadcrumbs), 3)
        ctrl.panGoBack()
        self.assertEqual(len(pm.breadcrumbs), 2)

        # Search with keepAcrossFilters=False unchecks hidden rows
        ctrl.panSetKeepAcrossFilters(False)
        ctrl.panSearch("光学")
        self.assertEqual(pm.viewMode, "search")
        self.assertEqual(pm.checkedCount, 0)

        # 123 pan never leaks nickname & preserves cleanup state
        ctrl.loadFixture("pan-pan123")
        self.assertEqual(pm.accountLabel, "已登录")
        f_idx = next(
            i for i in range(pm.rowCount())
            if pm.data(pm.index(i, 0), pm._key_to_role["rowType"]) == "file"
        )
        self.assertEqual(pm.data(pm.index(f_idx, 0), pm._key_to_role["transferState"]), "cleanup_pending")

        # MEGA loginless
        ctrl.loadFixture("mega")
        self.assertEqual(pm.accountState, "loginless")
        self.assertFalse(pm.needsLogin)

    def test_s4_queue_island_waveform_stages_and_diagnostics(self) -> None:
        ctrl = MockStageController(initial_fixture="bili-parts")
        enqueued: list[tuple[str, str]] = []
        ctrl.entryEnqueued.connect(lambda ek, tk: enqueued.append((ek, tk)))
        added = ctrl.enqueueSelected()
        self.assertEqual(added, 1)
        self.assertEqual(len(enqueued), 1)
        self.assertEqual(ctrl.downloadQueueModel.totalCount, 1)
        self.assertGreater(ctrl.totalSpeedBytesPerSec, 0.0)

        # Verified fixture enforces blank transferText & empty chunkMap/waveform
        ctrl.loadFixture("queue-verified")
        t_ok = ctrl.downloadQueueModel.get_task("video:t-ok-01")
        self.assertEqual(t_ok["transferText"], "")
        self.assertEqual(t_ok["speedBytesPerSec"], 0.0)
        self.assertEqual(t_ok["chunkMap"], [])
        self.assertEqual(t_ok["waveform"], [])

        # Failed retry diagnostics never leak paths/URLs
        ctrl.loadFixture("queue-failed-retry")
        ctrl.copyDiagnostic("pan:p-q-01")
        copied = ctrl.last_copied_text()
        self.assertIn("登录或权限", copied)
        self.assertNotIn("C:/mock", copied)
        self.assertNotIn("http", copied)

    def test_s5_history_relocate_and_copy_path(self) -> None:
        ctrl = MockStageController(initial_fixture="queue-verified")
        hm = ctrl.historyArchiveModel
        self.assertEqual(hm.totalCount, 2)
        first_id = hm.data(hm.index(0, 0), hm._key_to_role["historyId"])
        second_id = hm.data(hm.index(1, 0), hm._key_to_role["historyId"])
        # Reverse-chronological order
        self.assertGreaterEqual(
            hm.get_entry(first_id)["activityAtMs"],
            hm.get_entry(second_id)["activityAtMs"],
        )

        # Relocate missing file flips missing -> present
        self.assertEqual(hm.get_entry("h:verified-01")["missingCount"], 1)
        ctrl.historyRelocate("h:verified-01", "t-ok-02")
        self.assertEqual(hm.get_entry("h:verified-01")["missingCount"], 0)
        self.assertEqual(hm.get_entry("h:verified-01")["status"], "downloaded")

        # Copy path copies ONLY local path
        ctrl.historyCopyPath("h:verified-01", "t-ok-01")
        self.assertEqual(ctrl.last_copied_text(), "C:/mock/Downloads/成品样片-1080p.mp4")

        # Reopen pan history switches route cleanly
        ctrl.historyReopen("h:quark-archived-02")
        self.assertEqual(ctrl.activeRoute, "pan")

    def test_s6_inspector_params_whitelist_and_coupled_rules(self) -> None:
        ctrl = MockStageController(initial_fixture="youtube-playlist")
        rejected: list[tuple[str, str]] = []
        ctrl.paramRejected.connect(lambda k, r: rejected.append((k, r)))

        self.assertFalse(ctrl.updateParams({"unknownKey": 123}))
        self.assertTrue(ctrl.paramsError)
        self.assertEqual(rejected[-1][0], "unknownKey")

        # Coupled rule: webSpeedLimitKiB > 0 & webConnections != 1 rejected atomically
        self.assertFalse(ctrl.updateParams({"webSpeedLimitKiB": 1024, "webConnections": 4}))
        self.assertEqual(ctrl.params["webSpeedLimitKiB"], 0)

        # Changing webSpeedLimitKiB alone coerces webConnections -> 1 cleanly
        self.assertTrue(ctrl.updateParams({"webSpeedLimitKiB": 1024}))
        self.assertEqual(ctrl.params["webConnections"], 1)
        self.assertEqual(ctrl.paramsError, "")

        # Readonly proxy rejection
        self.assertFalse(ctrl.updateParams({"proxyMode": "manual"}))

    def test_k1_k8_keyboard_routing_and_escape_stack(self) -> None:
        ctrl = MockStageController(initial_fixture="bili-parts")
        self.assertTrue(ctrl.handleKey("3", "Ctrl"))
        self.assertEqual(ctrl.activeRoute, "pan")
        self.assertTrue(ctrl.handleKey("4", "Ctrl"))
        self.assertEqual(ctrl.activeRoute, "queue")
        self.assertTrue(ctrl.handleKey("5", "Ctrl"))
        self.assertEqual(ctrl.activeRoute, "history")
        self.assertTrue(ctrl.handleKey("1", "Ctrl"))
        self.assertEqual(ctrl.activeRoute, "entry")

        ctrl.setFocusRegion("stage")
        self.assertTrue(ctrl.handleKey("V", "Ctrl"))
        self.assertTrue(ctrl.commandDockExpanded)

        ctrl.setInspectorOpen(True)
        ctrl.settingsOpen = True
        self.assertTrue(ctrl.handleKey("Escape", ""))
        self.assertFalse(ctrl.settingsOpen)
        self.assertTrue(ctrl.inspectorOpen)
        self.assertTrue(ctrl.handleKey("Escape", ""))
        self.assertFalse(ctrl.inspectorOpen)
        self.assertTrue(ctrl.handleKey("Escape", ""))
        self.assertFalse(ctrl.commandDockExpanded)


if __name__ == "__main__":
    unittest.main()
