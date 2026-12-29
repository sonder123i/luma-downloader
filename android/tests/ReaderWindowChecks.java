package app.link.mobile;

import java.io.File;
import java.util.List;
import java.util.concurrent.*;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.function.Function;
import kotlin.Unit;
import kotlin.ResultKt;
import kotlin.coroutines.*;

public class ReaderWindowChecks {
    static final ExecutorService ui = Executors.newSingleThreadExecutor();
    static <T> CompletableFuture<T> call(Function<Continuation<T>, Object> action) {
        var result = new CompletableFuture<T>();
        ui.execute(() -> {
            try {
                var continuation = new Continuation<T>() {
                    public CoroutineContext getContext() {
                        return kotlinx.coroutines.ExecutorsKt.from(ui);
                    }
                    @SuppressWarnings("unchecked")
                    public void resumeWith(Object value) {
                        try { ResultKt.throwOnFailure(value); result.complete((T)value); }
                        catch (Throwable e) { result.completeExceptionally(e); }
                    }
                };
                Object value = action.apply(continuation);
                if (value != kotlin.coroutines.intrinsics.IntrinsicsKt.getCOROUTINE_SUSPENDED())
                    continuation.resumeWith(value);
            } catch (Throwable e) { result.completeExceptionally(e); }
        });
        return result;
    }
    static void check(boolean ok) { if (!ok) throw new AssertionError(); }
    static void pause(long ms) {
        try { Thread.sleep(ms); } catch (InterruptedException e) { throw new AssertionError(e); }
    }

    public static void main(String[] args) throws Exception {
        var pace = new ReadingPace();
        check(pace.observe(0, 0, false) == 1);
        check(pace.observe(1, 300, false) == 2);
        check(pace.observe(1, 320, false) == 2);
        check(pace.observe(2, 600, false) == 3);
        check(pace.observe(3, 900, false) == 4);
        check(pace.observe(4,1200,true) == 2);
        check(pace.observe(3, 1400, false) == 1);
        check(pace.observe(20, 1600, false) == 1);
        check(pace.observe(21, 5000, false) == 1);
        AtomicInteger first = new AtomicInteger(), warm = new AtomicInteger(), closed = new AtomicInteger();
        var started = new CountDownLatch(1);
        var cancelled = new CountDownLatch(1);
        ReadingChapter a = new ReadingChapter("a", "A", true, token ->
            new ReadingPages(8, () -> { closed.incrementAndGet(); return Unit.INSTANCE; }, (page, request) -> {
                if (page == 0) { first.incrementAndGet(); pause(150); }
                if (page == 4) {
                    started.countDown();
                    while (!request.isCancelled()) pause(10);
                    cancelled.countDown();
                    throw new CancellationException();
                }
                return new ReadingImage(new File("fake"), 100, 200);
            }));
        ReadingChapter b = new ReadingChapter("b", "B", true, token ->
            new ReadingPages(5, () -> { closed.incrementAndGet(); return Unit.INSTANCE; }, (page, request) -> {
                warm.incrementAndGet();
                return new ReadingImage(new File("next"), 100, 200);
            }));
        var w = new ReaderWindow(new ReadingBook("test","test", List.of(a,b,b),0,false));
        try {
            ReaderWindowChecks.<ReadingPages>call(c -> w.pages(0,c)).get(3,TimeUnit.SECONDS);
            var x = ReaderWindowChecks.<ReadingImage>call(c -> w.image(0,0,c));
            var y = ReaderWindowChecks.<ReadingImage>call(c -> w.image(0,0,c));
            check(x.get() == y.get() && first.get() == 1);
            ReaderWindowChecks.<Unit>call(c -> w.prefetch(0,3,8,c));
            check(started.await(2,TimeUnit.SECONDS));
            ui.submit(() -> w.focus(0,0,0)).get();
            check(cancelled.await(2,TimeUnit.SECONDS));
            ReaderWindowChecks.<Unit>call(c -> w.prefetch(0,6,8,c)).get();
            ui.submit(() -> w.retain(1)).get();
            check(ui.submit(() -> w.cached(0,0) != null && w.cached(1,0) != null).get());
            ReaderWindowChecks.<ReadingPages>call(c -> w.pages(2,c)).get();
            ui.submit(() -> w.retain(2)).get();
            check(ui.submit(() -> w.cached(0,0) == null && w.cached(1,0) != null).get());
            ui.submit(() -> w.select(1)).get();
            ReaderWindowChecks.<ReadingImage>call(c -> w.image(1,0,c)).get();
            check(warm.get() == 1);
        } finally {
            ui.submit(w::close).get();
            ui.shutdown();
        }
        for (int i=0;i<100 && closed.get()!=3;i++) pause(10);
        check(closed.get()==3);
        System.out.println("PASS adaptive distance, chapter eviction, shared request, stale cancellation, chapter warmup, lease release");
    }
}
