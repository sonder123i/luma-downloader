package app.link.mobile;

/** Run against the same Kotlin classes packaged in the debug build. */
public final class DockLightMotionChecks {
    static void require(boolean value, String label) {
        if (!value) throw new AssertionError(label);
    }

    public static void main(String[] args) {
        for (int hz : new int[]{30, 60, 90, 120}) {
            DockLightMotion motion = new DockLightMotion();
            float dt = 1f / hz;
            float maxBloom = 0f;
            for (int frame = 0; frame < hz * 30; frame++) {
                float before = motion.getPhase();
                float time = frame * dt;
                boolean busy = time >= 1 && time < 3;
                Float touch = time < .5f ? Float.valueOf(.9f) : null;
                motion.step(dt, touch, busy, time < 1, time >= 3);
                float turn = motion.getPhase() - before;
                if (turn < 0) turn += (float) (4 * Math.PI);
                require(turn > .62f * dt && turn < 2.10f * dt, "phase discontinuity");
                require(motion.getX() >= 0 && motion.getX() <= 1, "touch outside dock");
                if (frame == hz / 2) require(Math.abs(motion.getX() - .9f) < .002f, "settling");
                if (frame == hz * 2) require(motion.getLoad() > .99f && motion.getPress() < .001f, "load");
                if (time < 3 || time > 3.65f) require(motion.getBloom() == 0, "stray pulse");
                maxBloom = Math.max(maxBloom, motion.getBloom());
            }
            require(maxBloom > .98f && maxBloom <= 1.0001f, "pulse amplitude");
            require(motion.getLoad() < .001f, "idle");
        }
        System.out.println("DockLightMotion PASS 30/60/90/120 Hz");
    }
}
