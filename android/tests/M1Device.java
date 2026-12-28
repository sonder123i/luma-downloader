package app.link.mobile;

import java.io.File;

/** Device-only probe. Run from the isolated shell directory created by check_m1_device. */
public final class M1Device {
    public static void main(String[] args) {
        File part = new File(args[0]);
        GeneralFileTransfer.Hooks hooks = new GeneralFileTransfer.Hooks() {
            public boolean cancelled() { return false; }
            public boolean paused() { return false; }
            public boolean wifiAllowed() { return true; }
            public void progress(long done, long total, long speed) {
                if ("stop".equals(args[3]) && done > 3 * 1048576 && done < total
                        && new File(part + ".gen-meta").isFile()) {
                    System.out.println("checkpoint " + done);
                    System.out.flush();
                    Runtime.getRuntime().halt(73);
                }
            }
        };
        GeneralFileTransfer.Outcome r = GeneralFileTransfer.run(args[1], part, 8388608, args[2],
                new GeneralFileTransfer.RateLimitControl(0), hooks);
        System.out.println(r.status + " " + r.code + " " + part.length());
        if (!"completed".equals(r.status)) System.exit(2);
    }
}
