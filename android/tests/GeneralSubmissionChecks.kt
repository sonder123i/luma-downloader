package app.link.mobile

/** Compile with GeneralDownloadController.kt and the current manager. No Android runtime needed. */
fun main() {
    val single = GeneralDownloadUiState(singleInput = "https://fixture.invalid/a", checksum = "a".repeat(64))
    val edited = single.copy(checksum = "b".repeat(64))
    check(!edited.matchesDraft(single, false))
    check(edited.afterSubmission(single, null) == edited)
    val changedUrl = single.copy(singleInput = "https://fixture.invalid/b")
    check(changedUrl.afterSubmission(single, null) == changedUrl)
    val accepted = single.afterSubmission(single, null)
    check(accepted.singleInput.isEmpty() && accepted.checksum.isEmpty())

    val batch = single.copy(pageTab = 1, batchInput = "one\ntwo")
    val result = GeneralDownloadManager.ImportResult().apply {
        added = 1
        skipped = 1
        recoveryDrafts = 1
        remaining = "two"
    }
    val partial = batch.afterSubmission(batch, result)
    check(partial.batchInput == "two" && partial.pageTab == 1)
    check(partial.errorText.contains("原链接") && partial.noticeText.isEmpty())
    check(partial.singleInput == single.singleInput && partial.checksum == single.checksum)
    val newer = batch.copy(batchInput = "three")
    check(newer.afterSubmission(batch, result) == newer)

    result.remaining = ""
    result.recoveryDrafts = 0
    result.added = 0
    val duplicates = batch.afterSubmission(batch, result)
    check(duplicates.noticeText.contains("未重复添加") && duplicates.errorText.isEmpty())
    result.added = 1
    val complete = batch.afterSubmission(batch, result)
    check(complete.batchInput.isEmpty() && complete.pageTab == 0)
    val switched = batch.copy(pageTab = 2, noticeText = "other").afterSubmission(batch, result)
    check(switched.pageTab == 2 && switched.noticeText == "other")
    val paused = GeneralTaskRow(
        taskId = "paused", filename = "sample", category = "file", status = "paused",
        statusText = "", done = 5, size = 10, speedBps = 0, message = "",
        needsOriginalLink = false, canOpen = false, digest = "", priority = 1,
    )
    val missing = paused.copy(taskId = "missing", status = "failed", needsOriginalLink = true)
    val failed = missing.copy(taskId = "failed", needsOriginalLink = false)
    val done = paused.copy(taskId = "done", status = "completed")
    val mixed = single.copy(tasks = listOf(paused, missing, failed, done),
        selectedIds = setOf("missing", "failed", "done", "stale"))
    check(!missing.canResume && paused.canResume && failed.canResume)
    check(mixed.resumeTargets() == listOf("failed"))
    check(mixed.copy(selectedIds = setOf("missing")).resumeTargets().isEmpty())
    check(partial.errorText.contains("补原链接"))
    val running = paused.copy(taskId = "running", status = "running")
    val saving = paused.copy(taskId = "saving", status = "saving")
    val all = mixed.withRows(mixed.tasks + running + saving).toggleAllVisible()
    check(all.selectedIds == setOf("running", "failed", "paused", "missing"))
    check(all.pauseTargets() == listOf("running"))
    check(all.resumeTargets() == listOf("paused", "failed"))
    check(all.cancelTargets().keys == all.selectedIds)
    check(all.toggleAllVisible().selectedIds.isEmpty())
    val filtered = all.filteredBy(GeneralTaskFilter.FAILED)
    check(filtered.selectedIds.isEmpty())
    check(filtered.visibleRows() == listOf(missing, failed))
    val chosen = filtered.toggleAllVisible()
    check(chosen.selectedIds == setOf("failed", "missing"))
    check(chosen.resumeTargets() == listOf("failed") && chosen.pauseTargets().isEmpty())
    check(chosen.cancelTargets() == mapOf("missing" to "failed", "failed" to "failed"))
    check(chosen.withRows(listOf(running, failed.copy(status = "completed"))).selectedIds.isEmpty())
    check(all.filteredBy(GeneralTaskFilter.ACTIVE).visibleRows() == listOf(running, saving))
    check(all.filteredBy(GeneralTaskFilter.DONE).toggleAllVisible().selectedIds.isEmpty())
    check(all.filteredBy(GeneralTaskFilter.MISSING).visibleRows() == listOf(missing))
    check(chosen.afterSubmission(chosen, null).taskFilter == GeneralTaskFilter.ALL)
    val a = failed.copy(filename = "旅行-ZIP.zip", createdAt = 2, size = 11)
    val b = running.copy(filename = "Archive.Zip", createdAt = 1, size = -1)
    val c = done.copy(filename = "notes.txt", createdAt = 3, completedAt = 8, size = 32)
    val d = c.copy(taskId = "old", filename = "旅行.txt", completedAt = 7, size = 32)
    val list = all.withRows(listOf(a, b, d, c))
    val zip = list.searchingFor(" .zIP ")
    check(zip.visibleRows() == listOf(a, b))
    check(zip.selectedIds.isEmpty())
    check(zip.toggleAllVisible().selectedIds == setOf(a.taskId, b.taskId))
    check(zip.filteredBy(GeneralTaskFilter.FAILED).visibleRows() == listOf(a))
    check(list.searchingFor("旅行").visibleRows() == listOf(a, d))
    check(list.searchingFor("no-match").toggleAllVisible().selectedIds.isEmpty())
    val hidden = list.searchingFor("Archive").copy(selectedIds = setOf(a.taskId, b.taskId))
    check(hidden.resumeTargets().isEmpty() && hidden.pauseTargets() == listOf(b.taskId))
    check(hidden.cancelTargets().keys == setOf(b.taskId))
    check(hidden.withRows(listOf(b.copy(filename = "renamed.zip"))).selectedIds.isEmpty())
    check(list.copy(taskSort = GeneralTaskSort.FINISHED).visibleRows() == listOf(c, d, a, b))
    check(list.copy(taskSort = GeneralTaskSort.NEWEST).visibleRows() == listOf(d, c, a, b))
    check(list.copy(taskSort = GeneralTaskSort.SIZE).visibleRows() == listOf(d, c, a, b))
    check(zip.copy(taskSort = GeneralTaskSort.NAME).visibleRows() == listOf(b, a))
    check(list.tasks == listOf(a, b, d, c))
    check(zip.afterSubmission(list, null).fileQuery == zip.fileQuery)
    check(zip.afterSubmission(zip, null).fileQuery.isEmpty())
    val product = c.copy(canOpen = true, digest = "F".repeat(64))
    check(product.canCopyVerified)
    check(!product.copy(status = "failed").canCopyVerified)
    check(!product.copy(digest = "").canCopyVerified)
    check(!product.copy(digest = "x".repeat(64)).canCopyVerified)
    val inspecting = list.withRows(listOf(product)).copy(openingId = product.taskId)
    check(inspecting.canFinishOpen(product))
    check(!inspecting.copy(pageTab = 1).canFinishOpen(product))
    check(!inspecting.withRows(emptyList()).canFinishOpen(product))
    check(!inspecting.withRows(listOf(product.copy(digest = "0".repeat(64)))).canFinishOpen(product))
    check(!inspecting.filteredBy(GeneralTaskFilter.FAILED).canFinishOpen(product))
    check(!inspecting.searchingFor("missing").canFinishOpen(product))
    check(!inspecting.copy(openingId = null).canFinishOpen(product))

    val media = "content://media/external/downloads/1"
    fun probe(length: () -> Long?) =
        inspectProduct(32, { media }, { length() }, { "text/plain" })
    check(probe { 32 } == ProductCheck(media, "text/plain"))
    check(probe { -1 }.location == media)
    check(probe { 0 }.issue.contains("大小"))
    check(probe { 33 }.location.isEmpty())
    check(probe { null }.issue.contains("暂时"))
    check(probe { throw java.io.FileNotFoundException("private") }.issue.contains("移动"))
    check(probe { throw SecurityException("private") }.issue.contains("权限"))
    check(probe { throw java.io.IOException("private") }.issue.contains("存储设备"))
    check(probe { throw IllegalStateException("private") }.issue.contains("暂时"))
    check(inspectProduct(0, { media }, { 72L }, { null }) == ProductCheck(media))
    check(inspectProduct(32, { null }, { error("unexpected read") }, { null }).issue.contains("确认"))
    check(inspectProduct(32, { "content://media.fake/x" }, { error("unexpected read") }, { null }).issue.contains("确认"))
    check(inspectProduct(32, { media }, { 32L }, { throw IllegalArgumentException() }).issue.contains("失效"))
    check(runCatching { probe { throw java.util.concurrent.CancellationException() } }
        .exceptionOrNull() is java.util.concurrent.CancellationException)
    val cancelOne = FileConfirmation(running, FileAction.CANCEL)
    check(cancelOne.stillApplies(all))
    check(cancelOne.stillApplies(all.withRows(listOf(running.copy(done = 9)))))
    check(!cancelOne.stillApplies(all.withRows(listOf(running.copy(status = "completed")))))
    check(!cancelOne.stillApplies(all.withRows(listOf(running.copy(filename = "changed")))))
    check(!cancelOne.stillApplies(all.searchingFor("missing")))
    check(!cancelOne.stillApplies(all.filteredBy(GeneralTaskFilter.FAILED)))
    check(!cancelOne.stillApplies(all.copy(pageTab = 2)))
    check(!FileConfirmation(running, FileAction.REMOVE).stillApplies(all))
    check(!FileConfirmation(saving, FileAction.REMOVE).stillApplies(all))
    check(!FileConfirmation(done, FileAction.CANCEL).stillApplies(all))
    check(FileConfirmation(paused, FileAction.REMOVE).stillApplies(all))
    val removeProduct = FileConfirmation(product, FileAction.REMOVE)
    check(!removeProduct.stillApplies(inspecting))
    check(removeProduct.stillApplies(inspecting.copy(openingId = null)))
    check(removeProduct.explanation.contains("文件会保留"))
    check(!removeProduct.stillApplies(inspecting.copy(openingId = null, tasks = emptyList())))
    val primary = "content://media/external_primary/downloads/42"
    check(inspectProduct(32, { primary }, { 32L }, { null }).location == primary)
    var reads = 0
    for (invalid in listOf(media + "?x", media + "/other", "content://media/external/images/42",
            "content://media/external/downloads/0", "file:///fake")) {
        check(inspectProduct(32, { invalid }, { reads++; 32L }, { null }).location.isEmpty())
    }
    check(reads == 0)
    check(GeneralFilePlan.extension("报告 #2 (1).PDF") == "pdf")
    check(GeneralFilePlan.extension("下载 文件") == "")
    check(GeneralFilePlan.extension("资料.tar.GZ") == "gz")
    check(GeneralFilePlan.extension(null) == "")
    check(productMime("报告 #2 (1).PDF", "application/octet-stream") {
        if (it == "pdf") "application/pdf" else null
    } == "application/pdf")
    check(productMime("样本.mp4", "video/special") { error("override") } == "video/special")
    check(productMime("文件.apk", null) { error("installer fallback") } == "*/*")
    check(productMime("图片 1.PNG", null) { "image/$it" } == "image/png")
    check(productMime("文档.md", "application/octet-stream") { null } == "application/octet-stream")
    check(productMime("opaque", null) { error("unknown extension") } == "*/*")
    println("PASS 103 Kotlin submission, recovery, product, MIME and confirmation checks")
}
