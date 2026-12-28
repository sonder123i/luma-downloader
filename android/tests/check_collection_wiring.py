"""Offline source contract for both Compose hosts. No rendering or device access."""
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1] / "compose/app/link/mobile"


class CollectionWiring(unittest.TestCase):
    def test_list_actions_reach_both_hosts(self):
        for path in ("MainActivity.kt", "ui/glasmio/GlasmioPreviewApp.kt"):
            with self.subTest(host=path):
                source = (ROOT / path).read_text(encoding="utf8")
                for action in ("expandArchive", "setBiliListOutput", "selectMissingCnSeries"):
                    self.assertIn("viewModel::" + action, source)

    def test_playlist_import_is_explicit_and_single_input(self):
        for path in ("ui/glasmio/GlasmioPreviewApp.kt", "ui/components/GeminiWorkspace.kt"):
            source = (ROOT / path).read_text("utf8")
            self.assertIn("importPlaylist = if (uiState.inputText.trim() == item.url)", source)
        picker = (ROOT / "ui/components/GeminiWorkspace.kt").read_text("utf8").split("private fun PlaylistPicker(", 1)[1].split("private fun WebStreamPanel(", 1)[0]
        self.assertIn("entries.filter { it.id in picked }", picker)
        self.assertNotIn("enqueue(", picker)

    def test_cn_submit_cancel_and_stale_revision(self):
        vm = (ROOT / "LinkViewModel.kt").read_text("utf8")
        for key in ("cn_enqueue:$line", "cn_series_enqueue:$cardId"):
            self.assertIn('parseJobs["' + key + '"]?.let', vm)
            self.assertIn('submitCnEntries("' + key + '"', vm)
        batch = vm.split("private fun submitCnEntries(", 1)[1].split("fun inspectBiliList(", 1)[0]
        self.assertLess(batch.index("parseJobs[jobKey] = job"), batch.index("job.start()"))
        self.assertIn("parseJobs.remove(jobKey, owner) && revision == rev", batch)
        self.assertGreater(batch.rindex("if (!isActive || revision != rev) break"), batch.index("blockStateBlocking(hash)"))
        self.assertIn('parseJobs.remove("archive_parts:$cardId")?.cancel()', vm)
        self.assertIn("if (!pendingWeb.add(id)) return", vm)
        self.assertIn("job.invokeOnCompletion { pendingWeb.remove(id) }", vm)

    def test_account_routes_and_privacy(self):
        for path in ("ui/components/AboutSheet.kt", "ui/glasmio/GlasmioPreviewApp.kt",
                     "ui/components/GeminiWorkspace.kt"):
            self.assertIn("AccountsActivity::class.java", (ROOT / path).read_text(encoding="utf8"))
        activity = (ROOT / "AccountsActivity.kt").read_text(encoding="utf8")
        self.assertNotIn("FLAG_SECURE", activity)
        self.assertNotIn("addJavascriptInterface", activity)
        self.assertNotIn("evaluateJavascript", activity)
        self.assertIn("setAcceptThirdPartyCookies(this, false)", activity)
        manifest = (ROOT.parents[3] / "AndroidManifest.xml").read_text(encoding="utf8")
        self.assertIn('android:name=".AccountsActivity" android:exported="false"', manifest)

    def test_attachment_retry_uses_displayed_snapshot(self):
        for path in ("ui/components/TasksSurface.kt", "ui/glasmio/GlasmioPreviewApp.kt"):
            source = (ROOT / path).read_text(encoding="utf8")
            self.assertIn("onRetryAttachments(uiState.failedAttachments)", source)
        for path, count in (("MainActivity.kt", 2), ("ui/glasmio/GlasmioPreviewApp.kt", 1)):
            source = (ROOT / path).read_text(encoding="utf8")
            self.assertEqual(source.count("viewModel::retryFailedAttachments"), count)

    def test_each_host_passes_the_current_card(self):
        for path in ("ui/glasmio/GlasmioPreviewApp.kt", "ui/components/GeminiWorkspace.kt"):
            with self.subTest(host=path):
                source = (ROOT / path).read_text(encoding="utf8")
                call = source.split("ParsedResultCard(", 1)[1].split("onToggleDirectOption =", 1)[0]
                for state in ("cnSeriesState", "biliListState", "biliOpusState"):
                    self.assertIn(f"{state} = uiState.{state}s[item.cardId]", call)

    def test_short_link_dispatches_before_video_lookup(self):
        vm = (ROOT / "LinkViewModel.kt").read_text(encoding="utf8")
        entry = vm.split("fun inspectBiliVideo(", 1)[1].split("private fun inspectBiliVideoUrl", 1)[0]
        self.assertIn("Kind.SHORT_LINK", entry)
        self.assertLess(entry.index("inspectBiliList(item)"), entry.index("inspectBiliVideoUrl("))
        ui = (ROOT / "ui/components/GeminiWorkspace.kt").read_text(encoding="utf8")
        branch = ui.split("LinkPlanner.Kind.BILI, LinkPlanner.Kind.BILI_LIST ->", 1)[1]
        self.assertIn("if (biliOpusState != null)", branch)
        self.assertIn("if (biliListState != null", branch)


if __name__ == "__main__":
    unittest.main()
