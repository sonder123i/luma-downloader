package app.link.mobile;

import java.io.File;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.LinkOption;

final class AndroidUpdateFiles {
    private AndroidUpdateFiles() {}

    static boolean removeInstalled(File dir, String name, int target, int installed) {
        if (target < 1 || target > installed || !name.matches("Luma-[0-9A-Za-z][0-9A-Za-z._-]{0,63}[.]apk"))
            return false;
        try {
            if (Files.isSymbolicLink(dir.toPath())) return false;
            for (String suffix : new String[]{"", ".part", ".part.json", ".part.json.tmp"}) {
                File file = new File(dir, name + suffix);
                if (Files.notExists(file.toPath(), LinkOption.NOFOLLOW_LINKS)) continue;
                if (!Files.isRegularFile(file.toPath(), LinkOption.NOFOLLOW_LINKS)) return false;
                Files.deleteIfExists(file.toPath());
            }
            return true;
        } catch (IOException | SecurityException e) {
            return false; // keep ownership for a later retry
        }
    }
}
