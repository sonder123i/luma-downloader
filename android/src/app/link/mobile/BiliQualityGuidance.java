package app.link.mobile;

import java.util.ArrayList;
import java.util.Collections;
import java.util.List;
import java.util.Map;

/**
 * Truthful Bilibili quality & authorization guidance (A10).
 * Only displays locked quality tiers backed by server-reported evidence (stream.lockedChoices),
 * never fabricates unverified 4K/1080P options, and distinguishes unauthenticated, expired
 * local auth, VIP/account restriction, unsupported video codec (e.g. AV1-only), and
 * video-intrinsic quality ceilings (e.g. 480P-only videos).
 */
final class BiliQualityGuidance {
    enum Reason {
        NONE,
        UNAUTHENTICATED,
        AUTH_EXPIRED,
        ACCOUNT_OR_VIP_RESTRICTED,
        CODEC_UNSUPPORTED
    }

    static final class LockedTier {
        final int quality;
        final String label;
        LockedTier(int quality, String label) {
            this.quality = quality;
            this.label = label;
        }
    }

    static final class Guidance {
        final List<LockedTier> lockedTiers;
        final Reason reason;
        final String bannerText;
        final String actionLabel;

        Guidance(List<LockedTier> lockedTiers, Reason reason, String bannerText, String actionLabel) {
            this.lockedTiers = Collections.unmodifiableList(lockedTiers);
            this.reason = reason;
            this.bannerText = bannerText;
            this.actionLabel = actionLabel;
        }

        boolean showBanner() {
            return bannerText != null && !bannerText.isEmpty();
        }
    }

    private BiliQualityGuidance() {}

    static Guidance describe(PublicMedia.Stream stream, boolean hasLocalRecord, boolean hasValidSession) {
        if (stream == null) {
            return new Guidance(Collections.emptyList(), Reason.NONE, "", "");
        }
        List<LockedTier> reportedLocked = new ArrayList<>();
        List<Map.Entry<Integer, String>> entries = new ArrayList<>(stream.lockedChoices.entrySet());
        entries.sort((a, b) -> Integer.compare(b.getKey(), a.getKey()));
        for (Map.Entry<Integer, String> e : entries) {
            reportedLocked.add(new LockedTier(e.getKey(), e.getValue()));
        }

        if (!reportedLocked.isEmpty()) {
            if (!hasLocalRecord) {
                return new Guidance(
                        reportedLocked,
                        Reason.UNAUTHENTICATED,
                        "站点限制了以上更高画质，登录 B 站账号后可尝试获取",
                        "去登录 ›"
                );
            }
            if (!hasValidSession) {
                return new Guidance(
                        reportedLocked,
                        Reason.AUTH_EXPIRED,
                        "B 站本地授权可能已过期，请重新登录后核对更高画质",
                        "重新登录 ›"
                );
            }
            return new Guidance(
                    reportedLocked,
                    Reason.ACCOUNT_OR_VIP_RESTRICTED,
                    "站点报告更高画质受限（可能需要大会员或登录态已失效），可在账号管理核对",
                    "账号管理 ›"
            );
        }

        if (!stream.unsupportedCodecChoices.isEmpty()) {
            return new Guidance(
                    Collections.emptyList(),
                    Reason.CODEC_UNSUPPORTED,
                    "部分更高画质仅提供不兼容编码（如 AV1），当前已展示兼容画质",
                    ""
            );
        }

        // Video itself only provides the available choices (e.g. 480P-only):
        // never invent fake 4K/1080P tiers or misleading login/VIP prompts.
        return new Guidance(Collections.emptyList(), Reason.NONE, "", "");
    }
}
