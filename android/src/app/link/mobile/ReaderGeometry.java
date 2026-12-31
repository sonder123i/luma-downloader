package app.link.mobile;

/** Coordinates in physical pixels. Bound Compose layout dimensions and decoded strip cost. */
final class ReaderGeometry {
    static final int TILE = 768;

    static int height(int width, int height, int screen) {
        return (int)Math.min(120000L, Math.max(1L, Math.round((double)height * screen / width)));
    }

    static int sourceY(int y, int scaledHeight, int imageHeight) {
        return (int)((long)y * imageHeight / scaledHeight);
    }

    static int sample(int sourceWidth, int sourceHeight, int screen) {
        int n = 1;
        while ((sourceWidth - 1) / n >= Math.min(1600, screen * 3 / 2)
                || (sourceHeight - 1) / n >= 1536) n *= 2;
        return n;
    }
}
