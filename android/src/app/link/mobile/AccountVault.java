package app.link.mobile;

import android.content.Context;
import android.content.SharedPreferences;
import java.util.EnumSet;

final class AccountVault implements SiteAuth.Provider {
    private static final String ALIAS = "luma.site.session.v1";
    private static final long MAX_AGE = 30L * 86400000;
    static AccountVault instance;
    final SharedPreferences prefs;
    private final EnumSet<SiteAuth.Site> changed = EnumSet.noneOf(SiteAuth.Site.class);

    static void initialize(Context app) {
        instance = new AccountVault(app);
        SiteAuth.provider = instance;
    }

    private AccountVault(Context app) {
        prefs = app.getSharedPreferences("media_accounts_v1", Context.MODE_PRIVATE);
    }

    synchronized boolean hasRecord(SiteAuth.Site site) { return prefs.contains(site.name()); }

    @Override public synchronized String read(SiteAuth.Site site) {
        String key = site.name();
        String sealed = prefs.getString(key, null);
        if (sealed == null) return null;
        try {
            String data = ResumeLink.open(ALIAS, key, sealed);
            int split = data.indexOf('\n');
            long age = System.currentTimeMillis() - Long.parseLong(data.substring(0,split));
            if (age < 0 || age >= MAX_AGE) return null;
            return site.filter(data.substring(split+1));
        } catch (Exception unavailable) { return null; }
    }

    synchronized boolean save(SiteAuth.Site site, String header) throws Exception {
        String value = site.filter(header);
        if (value == null) return false;
        String sealed = ResumeLink.seal(ALIAS, site.name(), System.currentTimeMillis()+"\n"+value);
        return commit(site, prefs.edit().putString(site.name(),sealed));
    }

    synchronized boolean clear(SiteAuth.Site site) {
        return commit(site, prefs.edit().remove(site.name()));
    }

    private boolean commit(SiteAuth.Site site, SharedPreferences.Editor editor) {
        changed.add(site);
        try {
            return editor.commit();
        } finally {
            // SharedPreferences updates memory before reporting disk failure.
            SiteAuth.bumpEpoch(site);
            if (site == SiteAuth.Site.BILI) PublicMedia.clearWbiCache();
        }
    }

    synchronized EnumSet<SiteAuth.Site> takeChanges() {
        EnumSet<SiteAuth.Site> result = changed.clone();
        changed.clear();
        return result;
    }
}
