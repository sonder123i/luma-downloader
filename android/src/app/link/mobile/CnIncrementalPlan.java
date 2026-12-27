package app.link.mobile;

import java.net.URI;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Base64;
import java.util.Collection;
import java.util.Collections;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;

/**
 * Pure-JDK incremental download ledger and editable saved plan for domestic
 * author works (Douyin / Xiaohongshu / Kuaishou galleries and videos).
 *
 * <p>Stable work fingerprints ignore expiring signature query parameters and
 * use only URL path identity. All APIs are deterministic in-memory helpers;
 * this class performs no network, filesystem or Android work.</p>
 */
public final class CnIncrementalPlan {
    private static final char[] HEX = "0123456789abcdef".toCharArray();
    private static final String LEDGER_HEADER = "v1\tCN_LEDGER";
    private static final String SAVED_PLAN_HEADER = "v1\tCN_SAVED_PLAN";

    private CnIncrementalPlan() {}

    public enum ActionType { NEW, UPDATE, RETRY }

    public record WorkItem(String workId, String title, String authorId, long publishTimeMs,
                           List<String> images, String videoUrl, boolean available) {
        public WorkItem {
            workId = requireText(workId, "workId");
            title = title == null ? "" : title;
            authorId = authorId == null ? "" : authorId;
            if (publishTimeMs < 0L)
                throw new IllegalArgumentException("publishTimeMs 不能为负数");
            if (images == null)
                throw new IllegalArgumentException("images 不能为空（无图片请传空列表）");
            List<String> copy = new ArrayList<>();
            for (String image : images) copy.add(requireText(image, "图片地址"));
            images = Collections.unmodifiableList(copy);
            videoUrl = videoUrl == null ? "" : videoUrl.trim();
        }

        public boolean hasImages() { return !images.isEmpty(); }

        public boolean hasVideo() { return !videoUrl.isEmpty(); }

        public boolean hasPayload() { return hasImages() || hasVideo(); }

        public String fingerprint() { return CnIncrementalPlan.fingerprint(this); }

        public String unavailableReason() {
            if (!available && !hasPayload())
                return "作品当前不可访问，且没有可下载的图片或视频";
            if (!available) return "作品当前不可访问";
            if (!hasPayload()) return "作品没有可下载的图片或视频内容";
            return "";
        }
    }

    public record PlanItem(WorkItem work, ActionType type, String reason,
                           List<Integer> missingImageIndices, boolean fullRedownload) {
        public PlanItem {
            if (work == null) throw new IllegalArgumentException("作品不能为空");
            if (type == null) throw new IllegalArgumentException("计划项类型不能为空");
            reason = reason == null ? "" : reason;
            List<Integer> indices = new ArrayList<>();
            if (missingImageIndices != null) {
                for (Integer index : missingImageIndices) {
                    if (index == null || index < 0 || index >= work.images().size())
                        throw new IllegalArgumentException("缺失图片索引越界：" + index);
                    if (!indices.contains(index)) indices.add(index);
                }
            }
            Collections.sort(indices);
            missingImageIndices = Collections.unmodifiableList(indices);
        }

        public PlanItem(WorkItem work, ActionType type, String reason,
                        List<Integer> missingImageIndices) {
            this(work, type, reason, missingImageIndices, false);
        }

        public List<String> missingImageUrls() {
            List<String> urls = new ArrayList<>();
            for (Integer index : missingImageIndices) urls.add(work.images().get(index));
            return Collections.unmodifiableList(urls);
        }
    }

    public record MissingImages(WorkItem work, List<Integer> indices, List<String> urls) {
        public MissingImages {
            if (work == null) throw new IllegalArgumentException("作品不能为空");
            if (indices == null || urls == null)
                throw new IllegalArgumentException("差异图片索引与地址不能为空");
            if (indices.size() != urls.size())
                throw new IllegalArgumentException("差异图片索引与地址数量不一致");
            indices = Collections.unmodifiableList(new ArrayList<>(indices));
            urls = Collections.unmodifiableList(new ArrayList<>(urls));
        }
    }

    public record UnavailableWork(WorkItem work, String reason) {
        public UnavailableWork {
            if (work == null) throw new IllegalArgumentException("作品不能为空");
            reason = reason == null ? "" : reason;
        }
    }

    public record IncrementalPlan(List<WorkItem> newWorks, List<WorkItem> changedWorks,
                                  List<WorkItem> failedOrIncomplete,
                                  List<WorkItem> unchanged,
                                  List<UnavailableWork> unavailable,
                                  List<PlanItem> toDownload,
                                  List<MissingImages> changedOnlyMissingImages) {
        public IncrementalPlan {
            newWorks = immutableCopy(newWorks, "newWorks");
            changedWorks = immutableCopy(changedWorks, "changedWorks");
            failedOrIncomplete = immutableCopy(failedOrIncomplete, "failedOrIncomplete");
            unchanged = immutableCopy(unchanged, "unchanged");
            unavailable = immutableCopy(unavailable, "unavailable");
            toDownload = immutableCopy(toDownload, "toDownload");
            changedOnlyMissingImages = immutableCopy(changedOnlyMissingImages,
                    "changedOnlyMissingImages");
        }

        public int newCount() { return newWorks.size(); }

        public int changedCount() { return changedWorks.size(); }

        public int failedOrIncompleteCount() { return failedOrIncomplete.size(); }

        public int failedCount() { return failedOrIncomplete.size(); }

        public int unchangedCount() { return unchanged.size(); }

        public int unavailableCount() { return unavailable.size(); }

        public int toDownloadCount() { return toDownload.size(); }

        public int totalRemoteCount() {
            return newWorks.size() + changedWorks.size() + failedOrIncomplete.size()
                    + unchanged.size() + unavailable.size();
        }
    }

    public static final class Ledger {
        public record Record(String workShaOrFingerprint, String fileRelativePath,
                             long completedAtMs, int imageCount,
                             List<String> imagePathFingerprints) {
            public Record {
                workShaOrFingerprint = requireText(workShaOrFingerprint,
                        "作品指纹/摘要");
                fileRelativePath = requireText(fileRelativePath, "文件相对路径");
                if (completedAtMs < 0L)
                    throw new IllegalArgumentException("完成时间戳不能为负数");
                if (imageCount < 0)
                    throw new IllegalArgumentException("已下图片数不能为负数");
                if (imagePathFingerprints != null) {
                    if (imageCount != imagePathFingerprints.size() || imageCount > 10000)
                        throw new IllegalArgumentException("逐图指纹数量与已下图片数不一致");
                    List<String> copy = new ArrayList<>();
                    for (String fp : imagePathFingerprints)
                        copy.add(requireText(fp, "图片路径指纹"));
                    imagePathFingerprints = Collections.unmodifiableList(copy);
                }
            }

            public Record(String workShaOrFingerprint, String fileRelativePath,
                          long completedAtMs, int imageCount) {
                this(workShaOrFingerprint, fileRelativePath, completedAtMs, imageCount, null);
            }
        }

        private final LinkedHashMap<String, Record> records = new LinkedHashMap<>();
        private final LinkedHashSet<String> failedWorkIds = new LinkedHashSet<>();

        public Ledger() {}

        public synchronized void put(String workId, Record record) {
            String id = requireText(workId, "workId");
            if (record == null) throw new IllegalArgumentException("完成记录不能为空");
            records.put(id, record);
            failedWorkIds.remove(id);
        }

        public synchronized void put(String workId, String fingerprint, String fileRelativePath,
                                     long completedAtMs, int imageCount) {
            put(workId, new Record(fingerprint, fileRelativePath, completedAtMs, imageCount, null));
        }

        /**
         * Record per-image path fingerprints from ordered image URLs. Query and
         * fragment are stripped by {@link CnIncrementalPlan#pathIdentity(String)}
         * before hashing so rotated CDN signatures never look like new images.
         */
        public synchronized void put(String workId, String fingerprint, String fileRelativePath,
                                     long completedAtMs, List<String> images) {
            if (images == null)
                throw new IllegalArgumentException("images 不能为空（无图片请传空列表）");
            if (images.size() > 10000)
                throw new IllegalArgumentException("单作品图片数量超过上限");
            List<String> fps = new ArrayList<>();
            for (String image : images) fps.add(imageFingerprint(image));
            put(workId, new Record(fingerprint, fileRelativePath, completedAtMs,
                    images.size(), fps));
        }

        public synchronized void put(String workId, WorkItem work, String fileRelativePath,
                                     long completedAtMs) {
            if (work == null) throw new IllegalArgumentException("作品不能为空");
            put(workId, work.fingerprint(), fileRelativePath, completedAtMs, work.images());
        }

        public synchronized Record record(String workId) {
            if (workId == null) return null;
            return records.get(workId.trim());
        }

        public synchronized Map<String, Record> records() {
            return Collections.unmodifiableMap(new LinkedHashMap<>(records));
        }

        public synchronized int recordCount() { return records.size(); }

        public synchronized void markFailed(String workId) {
            failedWorkIds.add(requireText(workId, "workId"));
        }

        public synchronized void clearFailed(String workId) {
            if (workId != null) failedWorkIds.remove(workId.trim());
        }

        public synchronized boolean isFailed(String workId) {
            return workId != null && failedWorkIds.contains(workId.trim());
        }

        public synchronized Set<String> failedWorkIds() {
            return Collections.unmodifiableSet(new LinkedHashSet<>(failedWorkIds));
        }

        public synchronized int failedCount() { return failedWorkIds.size(); }

        public synchronized List<String> toLines() {
            List<String> lines = new ArrayList<>();
            lines.add(LEDGER_HEADER);
            for (Map.Entry<String, Record> entry : records.entrySet()) {
                Record record = entry.getValue();
                lines.add("R\t" + encodeField(entry.getKey())
                        + "\t" + encodeField(record.workShaOrFingerprint())
                        + "\t" + encodeField(record.fileRelativePath())
                        + "\t" + record.completedAtMs()
                        + "\t" + record.imageCount());
                if (record.imagePathFingerprints() != null) {
                    String joined = String.join(",", record.imagePathFingerprints());
                    lines.set(lines.size() - 1, lines.get(lines.size() - 1) + "\t" + encodeField(joined));
                }
            }
            for (String failed : failedWorkIds)
                lines.add("F\t" + encodeField(failed));
            lines.add("END");
            return Collections.unmodifiableList(lines);
        }

        public static Ledger fromLines(List<String> lines) {
            Ledger ledger = new Ledger();
            if (lines == null) return ledger;
            boolean headerSeen = false;
            for (String raw : lines) {
                if (raw == null) continue;
                String line = raw;
                if (line.startsWith("\uFEFF")) line = line.substring(1);
                if (line.endsWith("\r")) line = line.substring(0, line.length() - 1);
                if (line.isEmpty()) continue;
                if (!headerSeen) {
                    if (LEDGER_HEADER.equals(line)) headerSeen = true;
                    continue;
                }
                if ("END".equals(line)) break;
                String[] parts = line.split("\t", -1);
                if ("R".equals(parts[0]) && parts.length == 6) {
                    try {
                        String workId = decodeField(parts[1]);
                        String fingerprint = decodeField(parts[2]);
                        String path = decodeField(parts[3]);
                        long completedAtMs = Long.parseLong(parts[4]);
                        int imageCount = Integer.parseInt(parts[5]);
                        if (workId.isEmpty() || fingerprint.isEmpty() || path.isEmpty()
                                || completedAtMs < 0L || imageCount < 0) continue;
                        ledger.put(workId, new Record(fingerprint, path, completedAtMs, imageCount));
                    } catch (RuntimeException ignored) {
                        // A damaged record line is skipped; valid lines still load.
                    }
                } else if ("R".equals(parts[0]) && parts.length == 7) {
                    try {
                        String workId = decodeField(parts[1]);
                        String fingerprint = decodeField(parts[2]);
                        String path = decodeField(parts[3]);
                        long completedAtMs = Long.parseLong(parts[4]);
                        int imageCount = Integer.parseInt(parts[5]);
                        String listText = decodeField(parts[6]);
                        List<String> fps = new ArrayList<>();
                        if (!listText.isEmpty()) {
                            String[] pieces = listText.split(",", -1);
                            if (pieces.length != imageCount || pieces.length > 10000) continue;
                            for (String piece : pieces) {
                                if (piece.isEmpty() || piece.length() > 128) {
                                    throw new IllegalArgumentException("bad fingerprint");
                                }
                                fps.add(piece);
                            }
                        } else if (imageCount != 0) {
                            continue;
                        }
                        if (workId.isEmpty() || fingerprint.isEmpty() || path.isEmpty()
                                || completedAtMs < 0L || imageCount < 0) continue;
                        ledger.put(workId, new Record(fingerprint, path, completedAtMs,
                                imageCount, fps));
                    } catch (RuntimeException ignored) {
                        // A damaged per-image record line is skipped.
                    }
                } else if ("F".equals(parts[0]) && parts.length == 2) {
                    try {
                        String workId = decodeField(parts[1]);
                        if (!workId.isEmpty()) ledger.markFailed(workId);
                    } catch (RuntimeException ignored) {
                        // A damaged failure line is skipped.
                    }
                }
            }
            return ledger;
        }

        public synchronized IncrementalPlan diff(List<WorkItem> remoteWorks) {
            return diff(remoteWorks, false);
        }

        public synchronized IncrementalPlan diff(List<WorkItem> remoteWorks,
                                                 boolean includeUnchanged) {
            if (remoteWorks == null)
                throw new IllegalArgumentException("remoteWorks 不能为空");
            List<WorkItem> newWorks = new ArrayList<>();
            List<WorkItem> changedWorks = new ArrayList<>();
            List<WorkItem> failedOrIncomplete = new ArrayList<>();
            List<WorkItem> unchanged = new ArrayList<>();
            List<UnavailableWork> unavailable = new ArrayList<>();
            List<PlanItem> toDownload = new ArrayList<>();
            List<MissingImages> changedOnlyMissingImages = new ArrayList<>();
            Set<String> seenWorkIds = new HashSet<>();

            for (WorkItem work : remoteWorks) {
                if (work == null) throw new IllegalArgumentException("远端作品不能为空");
                if (!seenWorkIds.add(work.workId())) continue; // duplicate workId: first occurrence wins
                if (!work.available() || !work.hasPayload()) {
                    unavailable.add(new UnavailableWork(work, work.unavailableReason()));
                    continue;
                }
                String workFingerprint = fingerprint(work);
                Record record = records.get(work.workId());
                boolean failedFlag = failedWorkIds.contains(work.workId());

                if (record == null) {
                    if (failedFlag) {
                        failedOrIncomplete.add(work);
                        toDownload.add(fullItem(work, ActionType.RETRY,
                                "上次下载失败，需要重试补下本作品"));
                    } else {
                        newWorks.add(work);
                        if (work.hasVideo()) {
                            String reason = work.hasImages()
                                    ? "新作品，首次下载（含图集与视频）"
                                    : "新作品，首次下载视频";
                            toDownload.add(fullItem(work, ActionType.NEW, reason));
                        } else {
                            List<Integer> indices = range(0, work.images().size());
                            String reason = "新作品，首次下载（共 " + work.images().size() + " 张图）";
                            toDownload.add(new PlanItem(work, ActionType.NEW, reason, indices, true));
                        }
                    }
                    continue;
                }

                if (!workFingerprint.equals(record.workShaOrFingerprint())) {
                    changedWorks.add(work);
                    PlanItem item = changedItem(work, record);
                    toDownload.add(item);
                    if (work.hasImages() && !item.missingImageIndices().isEmpty()) {
                        changedOnlyMissingImages.add(new MissingImages(work,
                                item.missingImageIndices(), item.missingImageUrls()));
                    }
                    continue;
                }

                if (failedFlag) {
                    failedOrIncomplete.add(work);
                    toDownload.add(failedItem(work, record));
                    continue;
                }

                int totalImages = work.images().size();
                if (totalImages > record.imageCount()) {
                    failedOrIncomplete.add(work);
                    List<String> oldFp = record.imagePathFingerprints();
                    if (oldFp != null) {
                        List<Integer> diffIndices = imageDiffIndices(work.images(), oldFp);
                        if (!diffIndices.isEmpty()) {
                            toDownload.add(new PlanItem(work, ActionType.RETRY,
                                    "图集上次未完成，按逐图指纹仅补缺失或变化的 "
                                            + diffIndices.size() + " 张图片",
                                    diffIndices, diffIndices.size() == totalImages));
                            continue;
                        }
                    }
                    int start = Math.max(0, record.imageCount());
                    List<Integer> indices = range(start, totalImages);
                    String reason = "图集上次仅完成 " + record.imageCount() + "/"
                            + totalImages + " 张，仅补缺失的 " + indices.size() + " 张图片";
                    toDownload.add(new PlanItem(work, ActionType.RETRY, reason,
                            indices, start == 0));
                    continue;
                }

                unchanged.add(work);
                if (includeUnchanged) {
                    List<Integer> indices = work.hasImages()
                            ? range(0, work.images().size()) : Collections.<Integer>emptyList();
                    toDownload.add(new PlanItem(work, ActionType.RETRY,
                            "按 includeUnchanged=true 显式包含未变化作品，重新下载当前内容",
                            indices, true));
                }
            }
            return new IncrementalPlan(newWorks, changedWorks, failedOrIncomplete,
                    unchanged, unavailable, toDownload, changedOnlyMissingImages);
        }

        private PlanItem fullItem(WorkItem work, ActionType type, String reason) {
            List<Integer> indices = work.hasImages()
                    ? range(0, work.images().size()) : Collections.<Integer>emptyList();
            return new PlanItem(work, type, reason, indices, true);
        }

        private PlanItem failedItem(WorkItem work, Record record) {
            if (work.hasVideo()) {
                return fullItem(work, ActionType.RETRY,
                        "上次下载失败，需要重新补下本作品");
            }
            int total = work.images().size();
            List<String> oldFp = record.imagePathFingerprints();
            if (oldFp != null && total >= oldFp.size()) {
                List<Integer> changedIndices = imageDiffIndices(work.images(), oldFp);
                if (!changedIndices.isEmpty()) {
                    return new PlanItem(work, ActionType.RETRY,
                            "上次下载未完整完成，按逐图核对仅补缺失或变化的 " + changedIndices.size() + " 张图片",
                            changedIndices, changedIndices.size() == total);
                }
            }
            int recorded = Math.max(0, record.imageCount());
            if (recorded > 0 && total > recorded) {
                List<Integer> indices = range(recorded, total);
                return new PlanItem(work, ActionType.RETRY,
                        "上次下载失败且图集仍缺 " + indices.size() + " 张，仅补缺失图片",
                        indices, false);
            }
            return fullItem(work, ActionType.RETRY,
                    "上次下载失败，需要重新补下本作品");
        }

        private PlanItem changedItem(WorkItem work, Record record) {
            if (work.hasVideo()) {
                List<Integer> indices = work.hasImages()
                        ? range(0, work.images().size()) : Collections.<Integer>emptyList();
                String reason = work.hasImages()
                        ? "作品视频或图集内容已变化，整作品重新下载"
                        : "视频地址路径已变化，整作品重新下载";
                return new PlanItem(work, ActionType.UPDATE, reason, indices, true);
            }
            int total = work.images().size();
            List<String> oldFp = record.imagePathFingerprints();
            if (oldFp != null) {
                if (total < oldFp.size()) {
                    return new PlanItem(work, ActionType.UPDATE,
                            "远端图集数量减少（" + oldFp.size() + " -> " + total
                                    + "），为避免本地残留错图整作品重新下载",
                            range(0, total), true);
                }
                List<Integer> diff = imageDiffIndices(work.images(), oldFp);
                if (!diff.isEmpty()) {
                    return new PlanItem(work, ActionType.UPDATE,
                            "图集内容已更新，按逐图指纹核对仅补下新增或变化的 "
                                    + diff.size() + " 张图片",
                            diff, diff.size() == total);
                }
            }
            int recorded = Math.max(0, record.imageCount());
            if (recorded > 0 && total > recorded) {
                List<Integer> indices = range(recorded, total);
                return new PlanItem(work, ActionType.UPDATE,
                        "图集内容已更新，仅补下新增的 " + indices.size() + " 张图片",
                        indices, false);
            }
            List<Integer> indices = range(0, total);
            return new PlanItem(work, ActionType.UPDATE,
                    "图集内容已变化，无法仅按原数量定位差异，整作品重新下载（共 "
                            + total + " 张图）",
                    indices, true);
        }
    }

    private static List<Integer> imageDiffIndices(List<String> images, List<String> oldFp) {
        List<Integer> out = new ArrayList<>();
        int overlap = Math.min(images.size(), oldFp.size());
        for (int i = 0; i < overlap; i++) {
            if (!oldFp.get(i).equals(imageFingerprint(images.get(i)))) out.add(i);
        }
        for (int i = oldFp.size(); i < images.size(); i++) out.add(i);
        return out;
    }

    private static String imageFingerprint(String imageUrl) {
        return sha256Hex(pathIdentity(imageUrl));
    }

    public static final class SavedPlan {
        public enum Mode { ALL_SELECTED, FAILED_ONLY }

        private final long createdAtMs;
        private final String planId;
        private String targetDirectory;
        private Mode mode;
        private long revision;
        private final LinkedHashSet<String> selectedWorkIds = new LinkedHashSet<>();
        private final LinkedHashSet<String> excludedWorkIds = new LinkedHashSet<>();
        private final LinkedHashSet<String> failedWorkIds = new LinkedHashSet<>();
        private final LinkedHashSet<String> consumedTickets = new LinkedHashSet<>();

        private SavedPlan(long createdAtMs, String planId, String targetDirectory,
                          Mode mode, List<String> selectedWorkIds,
                          List<String> excludedWorkIds, List<String> failedWorkIds,
                          long revision) {
            this.createdAtMs = createdAtMs;
            this.planId = planId;
            this.targetDirectory = targetDirectory;
            this.mode = mode;
            this.revision = revision;
            this.selectedWorkIds.addAll(selectedWorkIds);
            this.excludedWorkIds.addAll(excludedWorkIds);
            this.failedWorkIds.addAll(failedWorkIds);
        }

        public static SavedPlan empty() {
            return new SavedPlan(0L, "", "", Mode.ALL_SELECTED,
                    Collections.<String>emptyList(), Collections.<String>emptyList(),
                    Collections.<String>emptyList(), 1L);
        }

        public static SavedPlan fromPlan(IncrementalPlan plan, String planId,
                                         long createdAtMs, String targetDirectory) {
            if (plan == null) throw new IllegalArgumentException("计划不能为空");
            List<String> selected = new ArrayList<>();
            for (PlanItem item : plan.toDownload()) selected.add(item.work().workId());
            List<String> failed = new ArrayList<>();
            for (WorkItem work : plan.failedOrIncomplete()) failed.add(work.workId());
            return createWithRevision(createdAtMs, requireText(planId, "planId"),
                    normalizeDirectory(targetDirectory), Mode.ALL_SELECTED,
                    selected, Collections.<String>emptyList(), failed, 1L);
        }

        public static SavedPlan create(String planId, long createdAtMs, String targetDirectory,
                                       Mode mode, Collection<String> selectedWorkIds,
                                       Collection<String> excludedWorkIds,
                                       Collection<String> failedWorkIds) {
            return createWithRevision(createdAtMs, requireText(planId, "planId"),
                    normalizeDirectory(targetDirectory), mode,
                    normalizeIds(selectedWorkIds), normalizeIds(excludedWorkIds),
                    normalizeIds(failedWorkIds), 1L);
        }

        private static SavedPlan createWithRevision(long createdAtMs, String planId,
                                                    String targetDirectory, Mode mode,
                                                    List<String> selectedWorkIds,
                                                    List<String> excludedWorkIds,
                                                    List<String> failedWorkIds,
                                                    long revision) {
            if (createdAtMs < 0L)
                throw new IllegalArgumentException("创建时间戳不能为负数");
            if (mode == null) throw new IllegalArgumentException("方案模式不能为空");
            if (revision < 1L) throw new IllegalArgumentException("revision 必须 >= 1");
            List<String> excluded = normalizeIds(excludedWorkIds);
            Set<String> excludedSet = new HashSet<>(excluded);
            List<String> selected = new ArrayList<>();
            for (String id : normalizeIds(selectedWorkIds))
                if (!excludedSet.contains(id)) selected.add(id);
            List<String> failed = normalizeIds(failedWorkIds);
            return new SavedPlan(createdAtMs, planId, targetDirectory, mode,
                    selected, excluded, failed, revision);
        }

        public synchronized long createdAtMs() { return createdAtMs; }

        public synchronized String planId() { return planId; }

        public synchronized String targetDirectory() { return targetDirectory; }

        public synchronized Mode mode() { return mode; }

        public synchronized long revision() { return revision; }

        public synchronized List<String> selectedWorkIds() {
            return Collections.unmodifiableList(new ArrayList<>(selectedWorkIds));
        }

        public synchronized List<String> excludedWorkIds() {
            return Collections.unmodifiableList(new ArrayList<>(excludedWorkIds));
        }

        public synchronized List<String> failedWorkIds() {
            return Collections.unmodifiableList(new ArrayList<>(failedWorkIds));
        }

        public synchronized SavedPlan toggleWork(String workId) {
            String id = requireText(workId, "workId");
            if (selectedWorkIds.remove(id)) {
                excludedWorkIds.add(id);
            } else {
                excludedWorkIds.remove(id);
                selectedWorkIds.add(id);
            }
            revision++;
            return this;
        }

        /**
         * Update the failure set (ordered unique ids) and switch to FAILED_ONLY
         * mode so the next submit only retries failed checked works.
         */
        public synchronized SavedPlan excludeFailed(Collection<String> failedIds) {
            if (failedIds == null)
                throw new IllegalArgumentException("失败集合不能为空");
            List<String> normalized = normalizeIds(failedIds);
            failedWorkIds.clear();
            failedWorkIds.addAll(normalized);
            mode = Mode.FAILED_ONLY;
            revision++;
            return this;
        }

        public synchronized SavedPlan setMode(Mode nextMode) {
            if (nextMode == null) throw new IllegalArgumentException("方案模式不能为空");
            if (mode != nextMode) {
                mode = nextMode;
                revision++;
            }
            return this;
        }

        public synchronized SavedPlan setTargetDirectory(String directory) {
            String normalized = normalizeDirectory(directory);
            if (!targetDirectory.equals(normalized)) {
                targetDirectory = normalized;
                revision++;
            }
            return this;
        }

        private List<String> activeWorkIds() {
            List<String> active = new ArrayList<>();
            for (String id : selectedWorkIds) {
                if (excludedWorkIds.contains(id)) continue;
                if (mode == Mode.FAILED_ONLY && !failedWorkIds.contains(id)) continue;
                active.add(id);
            }
            return active;
        }

        public synchronized boolean canSubmit() {
            return !targetDirectory.isEmpty() && !activeWorkIds().isEmpty();
        }

        public synchronized List<String> submittableWorkIds() {
            if (!canSubmit()) return Collections.emptyList();
            return Collections.unmodifiableList(activeWorkIds());
        }

        public synchronized String submitTicket() {
            if (!canSubmit()) return null;
            return "v1:" + revision + ":" + encodeField(planId);
        }

        public synchronized boolean consumeSubmit(String ticket) {
            if (ticket == null || !canSubmit()) return false;
            String current = submitTicket();
            if (current == null || !current.equals(ticket)) return false;
            return consumedTickets.add(ticket);
        }

        public synchronized List<String> toLines() {
            List<String> lines = new ArrayList<>();
            lines.add(SAVED_PLAN_HEADER);
            lines.add("T\t" + createdAtMs);
            lines.add("P\t" + encodeField(planId));
            lines.add("D\t" + encodeField(targetDirectory));
            lines.add("M\t" + mode.name());
            lines.add("R\t" + revision);
            for (String id : selectedWorkIds) lines.add("S\t" + encodeField(id));
            for (String id : excludedWorkIds) lines.add("X\t" + encodeField(id));
            for (String id : failedWorkIds) lines.add("F\t" + encodeField(id));
            lines.add("END");
            return Collections.unmodifiableList(lines);
        }

        public synchronized String encode() {
            return String.join("\n", toLines());
        }

        public static SavedPlan decode(String text) {
            if (text == null) return empty();
            String normalized = text.replace("\r\n", "\n").replace('\r', '\n');
            return fromLines(Arrays.asList(normalized.split("\n", -1)));
        }

        public static SavedPlan fromLines(List<String> lines) {
            if (lines == null || lines.isEmpty()) return empty();
            List<String> cleaned = new ArrayList<>();
            for (String raw : lines) {
                if (raw == null) continue;
                String line = raw;
                if (line.startsWith("\uFEFF")) line = line.substring(1);
                if (line.endsWith("\r")) line = line.substring(0, line.length() - 1);
                cleaned.add(line);
            }
            if (cleaned.isEmpty() || !SAVED_PLAN_HEADER.equals(cleaned.get(0)))
                return empty();
            long createdAtMs = 0L;
            long revision = 1L;
            String planId = null;
            String targetDirectory = "";
            Mode mode = Mode.ALL_SELECTED;
            List<String> selected = new ArrayList<>();
            List<String> excluded = new ArrayList<>();
            List<String> failed = new ArrayList<>();
            for (int i = 1; i < cleaned.size(); i++) {
                String line = cleaned.get(i);
                if (line.isEmpty()) continue;
                if ("END".equals(line)) break;
                String[] parts = line.split("\t", -1);
                if (parts.length < 2) continue;
                try {
                    if ("T".equals(parts[0]) && parts.length == 2) {
                        createdAtMs = Long.parseLong(parts[1]);
                    } else if ("P".equals(parts[0]) && parts.length == 2) {
                        planId = decodeField(parts[1]);
                    } else if ("D".equals(parts[0]) && parts.length == 2) {
                        targetDirectory = decodeField(parts[1]);
                    } else if ("M".equals(parts[0]) && parts.length == 2) {
                        mode = Mode.valueOf(parts[1]);
                    } else if ("R".equals(parts[0]) && parts.length == 2) {
                        revision = Long.parseLong(parts[1]);
                    } else if ("S".equals(parts[0]) && parts.length == 2) {
                        String id = decodeField(parts[1]);
                        if (!id.isEmpty()) selected.add(id);
                    } else if ("X".equals(parts[0]) && parts.length == 2) {
                        String id = decodeField(parts[1]);
                        if (!id.isEmpty()) excluded.add(id);
                    } else if ("F".equals(parts[0]) && parts.length == 2) {
                        String id = decodeField(parts[1]);
                        if (!id.isEmpty()) failed.add(id);
                    }
                } catch (RuntimeException ignored) {
                    // A bad line/field is ignored; malformed whole input falls back to empty plan.
                }
            }
            if (planId == null || planId.trim().isEmpty()
                    || createdAtMs < 0L || revision < 1L) return empty();
            return createWithRevision(createdAtMs, planId, normalizeDirectory(targetDirectory),
                    mode, selected, excluded, failed, revision);
        }
    }

    /** SHA-256 fingerprint of ordered image paths and/or video path, with query/fragment removed. */
    public static String fingerprint(WorkItem work) {
        if (work == null) throw new IllegalArgumentException("作品不能为空");
        StringBuilder canonical = new StringBuilder();
        if (!work.images().isEmpty()) {
            canonical.append("images");
            for (String image : work.images()) {
                canonical.append('\n').append(pathIdentity(image));
            }
        }
        if (!work.videoUrl().isEmpty()) {
            canonical.append("\nvideo\n").append(pathIdentity(work.videoUrl()));
        }
        if (canonical.length() == 0) canonical.append("empty");
        return sha256Hex(canonical.toString());
    }

    /**
     * Stable URL identity using only java.net.URI rawPath. Expiring signature
     * query parameters (and fragments) are intentionally excluded.
     */
    public static String pathIdentity(String url) {
        String raw = requireText(url, "URL");
        try {
            URI uri = URI.create(raw);
            String path = uri.getRawPath();
            if (path != null && !path.isEmpty()) return path;
        } catch (IllegalArgumentException ignored) {
            // Fall through to manual query/fragment stripping for malformed URLs.
        }
        int cut = raw.length();
        int query = raw.indexOf('?');
        if (query >= 0) cut = Math.min(cut, query);
        int fragment = raw.indexOf('#');
        if (fragment >= 0) cut = Math.min(cut, fragment);
        String fallback = raw.substring(0, cut).trim();
        return fallback.isEmpty() ? "/" : fallback;
    }

    private static String sha256Hex(String value) {
        try {
            MessageDigest digest = MessageDigest.getInstance("SHA-256");
            byte[] bytes = digest.digest(value.getBytes(StandardCharsets.UTF_8));
            char[] out = new char[bytes.length * 2];
            for (int i = 0; i < bytes.length; i++) {
                int v = bytes[i] & 255;
                out[i * 2] = HEX[v >>> 4];
                out[i * 2 + 1] = HEX[v & 15];
            }
            return new String(out);
        } catch (NoSuchAlgorithmException unavailable) {
            throw new AssertionError(unavailable);
        }
    }

    private static List<Integer> range(int startInclusive, int endExclusive) {
        List<Integer> values = new ArrayList<>();
        for (int i = Math.max(0, startInclusive); i < endExclusive; i++) values.add(i);
        return Collections.unmodifiableList(values);
    }

    private static String requireText(String value, String label) {
        if (value == null || value.trim().isEmpty())
            throw new IllegalArgumentException(label + " 不能为空");
        return value.trim();
    }

    private static String normalizeDirectory(String directory) {
        return directory == null ? "" : directory.trim();
    }

    private static List<String> normalizeIds(Collection<String> ids) {
        if (ids == null) return Collections.emptyList();
        LinkedHashSet<String> unique = new LinkedHashSet<>();
        for (String id : ids) {
            if (id == null) continue;
            String trimmed = id.trim();
            if (!trimmed.isEmpty()) unique.add(trimmed);
        }
        return new ArrayList<>(unique);
    }

    private static String encodeField(String value) {
        String safe = value == null ? "" : value;
        return Base64.getUrlEncoder().withoutPadding()
                .encodeToString(safe.getBytes(StandardCharsets.UTF_8));
    }

    private static String decodeField(String value) {
        if (value == null) throw new IllegalArgumentException("编码字段为空");
        byte[] bytes = Base64.getUrlDecoder().decode(value);
        return new String(bytes, StandardCharsets.UTF_8);
    }

    private static <T> List<T> immutableCopy(List<T> values, String label) {
        if (values == null) throw new IllegalArgumentException(label + " 不能为空");
        List<T> copy = new ArrayList<>();
        for (T value : values) {
            if (value == null) throw new IllegalArgumentException(label + " 不能包含空项");
            copy.add(value);
        }
        return Collections.unmodifiableList(copy);
    }
}
