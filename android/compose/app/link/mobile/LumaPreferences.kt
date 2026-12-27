package app.link.mobile

import android.content.Context
import androidx.datastore.core.DataStore
import androidx.datastore.preferences.core.Preferences
import androidx.datastore.preferences.core.booleanPreferencesKey
import androidx.datastore.preferences.core.edit
import androidx.datastore.preferences.core.stringPreferencesKey
import androidx.datastore.preferences.preferencesDataStore
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.map

private val Context.lumaDataStore: DataStore<Preferences> by preferencesDataStore(name = "luma_prefs")

/** Type-safe, coroutine-based persistent settings backed by AndroidX DataStore 1.2. */
internal object LumaPreferences {
    private val KEY_IN_APP_PREVIEW = booleanPreferencesKey("in_app_media_preview")
    private val KEY_SHOW_CHANNEL_CAROUSEL = booleanPreferencesKey("show_channel_carousel")
    private val KEY_LAST_QUALITY = stringPreferencesKey("last_preferred_quality")

    fun inAppPreview(context: Context): Flow<Boolean> =
        context.lumaDataStore.data.map { it[KEY_IN_APP_PREVIEW] ?: true }

    suspend fun setInAppPreview(context: Context, enabled: Boolean) {
        context.lumaDataStore.edit { it[KEY_IN_APP_PREVIEW] = enabled }
    }

    fun showChannelCarousel(context: Context): Flow<Boolean> =
        context.lumaDataStore.data.map { it[KEY_SHOW_CHANNEL_CAROUSEL] ?: true }

    suspend fun setShowChannelCarousel(context: Context, enabled: Boolean) {
        context.lumaDataStore.edit { it[KEY_SHOW_CHANNEL_CAROUSEL] = enabled }
    }

    fun lastQuality(context: Context): Flow<String> =
        context.lumaDataStore.data.map { it[KEY_LAST_QUALITY] ?: "" }

    suspend fun setLastQuality(context: Context, value: String) {
        context.lumaDataStore.edit { it[KEY_LAST_QUALITY] = value }
    }
}
