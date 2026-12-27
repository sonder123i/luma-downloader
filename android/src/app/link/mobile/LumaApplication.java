package app.link.mobile;

import android.app.Application;

/** Process entry point for both activity- and service-originated cold starts. */
public final class LumaApplication extends Application {
    @Override public void onCreate() {
        super.onCreate();
        AccountVault.initialize(this);
        CrashLog.install(getFilesDir());
        NetGuard.get().attach(this);
    }
}
