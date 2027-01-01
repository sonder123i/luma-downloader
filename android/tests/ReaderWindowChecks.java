package app.link.mobile;

import java.io.File;
import java.nio.file.Files;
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

    static void shortTailReentry() {
        var p = ReaderPosition.INSTANCE;
        check(p.explicit(8L, false) == null);
        Long selected = p.explicit(8L, true);
        selected = p.retained(selected, false, true, false, false);
        check(p.current(selected, 7L, 9L, true) == 8L);
        check(p.current(p.retained(selected, true, false, false, false), 7L, 9L, false) == 8L);
    }

    static void clearOffscreenAnchor() {
        var p = ReaderPosition.INSTANCE;
        check(p.retained(8L, false, true, true, true) == 8L);
        check(p.retained(8L, true, false, true, false) == null);
        Long cleared = p.retained(8L, false, false, false, false);
        check(cleared == null);
        check(p.current(p.retained(cleared, true, false, false, false), 7L, 8L, false) == 7L);
    }

    static void rotationFallback() {
        var p = ReaderPosition.INSTANCE;
        check(p.rotation(8L, List.of(5L, 6L)) == 5L);
        check(p.rotation(6L, List.of(5L, 6L)) == 6L);
        check(p.rotation(8L, List.of()) == null);
    }

    static void placeholderPreservesFraction() {
        var p = ReaderPosition.INSTANCE;
        float saved = .75f;
        check(!p.measured(400, 0) && !p.measured(400, 1200));
        if (p.measured(400, 1200)) saved = p.fraction(20, 400);
        check(p.keepOffset(8L, 8L, null) && !p.keepOffset(8L, 9L, null));
        check(p.measured(1200, 1200) && p.pixels(saved, 1200, 0) == 900);
    }

    public static void main(String[] args) throws Exception {
        shortTailReentry();
        clearOffscreenAnchor();
        rotationFallback();
        placeholderPreservesFraction();
        var position = ReaderPosition.INSTANCE;
        check(position.pixels(position.fraction(600, 800), 1280, 0) == 960);
        check(position.pixels(position.fraction(960, 1280), 800, 0) == 600);
        check(position.fraction(1, 0) == 0f && position.pixels(.5f, 0, 99) == 0);
        check(position.fraction(-1, 30) == 0f && position.fraction(31, 30) == 1f);
        check(position.pixels(1f, 30, 0) == 29 && position.pixels(-1f, 30, 12) == 12);
        check(position.pixels(Float.NaN, 30, 99) == 29);
        // Two short final pages share the same clamped viewport until a drag clears selection.
        check(position.current(null, 7L, 9L, true) == 9L);
        check(position.current(8L, 7L, 9L, true) == 8L);
        check(position.current(null, 7L, 9L, false) == 7L);

        File root = new File(".").getCanonicalFile();
        String source = "android/compose/app/link/mobile/MainActivity.kt";
        while (root != null && !new File(root, source).isFile()) root = root.getParentFile();
        check(root != null);
        String shell = Files.readString(new File(root, source).toPath());
        check(shell.contains("movableContentOf { ComicScreen(controller = comicController) }"));
        check(shell.indexOf("ComicScreen(") == shell.lastIndexOf("ComicScreen("));
        check(shell.split("comicContent\\(\\)", -1).length == 3);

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
