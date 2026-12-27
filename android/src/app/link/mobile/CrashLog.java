package app.link.mobile;

import java.io.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.text.SimpleDateFormat;
import java.util.*;

/**
 * Privacy-preserving local crash log. Stores only exception class names, sanitized stack frames
 * and a coarse failure category in app-private filesDir/crash.log — never URLs, query strings,
 * headers, cookies, tokens, thread names or exception message text.
 */
public final class CrashLog {
    private static final int MAX_FRAMES = 60;
    private static final int MAX_CAUSES = 5;
    private static volatile boolean installed;

    private static final String[] CATEGORIES = {
        "OutOfMemoryError", "StackOverflowError", "NullPointerException", "IllegalStateException",
        "SecurityException", "FileNotFoundException", "SocketTimeoutException", "SSLException",
        "IOException", "SQLiteException", "TransactionTooLargeException"
    };

    private CrashLog() {}

    public static synchronized void install(File dir) {
        if (installed || dir == null) return;
        installed = true;
        Thread.UncaughtExceptionHandler previous = Thread.getDefaultUncaughtExceptionHandler();
        Thread.setDefaultUncaughtExceptionHandler((thread, error) -> {
            try { write(dir, error); } catch (RuntimeException | IOException ignored) { /* never mask original crash */ }
            finally {
                if (previous != null) previous.uncaughtException(thread, error);
            }
        });
    }

    /** Render a sanitized crash report body (pure, testable without Android classes). */
    static String render(Throwable error, String stamp) {
        StringBuilder out = new StringBuilder(2048);
        out.append(stamp).append('\n');
        Throwable cur = error;
        Set<Throwable> seen = Collections.newSetFromMap(new IdentityHashMap<>());
        for (int depth = 0; cur != null && depth < MAX_CAUSES && seen.add(cur); depth++) {
                String cls = cur.getClass().getName();
            if (!cls.matches("[a-zA-Z0-9_.$]{1,160}")) cls = "UnknownThrowable";
            out.append(depth == 0 ? "exception=" : "caused_by=").append(cls).append('\n');
            String category = category(cls);
            out.append("category=").append(category).append('\n');
            StackTraceElement[] frames = cur.getStackTrace();
            int limit = frames == null ? 0 : Math.min(frames.length, MAX_FRAMES);
            for (int i = 0; i < limit; i++) {
                StackTraceElement f = frames[i];
                if (f == null) continue;
                String cname = safeSymbol(f.getClassName());
                String mname = safeSymbol(f.getMethodName());
                if (cname == null || mname == null) continue;
                out.append("  at ").append(cname).append('.').append(mname).append(':').append(Math.max(0, f.getLineNumber())).append('\n');
            }
            cur = cur.getCause();
        }
        return out.toString();
    }

    private static String safeSymbol(String value) {
        if (value == null || value.isEmpty() || value.length() > 160) return null;
        return value.matches("[a-zA-Z0-9_.$<>\\-]+") ? value : null;
    }

    private static String category(String cls) {
        for (String c : CATEGORIES) if (cls.endsWith("." + c) || cls.equals("java.lang." + c) || cls.endsWith("$" + c)) return c;
        if (cls.startsWith("java.net.") || cls.startsWith("javax.net.")) return "NetworkException";
        if (cls.startsWith("android.database.")) return "DatabaseException";
        if (cls.startsWith("org.json.")) return "JsonException";
        return "OtherException";
    }

    static void write(File dir, Throwable error) throws IOException {
        String body = render(error, new SimpleDateFormat("yyyy-MM-dd HH:mm:ss", Locale.ROOT).format(new Date()));
        File target = new File(dir, "crash.log");
        // Keep at most one crash report per crash (overwrite previous, bounded size).
        File tmp = new File(dir, "crash.log.tmp");
        try (FileOutputStream out = new FileOutputStream(tmp)) {
            out.write(body.getBytes(StandardCharsets.UTF_8));
            out.getFD().sync();
        }
        try {
            Files.move(tmp.toPath(), target.toPath(), StandardCopyOption.REPLACE_EXISTING, StandardCopyOption.ATOMIC_MOVE);
        } catch (AtomicMoveNotSupportedException fallback) {
            Files.move(tmp.toPath(), target.toPath(), StandardCopyOption.REPLACE_EXISTING);
        } finally {
            if (tmp.exists()) tmp.delete();
        }
    }
}
