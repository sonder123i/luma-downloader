package app.link.mobile

import kotlinx.coroutines.CoroutineStart
import kotlinx.coroutines.cancelAndJoin
import kotlinx.coroutines.launch
import kotlinx.coroutines.runBlocking

/** Compile together with LinkViewModel.kt. Uses production batch state without a device. */
fun main() = runBlocking {
    val ids = (1L..60L).toList()
    val pages = (1..60).toList()
    val initial = BiliCardState(checkedPartCids = ids.toSet(), wifiOnly = true, multiTargetQuality = 80)
    fun preview(card: BiliCardState) = requireNotNull(BiliMultiSelect.preview(
        card.checkedPartCids, ids, pages, card.attemptedPartCids))
    val pending = BiliBatchAttempt(preview(initial), 80)
    var card = pending.begin(initial)
    check(card.batchBusy && card.checkedPartCids == ids.drop(50).toSet())
    val lazyJob = launch(start = CoroutineStart.LAZY) { error("cancelled job started") }
    var restores = 0
    pending.track(lazyJob) { card = it.finish(card); restores++ }
    lazyJob.cancelAndJoin()
    check(!lazyJob.start() && card == initial && restores == 1)

    val rejected = BiliBatchAttempt(preview(card), 80)
    card = rejected.begin(card)
    val failure = launch(start = CoroutineStart.LAZY) {
        rejected.completed = true
    }
    rejected.track(failure) { card = it.finish(card) }
    failure.start()
    failure.join()
    check(!card.batchBusy && card.checkedPartCids == initial.checkedPartCids)
    check(preview(card).labels == (51..60).map { "P$it" })

    val tail = BiliBatchAttempt(preview(card), 80)
    card = tail.begin(card)
    val job = launch(start = CoroutineStart.LAZY) {
        tail.submission.accepted(51L, 80)
        tail.submission.accepted(52L, 64)
        throw kotlinx.coroutines.CancellationException("stop after second receipt")
    }
    tail.track(job) { card = it.finish(card) }
    job.start()
    job.join()
    check(job.isCancelled && !card.batchBusy)
    check(card.checkedPartCids == initial.checkedPartCids - setOf(51L, 52L))
    check(preview(card).batch == (53L..60L).toSet())
    check(card.wifiOnly && card.multiTargetQuality == 80)
    card = card.copy(checkedPartCids = card.checkedPartCids - 55L)
    check(55L !in preview(card).batch)
    val finalTail = BiliBatchAttempt(preview(card), 80)
    card = finalTail.begin(card)
    finalTail.preview.batch.forEach { finalTail.submission.accepted(it, 80) }
    finalTail.completed = true
    card = finalTail.finish(card)
    check(card.checkedPartCids == (1L..50L).toSet() && card.attemptedPartCids.isEmpty())
    check(preview(card).batch == card.checkedPartCids)
    println("PASS 11 Bili card and coroutine checks")
}
