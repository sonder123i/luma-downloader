"""Schedule local transfers, with a bounded worker pool for the Windows workbench."""

import json
import re
import stat
from pathlib import Path
from . import product_check, danmaku_ass, source_choice, bili_batch
from uuid import uuid4

from PySide6.QtCore import QIODevice, QLockFile, QObject, QSaveFile, QTimer, Signal

from . import output_plan, comment_export, video_output, stage_cleanup, queue_publish, queue_privacy
from .download_job import DownloadJob
from .batch_quality import valid_limit, limit_options
from .media_resume import Checkpoint
from . import channels, site_media, bandwidth, failure_help
from .storage import read_tasks
from . import live_capture, clip_download, dash_resume, xiaohongshu_gallery, subtitle_download


VIDEO_STORAGE_ERROR = "无法写入视频任务记录。请检查应用数据目录的写入权限或可用空间。"
PUBLISH_RECORD_ERROR = "无法写入待发布记录，已保留暂存成品，请重试。"
PUBLISH_RECONCILE_ERROR = "成品已发布，但任务记录未能写入。请检查写入权限后重试，不要重复下载。"
STAGE_REVIEW_ERROR = "暂存成品需要人工核查，已保留现场，未重新下载。"
AUTH_REPASTE_ERROR = queue_privacy.REPASTE_ERROR
GALLERY_MEDIA_OPERATIONS = frozenset({
    "download_douyin_media", "download_kuaishou_media", "download_x_media",
    "download_instagram_media", "download_xiaohongshu_media",
    "download_bilibili_media",
})

QUEUE_OPERATIONS = frozenset({
    "download", "download_audio", "download_original_audio", "download_cover", "download_subtitle", "download_danmaku",
    "download_comments", "record_live", "download_clip", "download_web_media",
    "download_douyin_media", "download_kuaishou_media", "download_x_media",
    "download_instagram_media", "download_xiaohongshu_media",
    "download_bilibili_media",
})


_LEGACY_SECRET_KV = re.compile(
    r"(?i)(?:\b(pwd|password|passcode|token|access_token|auth_key|authkey|xsec_token|signature|sig|cookie|authorization|api[_-]?key)|(提取码|访问码|密码|口令))\s*[:：=]\s*[^\s&;,#]+"
)
_LEGACY_URL = re.compile(r"https?://[^\s<>\"']+")


def _redact_legacy_text(text: str) -> str:
    """Redact explicit secrets or URL query strings from legacy migrated text."""
    if not isinstance(text, str) or not text:
        return text
    cleaned = _LEGACY_URL.sub(lambda m: queue_privacy.stored_url(m.group(0)), text)
    cleaned = _LEGACY_SECRET_KV.sub(lambda m: f"{m.group(1) or m.group(2)}=***", cleaned)
    return cleaned


class VideoQueue(QObject):
    changed = Signal(dict)
    removed = Signal(str)
    storage_error = Signal(str)
    idle = Signal()

    def __init__(self, directory, parent=None, *, worker=None, web_worker=None):
        super().__init__(parent)
        self.path = directory / "video-tasks.json"
        self.lock = QLockFile(str(directory / "video-tasks.lock"))
        self.tasks = {}
        self._meta_keys = {}
        # Share contexts are memory only: keyed by note id, discarded on a
        # restart, never merged into a task record or any persisted file.
        self.contexts = {}
        # Temporary CDN URLs never become part of a task or history row.
        self.channel_sources = {}
        self.site_sources = {}
        # Private URLs are per-task, process-private only.  A stub entry
        # (no secret) is persisted with an authRequired marker instead.
        self.private_urls = {}
        self._prepared_private = {}
        self.pending_publish = {}
        self.pending_completion = {}
        self.publish_retries = {}
        self.error = ""
        self._storage_blocked = False
        self.writable = False
        self.active = {}
        self.pausing = set()
        self.scheduled = False
        self.max_active = 2
        self._owns_workers = worker is None and web_worker is None
        self._pooled = False
        self._extra_workers = []
        self._rates = {}
        self.limit_kib = 0
        self.video_connections = 1
        self.closing = False
        self.worker = worker if worker is not None else DownloadJob(self)
        self.web_worker = web_worker if web_worker is not None else (
            DownloadJob(self) if worker is None else self.worker)
        self.load()

    @property
    def current(self):
        return next(iter(self.active), None)

    def lane(self, task):
        return self.web_worker if task.get("operation") == "download_web_media" else self.worker

    @staticmethod
    def paused_label(task):
        if task.get("operation") == "record_live":
            return "录制已中断，重试将从当前直播重新开始"
        if task.get("dashReady"):
            return "已暂停，继续时核对视频断点"
        if task.get("operation") == "download_web_media":
            return "已暂停，继续时校验断点，不支持续传则重新下载"
        return "已暂停，可重新下载"

    @staticmethod
    def _checkpoint_paths(task, folder):
        tid = task.get("id")
        if not isinstance(tid, str) or not re.fullmatch("[a-f0-9]{32}", tid):
            return ()
        if task.get("operation", "download") == "download":
            return tuple(p for lane in ("video", "audio") for p in dash_resume._paths(folder, tid, lane))
        if task.get("operation") == "download_web_media":
            point = Checkpoint(folder, tid, "")
            return (point.part, point.meta, point.temp)
        return ()

    @staticmethod
    def _checkpoint_stamp(path):
        # Checkpoint metadata can legitimately be 0 bytes after a crash, unlike
        # published products, so match size >= 0 for task-owned checkpoints.
        try:
            if queue_publish._is_link(path):
                return None
            info = path.lstat()
        except OSError:
            return None
        if not stat.S_ISREG(info.st_mode):
            return None
        return {"dev": info.st_dev, "ino": info.st_ino,
                "size": info.st_size, "mtimeNs": info.st_mtime_ns}

    @staticmethod
    def _same_checkpoint(path, stamp):
        if not isinstance(stamp, dict):
            return False
        current = VideoQueue._checkpoint_stamp(path)
        if current is None:
            return False
        try:
            return all(int(str(stamp[key])) == current[key] for key in current)
        except (KeyError, TypeError, ValueError):
            return False

    @staticmethod
    def _old_checkpoints(task):
        # Only derive exact private names from the task ID. Never trust a
        # filename stored in JSON or remove a replacement with a new identity.
        pending = []
        records = task.pop("oldCheckpoints", [])
        for record in records if isinstance(records, list) else ():
            if not isinstance(record, dict) or not isinstance(record.get("dir"), str):
                continue
            folder = Path(record["dir"])
            files = record.get("files")
            if not folder.is_absolute() or not isinstance(files, dict):
                continue
            remaining = {}
            for path in VideoQueue._checkpoint_paths(task, folder):
                stamp = files.get(path.name)
                if not VideoQueue._same_checkpoint(path, stamp):
                    continue
                try:
                    path.unlink(missing_ok=True)
                except OSError:
                    remaining[path.name] = stamp
            if remaining:
                pending.append(dict(dir=str(folder), files=remaining))
        if pending:
            task["oldCheckpoints"] = pending
        else:
            task.pop("oldCheckpoints", None)

    @staticmethod
    def clear_checkpoint(task):
        task.pop("checkpointCleanup", None)
        VideoQueue._old_checkpoints(task)
        if task.get("operation", "download") == "download":
            task.pop("dashReady", None)
            try:
                dash_resume.clear(task["saveDir"], task["id"])
            except (OSError, ValueError):
                task["checkpointCleanup"] = True
                task["error"] = "未能清理视频分片断点，请检查保存目录。"
        if task.get("operation") == "download_web_media":
            try:
                Checkpoint(task["saveDir"], task["id"], task["url"]).clear()
            except (OSError, ValueError):
                task["checkpointCleanup"] = True
                task["error"] = "未能清理下载断点，请检查保存目录。"

    def remember_context(self, post_url, context_url):
        """Bind a pasted note's share context to that note, in memory only.

        A context for a different note is refused.  A tokenless re-open leaves
        any still-valid context of the same note untouched, so re-identifying
        a note without pasted parameters cannot drop a working share context.
        The value itself is never written into a task, a file or a completion
        record.
        """
        ref = xiaohongshu_gallery.gallery_ref(post_url)
        if ref is None:
            raise ValueError("not a supported note address")
        context = xiaohongshu_gallery.share_context(context_url)
        if context is None:
            return False
        bound = xiaohongshu_gallery.gallery_ref(context)
        if bound is None or bound.post_id != ref.post_id:
            raise ValueError("share context belongs to another note")
        self.contexts[ref.post_id] = context
        return True

    def load(self):
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.writable = self.lock.tryLock(0)
            if not self.writable:
                self.error = ("视频队列正被另一个客户端使用。" if self.lock.error() == QLockFile.LockError.LockFailedError
                              else VIDEO_STORAGE_ERROR)
            if not self.path.exists():
                return
            raw_doc = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(raw_doc, dict):
                self._meta_keys = {k: v for k, v in raw_doc.items() if k != "tasks"}
            records = read_tasks(self.path)
            interrupted = False
            migrated = False
            private_records = {}
            for task in records:
                if not isinstance(task, dict) or not all(isinstance(task.get(key), str) for key in (
                    "id", "name", "status", "url", "saveDir",
                )) or not task["id"] or task["id"] in self.tasks:
                    raise ValueError("invalid video task")
                # Older task files may still carry a private URL.  Desensitise
                # before any other validation and migrate atomically below;
                # the task id, status, product path and stamps are preserved.
                privacy = queue_privacy.classify(task["url"])
                if privacy.private:
                    task["url"] = privacy.stored
                    if privacy.auth_required:
                        task["authRequired"] = True
                    migrated = True
                for text_key in ("name", "error"):
                    if isinstance(task.get(text_key), str):
                        redacted = _redact_legacy_text(task[text_key])
                        if redacted != task[text_key]:
                            task[text_key] = redacted
                            migrated = True
                if "authRequired" in task and task["authRequired"] is not True:
                    raise ValueError("invalid video task")
                if "pendingPublish" in task and not queue_publish.valid_record(
                        task["pendingPublish"], task_id=task["id"]):
                    # A record without a verifiable identity is never trusted.
                    task.pop("pendingPublish")
                    migrated = True
                if "stage" in task and not queue_publish.valid_binding(task["stage"]):
                    task.pop("stage")
                    migrated = True
                if "operation" in task and (
                    not isinstance(task["operation"], str) or not task["operation"]
                ):
                    raise ValueError("invalid video task")
                if "height_limit" in task and (
                    not valid_limit(task["height_limit"]) or task.get("height") is not None
                    or task.get("operation", "download") != "download"
                ):
                    raise ValueError("invalid batch resolution")
                if (("area" in task and (task.get("operation") != "download_danmaku"
                        or type(task["area"]) is not int or task["area"] not in danmaku_ass.AREAS))
                        or ("embed" in task and (task["embed"] is not True
                        or task.get("operation") != "download_subtitle" or not isinstance(task.get("parent_id"),str)))
                        or ("skip_existing" in task and (task["skip_existing"] is not True
                        or task.get("operation","download") != "download"))):
                    raise ValueError("invalid output options")
                if "policy" in task and (task.get("operation", "download") != "download"
                        or not isinstance(task["policy"], str) or task["policy"] not in source_choice.POLICIES):
                    raise ValueError("invalid output policy")
                if "video_codec" in task and (task.get("operation", "download") != "download"
                        or not isinstance(task["video_codec"], str) or task["video_codec"] not in video_output.CODECS):
                    raise ValueError("invalid video codec")
                if "audio_format_id" in task and (
                        task.get("operation") != "download_original_audio"
                        or not isinstance(task["audio_format_id"], str)
                        or not re.fullmatch(r"[0-9]{1,12}", task["audio_format_id"])):
                    raise ValueError("invalid audio stream")
                if not output_plan.valid(task.get("output_stem"), task.get("expected_size"), task["saveDir"]):
                    raise ValueError("invalid output plan")
                if "cleanup" in task and not stage_cleanup.valid_record(task["cleanup"]):
                    # A record without a verifiable owner is never trusted;
                    # the folder itself stays untouched.
                    task.pop("cleanup")
                if task.get("operation") == "record_live":
                    if not live_capture.site(task["url"]) or not live_capture.valid(task.get("live_seconds")):
                        raise ValueError("invalid live task")
                elif "live_seconds" in task:
                    raise ValueError("unexpected live duration")
                if task.get("operation") == "download_subtitle":
                    if not (bili_batch.preference(task.get("subtitle_track"), task["url"])
                            or subtitle_download.normalize_track(task.get("subtitle_track"))):
                        raise ValueError("invalid video task")
                elif "subtitle_track" in task:
                    raise ValueError("invalid video task")
                if task.get("operation") == "download_clip":
                    try:
                        clip_download.validate_clip_range(task.get("clip_range"))
                    except clip_download.ClipError:
                        raise ValueError("invalid video task") from None
                elif "clip_range" in task:
                    try:
                        clip_download.validate_clip_range(task["clip_range"])
                    except clip_download.ClipError:
                        raise ValueError("invalid video task") from None
                if task.get("operation", "download") == "download" and task["status"] in {
                        "queued", "running", "cancelling", "paused", "failed"}:
                    if dash_resume.available(task["saveDir"], task["id"]):
                        task["dashReady"] = True
                    else:
                        task.pop("dashReady", None)
                if type(task.get("priority", 0)) is not int or task.get("priority", 0) not in (0, 1):
                    task.pop("priority", None)
                if type(task.get("limitKiB")) is not int or not 1 <= task["limitKiB"] <= bandwidth.MAX_KIB:
                    task.pop("limitKiB", None)
                if task["status"] in {"queued", "running", "cancelling"} and "pendingPublish" not in task:
                    interrupted = True
                    if task["status"] == "cancelling":
                        task["cancelRequested"] = True
                    task.update(status="paused", percent=0, phase=self.paused_label(task))
                self.tasks[task["id"]] = task
                if "pendingPublish" in task or "stage" in task:
                    private_records[task["id"]] = task
            # Older bundles only marked the parent. Resolve after loading all
            # rows so order is irrelevant, without forcing a migration write.
            for child in self.tasks.values():
                parent_id = child.get("parent_id")
                if not isinstance(parent_id, str) or child.get("operation") not in (
                        "download_cover", "download_subtitle", "download_danmaku", "download_original_audio"):
                    continue
                parent = self.tasks.get(parent_id)
                if (parent and parent.get("authRequired") is True and not parent.get("parent_id")
                        and parent.get("operation", "download") == "download"
                        and parent["url"] and parent["url"] == child["url"]):
                    child["authRequired"] = True
            if (interrupted or migrated) and self.writable:
                self.save()
        except ValueError:
            self.writable = False
            self.error = "视频任务记录格式异常。现有记录已保留，请检查数据文件。"
        except OSError:
            self.writable = False
            self.error = VIDEO_STORAGE_ERROR
        if self.writable and not self.error and not self.closing:
            # Reconcile recorded publish intents before any scheduling.  A
            # finished product is only credited to this task after its stable
            # identity and original save directory match again.
            for tid in list(private_records):
                task = self.tasks.get(tid)
                if not isinstance(task, dict):
                    continue
                if "pendingPublish" in task:
                    self.recover_publish(tid)
                elif "stage" in task:
                    self.recover_stage(tid)
            # Leftover staging folders recorded by earlier finished tasks are
            # retried only after their ownership and path are verified again.
            self.recover_cleanup()
            self._drain_removals()
            for tid, task in list(self.tasks.items()):
                if (task.get("cancelRequested") is True and task.get("status") == "paused"
                        and not any(k in task for k in ("stage", "pendingPublish", "stageHold"))):
                    cancelled = dict(task, status="cancelled", phase="", checkpointCleanup=True)
                    cancelled.pop("cancelRequested", None)
                    cancelled.pop("dashReady", None)
                    self.commit_task(cancelled)
                if self.tasks[tid].get("checkpointCleanup") is True or self.tasks[tid].get("oldCheckpoints"):
                    self._retry_cleanup(tid)

    def _retry_cleanup(self, tid, retries=2):
        if self.closing or not self.writable or tid in self.active:
            return
        task = self.tasks.get(tid)
        if not task or task.get("stage") or task.get("pendingPublish"):
            return
        if task.get("cleanup"):
            self.recover_cleanup(tid)
            task = self.tasks.get(tid, {})
        # checkpointCleanup is only set when checkpoints must be discarded;
        # never gate it on status, or a failed/paused task could never be removed.
        # Old-directory checkpoints are retried alone so they never clear the
        # current saveDir checkpoints of a paused/failed task.
        if task.get("checkpointCleanup") is True or task.get("oldCheckpoints"):
            updated = dict(task)
            if updated.get("error") in ("未能清理视频分片断点，请检查保存目录。", "未能清理下载断点，请检查保存目录。"):
                updated["error"] = ""
            if updated.get("checkpointCleanup") is True:
                self.clear_checkpoint(updated)
            else:
                self._old_checkpoints(updated)
            if updated != task:
                self.commit_task(updated)
            task = self.tasks.get(tid, {})
        if retries and (task.get("checkpointCleanup") or task.get("oldCheckpoints") or task.get("cleanup")):
            QTimer.singleShot(1500, self, lambda: self._retry_cleanup(tid, retries - 1))

    def _cleanup_before_forget(self, keys):
        for tid in keys:
            task = self.tasks[tid]
            if task.get("stage") or task.get("pendingPublish"):
                return False
            if task.get("cleanup") or task.get("checkpointCleanup"):
                self._retry_cleanup(tid, 0)
                task = self.tasks[tid]
                if task.get("cleanup") or task.get("checkpointCleanup"):
                    return False
        return True

    def recover_cleanup(self, task_id=None):
        """Remove verifiable staging leftovers recorded on finished tasks.

        Only the exact folder named by a valid record is considered, after
        its ownership marker and save-directory location match again.  Active
        tasks, resume checkpoints and every other path are left untouched.
        Returns the set of task ids whose record was cleared.
        """
        if self.closing or not self.writable:
            return set()
        recovered = set()
        ids = [task_id] if task_id is not None else list(self.tasks)
        for tid in ids:
            task = self.tasks.get(tid)
            if (not isinstance(task, dict) or tid in self.active
                    or task.get("status") in {"queued", "running", "cancelling"}):
                continue
            if "stage" in task or "pendingPublish" in task:
                # A task that still points at a staged product must never
                # have that folder removed by cleanup recovery.
                continue
            record = task.get("cleanup")
            if not stage_cleanup.valid_record(record):
                continue
            try:
                stage_cleanup.remove_stage(record["path"], record["token"], parent=record["dir"])
            except (stage_cleanup.CleanupRefused, OSError):
                continue
            updated = dict(task)
            updated.pop("cleanup", None)
            hint = stage_cleanup.cleanup_hint(record["path"])
            error = updated.get("error")
            if isinstance(error, str) and hint in error:
                remaining = error.replace(hint, "").strip()
                if remaining:
                    updated["error"] = remaining
                else:
                    updated.pop("error", None)
            if self.commit_task(updated):
                recovered.add(tid)
        return recovered

    def _publish_hook(self, task_id):
        """Return the pre-publish callback that persists the publish intent."""
        def hook(candidate):
            task = self.tasks.get(task_id)
            if not isinstance(task, dict) or task.get("status") != "running":
                return False
            binding = task.get("stage")
            try:
                stage = Path(candidate["stage"])
            except (KeyError, TypeError, ValueError):
                return False
            if binding is not None:
                if candidate.get("stageToken") != binding["token"] or stage.name != binding["name"]:
                    return False
            try:
                record = queue_publish.build_record(task_id, candidate)
            except queue_publish.PublishDeferred:
                return False
            folder = queue_publish.save_directory(task)
            if folder is None or queue_publish.candidate_path(folder, record["name"]) is None:
                return False
            if not stage_cleanup.stage_owned(stage, record["stageToken"], parent=folder):
                return False
            # Write the minimal ready record into the controlled stage before
            # the queue records its publish intent, so a restart can prove
            # which staged product belongs to this task.
            ready = {"taskId": task_id, "stageToken": record["stageToken"],
                     "filename": record["source"], "candidate": record["name"],
                     "identity": {key: record[key] for key in ("dev", "ino", "size", "mtimeNs")}}
            for key in ("media", "originalAudio", "skipped"):
                if key in record:
                    ready[key] = record[key]
            try:
                stage_cleanup.write_ready(stage, ready)
            except (stage_cleanup.CleanupRefused, OSError):
                return False
            updated = dict(task, pendingPublish=record)
            previous = self.tasks.get(task_id)
            self.tasks[task_id] = updated
            self.pending_publish[task_id] = record
            try:
                self.save()
            except OSError:
                self.tasks[task_id] = previous
                self.report_error(PUBLISH_RECORD_ERROR)
                return False
            if self.error:
                self.report_error("")
            return True
        return hook

    def _complete_publish(self, task, record, path):
        """Build the completed task from a verified publish record."""
        updated = dict(task)
        updated.pop("pendingPublish", None)
        updated.pop("stage", None)
        updated.pop("stageHold", None)
        updated.update(status="completed", percent=100, phase="", filePath=str(path),
                       fileStamp=product_check.fingerprint(path))
        updated.pop("error", None)
        if record.get("skipped") is True:
            updated.update(phase="已跳过相同的已验证成品", skipped=True)
        audio = record.get("originalAudio")
        if isinstance(audio, dict):
            updated.update(verified=True, original_audio=audio,
                           phase=f"原音轨 · {audio['codec']} · {audio['rate']} Hz · {audio['channels']} 声道")
        media = record.get("media")
        if isinstance(media, dict):
            updated.update(verified=True, media=media)
            if not record.get("skipped"):
                updated["phase"] = f"已完成 · {media['height']}p · {media['codec']} · {media['fps']} fps"
                if media.get("dynamic"):
                    updated["phase"] += " · " + media["dynamic"]
                if task.get("height_limit") and media["height"] < task["height_limit"]:
                    updated["phase"] += f" · 上限 {task['height_limit']}p，按可用片源和策略选择"
        return updated

    def _finish_recovered(self, task_id, task, record, folder, candidate):
        """Commit a verified recovered product and safely drop its stage."""
        completed = self._complete_publish(task, record, candidate)
        completed.pop("stage", None)
        completed.pop("stageHold", None)
        if not self.commit_task(completed):
            return None
        queue_publish.remove_published_stage(record, folder)
        self.private_urls.pop(task_id, None)
        self.site_sources.pop(task_id, None)
        return completed

    def recover_publish(self, task_id):
        """Reconcile one recorded publish intent.  Returns the completed task."""
        task = self.tasks.get(task_id)
        if not isinstance(task, dict) or task_id in self.active or self.closing or not self.writable:
            return None
        record = task.get("pendingPublish")
        if not queue_publish.valid_record(record, task_id=task_id):
            return None
        folder = queue_publish.save_directory(task)
        if folder is None:
            return None
        candidate = queue_publish.candidate_path(folder, record["name"])
        if candidate is not None and candidate.exists() and queue_publish.matches_identity(candidate, record):
            return self._finish_recovered(task_id, task, record, folder, candidate)
        # A published product may exist under the next candidate when the
        # first attempt lost a race; never claim a same-name user file.
        seen = set()
        current = record["name"]
        while candidate is None or (candidate.exists() and not queue_publish.matches_identity(candidate, record)):
            if current in seen:
                return None
            seen.add(current)
            current = queue_publish.next_candidate_name(current)
            candidate = queue_publish.candidate_path(folder, current)
            if candidate is None:
                return None
        if not candidate.exists():
            # A crash before the actual publish left the staged product with
            # its owner marker.  Publish only that exact verified item.
            staged = queue_publish.staged_source(record, folder)
            if staged is None:
                return None
            updated = dict(task, pendingPublish=dict(record, name=current))
            if not self.commit_task(updated):
                return None
            try:
                queue_publish.publish_no_overwrite(staged, candidate)
            except OSError:
                return None
        else:
            updated = dict(task, pendingPublish=dict(record, name=current))
            if not self.commit_task(updated):
                return None
        if not queue_publish.matches_identity(candidate, updated["pendingPublish"]):
            return None
        return self._finish_recovered(task_id, updated, updated["pendingPublish"], folder, candidate)

    def recover_stage(self, task_id):
        """Reconcile a persisted stage binding (pre-publish failure / crash).

        Only the exact folder named on the task, carrying the recorded owner
        token and a ready record with the same identity, can be published.
        Without that evidence the pointer is kept and the task pauses for
        manual review; an ordinary interrupted download is cleared normally.
        """
        task = self.tasks.get(task_id)
        if not isinstance(task, dict) or task_id in self.active or self.closing or not self.writable:
            return None
        binding = task.get("stage")
        if not queue_publish.valid_binding(binding):
            return None
        folder = queue_publish.save_directory(task)
        if folder is None:
            return None
        stage = folder / binding["name"]
        owned = stage_cleanup.stage_owned(stage, binding["token"], parent=folder)
        ready = stage_cleanup.read_ready(stage, task_id, binding["token"]) if owned else None
        if ready is None:
            if task.get("stageHold") is True:
                # A verified finished product may have failed to write its
                # ready record.  Never redownload or delete: pause for review.
                if task.get("status") != "paused" or task.get("error") != STAGE_REVIEW_ERROR:
                    self.commit_task(dict(task, status="paused", percent=0, error=STAGE_REVIEW_ERROR))
                return None
            # Ordinary interruption while downloading: no verified product.
            if stage_cleanup.stage_has_product(stage):
                # The worker may have finished before the ready record could
                # be written.  Keep the pointer and pause for review: never
                # delete a possibly finished product and never redownload.
                if task.get("status") != "paused" or task.get("error") != STAGE_REVIEW_ERROR:
                    self.commit_task(dict(task, status="paused", percent=0,
                                          error=STAGE_REVIEW_ERROR, stageHold=True))
                return None
            # Clear the pointer and remove only our own verified stage folder
            # (resume checkpoints live next to it and are left untouched).
            updated = dict(task)
            try:
                stage_cleanup.remove_stage(stage, binding["token"], parent=folder)
            except (stage_cleanup.CleanupRefused, OSError):
                if owned:
                    updated["cleanup"] = dict(path=str(stage), token=binding["token"], dir=str(folder))
            updated.pop("stage", None)
            updated.pop("stageHold", None)
            self.commit_task(updated)
            return None
        record = {
            "taskId": task_id, "name": ready["candidate"], "stage": binding["name"],
            "stageToken": binding["token"], "source": ready["filename"],
            **{key: ready["identity"][key] for key in ("dev", "ino", "size", "mtimeNs")},
        }
        for key in ("media", "originalAudio", "skipped"):
            if key in ready:
                record[key] = ready[key]
        if not queue_publish.valid_record(record, task_id=task_id):
            return None
        staged = queue_publish.staged_source(record, folder)
        if staged is None:
            if task.get("status") != "paused" or task.get("error") != STAGE_REVIEW_ERROR:
                self.commit_task(dict(task, status="paused", percent=0, error=STAGE_REVIEW_ERROR))
            return None
        updated = dict(task, pendingPublish=record)
        if not self.commit_task(updated):
            return None
        candidate = queue_publish.candidate_path(folder, record["name"])
        if candidate is not None and candidate.exists() and queue_publish.matches_identity(candidate, record):
            return self._finish_recovered(task_id, updated, record, folder, candidate)
        target = queue_publish.publish_staged(staged, folder, record["name"])
        if target is None:
            if task.get("status") != "paused" or task.get("error") != STAGE_REVIEW_ERROR:
                self.commit_task(dict(task, status="paused", percent=0, error=STAGE_REVIEW_ERROR))
            return None
        final = dict(record, name=target.name)
        if not queue_publish.matches_identity(target, final):
            return None
        updated = dict(updated, pendingPublish=final)
        if not self.commit_task(updated):
            return None
        return self._finish_recovered(task_id, updated, final, folder, target)

    def _finish_completed(self, task_id, completed):
        """Commit a completed state once; keep a blocking pending record on failure."""
        previous = self.tasks.get(task_id)
        self.tasks[task_id] = completed
        try:
            self.save()
        except OSError:
            self.tasks[task_id] = previous
            pending = dict(task if previous is None else previous,
                       status="paused", percent=0, error=PUBLISH_RECONCILE_ERROR)
            self.tasks[task_id] = pending
            self.pending_completion[task_id] = completed
            self.report_error(VIDEO_STORAGE_ERROR)
            self._schedule_publish_retry(task_id)
            self.changed.emit(self._signal_task(pending))
            return False
        if self.error:
            self.report_error("")
        self.pending_completion.pop(task_id, None)
        self.publish_retries.pop(task_id, None)
        self.private_urls.pop(task_id, None)
        self.changed.emit(self._signal_task(completed))
        return True

    def _schedule_publish_retry(self, task_id):
        """Bounded backoff that only commits/clears pending publish records."""
        if self.closing or not (task_id in self.pending_completion or task_id in self.pending_publish):
            return
        delay, attempts = self.publish_retries.get(task_id, (250, 3))
        if attempts <= 0:
            return
        self.publish_retries[task_id] = (min(delay * 2, 4000), attempts - 1)
        QTimer.singleShot(delay, self, lambda: self._retry_publish_commit(task_id))

    def _retry_publish_commit(self, task_id):
        if self.closing or not self.writable:
            return
        if task_id in self.pending_completion:
            self._finish_completed(task_id, self.pending_completion[task_id])
            return
        record = self.pending_publish.get(task_id)
        task = self.tasks.get(task_id)
        if not isinstance(task, dict) or not queue_publish.valid_record(record, task_id=task_id):
            return
        folder = queue_publish.save_directory(task)
        if folder is None:
            return
        updated = dict(task, pendingPublish=record, status="paused", error=PUBLISH_RECORD_ERROR)
        if self.commit_task(updated):
            self.recover_publish(task_id)

    def save(self):
        if not self.writable:
            raise OSError(self.error or VIDEO_STORAGE_ERROR)
        file = QSaveFile(str(self.path))
        file.setDirectWriteFallback(False)
        payload = dict(self._meta_keys)
        payload["tasks"] = list(self.tasks.values())
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        if not file.open(QIODevice.OpenModeFlag.WriteOnly):
            raise OSError(VIDEO_STORAGE_ERROR)
        if file.write(data) != len(data):
            file.cancelWriting()
            raise OSError(VIDEO_STORAGE_ERROR)
        if not file.commit():
            raise OSError(VIDEO_STORAGE_ERROR)

    @staticmethod
    def _signal_task(task):
        """Shallow public view for Qt signals: internal recovery data stays internal."""
        if not isinstance(task, dict):
            return task
        return {key: value for key, value in task.items()
                if key not in {"pendingPublish", "cleanup", "stage", "checkpointCleanup", "oldCheckpoints", "cancelRequested"}}

    def report_error(self, message):
        self.error = message
        self._storage_blocked = bool(message)
        self.storage_error.emit(message)

    def commit_task(self, task):
        task_id = task["id"]
        previous = self.tasks.get(task_id)
        self.tasks[task_id] = task
        try:
            self.save()
        except OSError as error:
            if previous is None:
                self.tasks.pop(task_id)
            else:
                self.tasks[task_id] = previous
            self.report_error(str(error))
            return False
        if self.error:
            self.report_error("")
        self.changed.emit(self._signal_task(task))
        return True

    def enqueue_outputs(self, requests):
        """Commit one confirmation in a single atomic queue snapshot."""
        if not requests or self.closing:
            return []
        pending = []
        prepared_ids = []
        required = 0
        directory = requests[0]["directory"]
        try:
            for request in requests:
                if request["directory"] != directory:
                    raise ValueError("请使用同一个保存目录。")
                task = self.enqueue(**request, _prepare=True)
                if task is None:
                    for tid in prepared_ids:
                        self._prepared_private.pop(tid, None)
                    return []
                prepared_ids.append(task["id"])
                from .output_plan import preflight
                spec = task["output"]
                if preflight(directory, spec, task.get("operation", "download")) is not None:
                    required += spec["required_bytes"] or 0
                pending.append(task)
            import shutil
            if required > shutil.disk_usage(directory).free:
                raise OSError("空间不足")
        except Exception:
            for tid in prepared_ids:
                self._prepared_private.pop(tid, None)
            raise
        self.tasks.update((task["id"], task) for task in pending)
        try:
            self.save()
        except (OSError, ValueError) as error:
            for task in pending:
                self.tasks.pop(task["id"], None)
                self._prepared_private.pop(task["id"], None)
            self.report_error(str(error))
            return []
        for task in pending:
            raw = self._prepared_private.pop(task["id"], None)
            if raw is not None:
                self.private_urls[task["id"]] = raw
        if self.error:
            self.report_error("")
        for task in pending:
            self.changed.emit(self._signal_task(task))
        self.schedule()
        return pending

    def enqueue(self, *, url, name, directory, height, operation="download", subtitle_track=None,
                clip_range=None, height_limit=None, output=None, _prepare=False,
                live_seconds=None, output_stem=None, expected_size=None,
                video_codec=None, attachments=None, embed=False, area=None,
                skip_existing=False, policy=None, reuse_pending=False, site_source=None,
                audio_format_id=None):
        privacy = queue_privacy.classify(url)
        url = privacy.stored
        privacy_raw = privacy.raw
        if site_source is not None:
            site_source = site_media.clean(url, site_source)
            if (not site_source or url != site_source["page"] or operation != "download"
                    or attachments or output or _prepare):
                self.error = site_media.EXPIRED
                return None
        if policy is not None and (operation != "download" or not isinstance(policy, str)
                                   or policy not in source_choice.POLICIES):
            self.error = "输出策略无效。"
            return None
        if ((embed and (operation != "download" or not isinstance(attachments, dict)
                         or "download_subtitle" not in attachments))
                or (skip_existing and operation != "download")
                or (area is not None and (type(area) is not int or area not in danmaku_ass.AREAS
                    or not (operation == "download_danmaku" or (operation == "download"
                        and isinstance(attachments, dict) and "download_danmaku" in attachments))))):
            self.error = "请核对字幕、弹幕和重名设置。"
            return None
        if video_codec is not None and (operation != "download" or not isinstance(video_codec, str)
                                        or video_codec not in video_output.CODECS):
            self.error = "视频编码无效。"
            return None
        if audio_format_id is not None and (
                operation != "download_original_audio"
                or not isinstance(audio_format_id, str)
                or not re.fullmatch(r"[0-9]{1,12}", audio_format_id)):
            self.error = "所选音轨无效。"
            return None
        if (not output_plan.valid(output_stem, expected_size, directory)
                or (operation != "download" and (output_stem is not None or expected_size is not None))
                or (operation == "download_comments" and not comment_export.supported(url))):
            self.error = "输出设置无效，请重新选择。"
            return None
        if operation == "record_live":
            if not live_capture.site(url) or not live_capture.valid(live_seconds):
                self.error = "请检查直播地址和录制时长。"
                return None
        elif live_seconds is not None:
            self.error = "普通任务不能指定直播时长。"
            return None
        if height_limit is not None and (operation != "download" or height is not None
                                         or not valid_limit(height_limit)):
            self.error = "批量画质设置无效，请重新选择。"
            return None
        if operation not in QUEUE_OPERATIONS:
            # An unknown kind must never be written or started; the caller
            # reads ``error`` for the reason.
            self.error = "不支持的下载类型，无法加入队列。"
            return None
        track = None
        range_ = None
        if operation == "download_subtitle":
            track = bili_batch.preference(subtitle_track, url) or subtitle_download.normalize_track(subtitle_track)
            if track is None:
                self.error = "字幕轨道信息无效，请重新选择字幕后加入队列。"
                return None
        if operation == "download_clip":
            try:
                range_ = clip_download.validate_clip_range(clip_range)
            except clip_download.ClipError as error:
                self.error = str(error)
                return None
        task = {"id": uuid4().hex, "provider": "video", "url": url, "name": name,
                "saveDir": directory, "height": height, "status": "queued", "percent": 0}
        if output is not None:
            from .output_plan import validate_output
            validate_output(output, operation)
            task["output"] = dict(output)
        task.update(limit_options(height_limit))
        if skip_existing:
            task["skip_existing"] = True
        if area and operation == "download_danmaku":
            task["area"] = area
        if policy:
            task["policy"] = policy
        if video_codec:
            task["video_codec"] = video_codec
        if audio_format_id:
            task["audio_format_id"] = audio_format_id
        if output_stem:
            task["output_stem"] = output_stem
        if expected_size:
            task["expected_size"] = expected_size
        if privacy.auth_required:
            task["authRequired"] = True
        if operation == "download_xiaohongshu_media":
            ref = xiaohongshu_gallery.gallery_ref(url)
            if ref is not None and ref.post_id in self.contexts:
                # A share context is memory only and dies with the process.
                # Mark the task so a restart asks for a fresh paste instead
                # of silently sending a tokenless request.
                task["authRequired"] = True
                privacy_raw = privacy.raw or url
        if operation == "record_live":
            task["live_seconds"] = live_seconds
        if operation != "download":
            # Only a non-default kind records its operation so every
            # previously written task keeps its original shape and route.
            task["operation"] = operation
        if track is not None:
            task["subtitle_track"] = track
        if range_ is not None:
            task["clip_range"] = range_
        if site_source:
            task["site_video"] = True
        if _prepare:
            if privacy_raw is not None:
                self._prepared_private[task["id"]] = privacy_raw
            return task
        if reuse_pending and not attachments and not self.closing and operation != "record_live":
            # Keep the complete locator (including part/media selectors).
            # Never repurpose an attachment, a completed job or a live capture.
            # Two URLs that only differ in private authorization must not be
            # merged just because their persisted canonical form is equal.
            # After restart both private URLs may be absent from memory. A
            # stripped placeholder still differs from a usable public URL.
            fields = ("authRequired", "site_video", "height", "height_limit", "video_codec", "policy", "output",
                      "output_stem", "expected_size", "skip_existing", "area", "subtitle_track", "clip_range",
                      "audio_format_id")
            for old in self.tasks.values():
                if (old["status"] in {"queued", "running", "paused"} and not old.get("parent_id")
                        and old.get("operation", "download") == operation
                        and old["url"] == url and Path(old["saveDir"]) == Path(directory)
                        and self.private_urls.get(old["id"]) == privacy_raw
                        and all(old.get(k) == task.get(k) for k in fields)):
                    if site_source:
                        self.site_sources[old["id"]] = site_source
                    return dict(old, already_pending=True)
        if attachments and not self.closing:
            if operation != "download" or not isinstance(attachments, dict):
                self.error = "附加资源设置无效。"
                return None
            labels = {"download_cover": "封面", "download_subtitle": "字幕", "download_danmaku": "弹幕"}
            if bili_batch.supported(url):
                labels["download_original_audio"] = "原音轨"
            bundle = [task]
            for kind, value in attachments.items():
                if kind not in labels:
                    self.error = "附加资源类型无效。"
                    return None
                child = dict(id=uuid4().hex, provider="video", url=url, name=f"{name}（{labels[kind]}）",
                             saveDir=directory, height=None, status="queued", percent=0,
                             operation=kind, parent_id=task["id"])
                if task.get("authRequired"):
                    child["authRequired"] = True
                if kind == "download_subtitle":
                    track = bili_batch.preference(value, url) or subtitle_download.normalize_track(value)
                    if track is None:
                        self.error = "请选择有效的字幕轨道。"
                        return None
                    child["subtitle_track"] = track
                    if embed:
                        child.update(embed=True, name=f"{name}（内嵌字幕 MKV）")
                if kind == "download_danmaku" and area:
                    child.update(area=area, name=f"{name}（弹幕 ASS {area}%）")
                bundle.append(child)
            self.tasks.update((item["id"], item) for item in bundle)
            try:
                self.save()
            except OSError as error:
                for item in bundle:
                    self.tasks.pop(item["id"], None)
                self.report_error(str(error))
                return None
            if self.error:
                self.report_error("")
            for item in bundle:
                self.changed.emit(self._signal_task(item))
            if privacy_raw is not None:
                for item in bundle:
                    self.private_urls[item["id"]] = privacy_raw
            self.schedule()
            return task
        if not self.closing and self.commit_task(task):
            if privacy_raw is not None:
                self.private_urls[task["id"]] = privacy_raw
            if site_source:
                self.site_sources[task["id"]] = site_source
            self.schedule()
            return task
        return None

    def schedule(self):
        if not self.scheduled and not self.closing:
            self.scheduled = True
            QTimer.singleShot(0, self, self.start_next)

    def set_priority(self, task_id, level):
        task = self.tasks.get(task_id)
        if (self.closing or not self.writable or type(level) is not int or level not in (0, 1)
                or not task or task["status"] not in {"queued", "paused", "failed"}):
            return False
        if task.get("priority", 0) == level:
            return True
        updated = dict(task)
        if level:
            updated["priority"] = level
        else:
            updated.pop("priority", None)
        if not self.commit_task(updated):
            return False
        self.schedule()
        return True

    def configure_transport(self, *, slots, connections, limit_kib):
        previous = self.max_active
        self._pooled = self._owns_workers
        self.max_active = slots
        self.limit_kib = limit_kib
        self.video_connections = connections
        self._redistribute()
        if slots > previous and any(t["status"] == "queued" for t in self.tasks.values()):
            self.schedule()

    def set_limit(self, tid, kib):
        task = self.tasks.get(tid)
        if (not task or self.closing or not self.writable or type(kib) is not int
                or not 0 <= kib <= bandwidth.MAX_KIB or task.get("operation", "download")
                not in ("download", "download_web_media") or task["status"] not in
                ("queued", "running", "paused", "failed")):
            return False
        updated = dict(task)
        if kib:
            updated["limitKiB"] = kib
        else:
            updated.pop("limitKiB", None)
        if not self.commit_task(updated):
            return False
        self._redistribute()
        return True

    def _redistribute(self):
        caps = {}
        for tid in self._rates:
            task = self.tasks[tid]
            limits = [task.get("limitKiB", 0)]
            if task.get("operation") == "download_web_media":
                limits.append(self.web_worker.web_limit_kib)
            caps[tid] = min(filter(None, limits), default=0)
        for tid, rate in bandwidth.allocate(self.limit_kib, caps).items():
            self._rates[tid].write(rate)

    def effective_rate(self, tid):
        word = self._rates.get(tid)
        return word.read() if word else 0

    def _start_pool(self):
        # Keep attachments, muxing and galleries on their original lane.
        candidates = sorted((t for t in self.tasks.values() if t["status"] == "queued"),
                            key=lambda t: t.get("priority") != 1)
        for task in candidates:
            if self.closing or self._storage_blocked or not self.writable or len(self.active) >= self.max_active:
                break
            if self.tasks.get(task["id"]) is not task or task["status"] != "queued":
                continue
            parent = self.tasks.get(task.get("parent_id"), {})
            if parent.get("status") in ("running", "queued", "cancelling"):
                continue
            worker = self.lane(task)
            busy = {entry[0] for entry in self.active.values()}
            if worker in busy:
                if task.get("operation", "download") not in ("download", "download_web_media"):
                    continue
                worker = next((job for job in self._extra_workers if job not in busy), None)
                if worker is None:
                    worker = DownloadJob(self)
                    self._extra_workers.append(worker)
            self._start(task, worker)

    def start_next(self):
        self.scheduled = False
        if self._pooled:
            self._start_pool()
            return
        # First queued task per priority and lane. Preserve original insertion order
        # within a tier, including single-slot scheduling across different lanes.
        tiers = ({}, {})
        for task in self.tasks.values():
            if task["status"] == "queued":
                level = task.get("priority")
                tier = 1 if type(level) is int and level == 1 else 0
                tiers[tier].setdefault(self.lane(task), task["id"])
        started = set()
        for candidates in reversed(tiers):
            for worker, task_id in candidates.items():
                if self.closing or self._storage_blocked or not self.writable or len(self.active) >= self.max_active:
                    return
                if worker in started or any(a[0] is worker for a in self.active.values()):
                    continue
                task = self.tasks.get(task_id)
                if task and task["status"] == "queued":
                    started.add(worker)
                    self._start(task, worker)

    def _recovery_hold(self, task_id, task):
        """True when a fresh download must not start over this task's stage."""
        return bool(task.get("stageHold") is True
                    or "pendingPublish" in task
                    or queue_publish.valid_binding(task.get("stage"))
                    or task_id in self.pending_completion
                    or task_id in self.pending_publish)

    def _start(self, task, worker):
        task_id = task["id"]
        if self._recovery_hold(task_id, task):
            # Execution boundary: a held/pending stage is never reused for a
            # fresh download.  A queued row goes through the single recovery
            # path, which may publish a verified product but never re-downloads.
            if task.get("status") == "queued":
                paused = dict(task, status="paused", percent=0, phase=self.paused_label(task),
                              error=task.get("error") or STAGE_REVIEW_ERROR)
                if self.commit_task(paused):
                    self.retry(task_id)
            return
        running = dict(task, status="running", percent=None, phase="正在准备下载…")
        running.pop("dashReady", None)
        # Preallocate the controlled stage name/token in the same atomic
        # running commit, so a restart can find the one folder this task owns
        # without scanning and cannot mistake a user folder for it.
        binding = task.get("stage")
        if not queue_publish.valid_binding(binding):
            binding = queue_publish.new_binding()
        running["stage"] = binding
        # A queued signal from a previous attempt must never finish a retry.
        def progress(phase, percent):
            if self.active.get(task_id) is attempt:
                self.progress(phase, percent, task_id)

        def done(outcome):
            if self.active.get(task_id) is attempt:
                self.finished(outcome, task_id)

        attempt = (worker, progress, done)
        self.active[task_id] = attempt
        if not self.commit_task(running):
            self.active.pop(task_id)
            return
        worker.progress.connect(progress)
        worker.completed.connect(done)
        if self.closing or running["status"] == "cancelling":
            done({"kind": "cancelled"})
            return
        operation = task.get("operation", "download")
        if operation not in QUEUE_OPERATIONS:
            done({"kind": "error", "text": "这条任务的下载类型不受支持，无法开始。"})
            return
        # A task persisted with a placeholder needs its memory-only original
        # URL again.  A restart never sends a degraded request without it.
        worker_url = self.private_urls.get(task_id) or task["url"]
        if task.get("authRequired") and task_id not in self.private_urls:
            done({"kind": "error", "text": AUTH_REPASTE_ERROR, "authRequired": True})
            return
        context = None
        if operation == "download_xiaohongshu_media":
            ref = xiaohongshu_gallery.gallery_ref(task["url"])
            if ref is not None:
                context = self.contexts.get(ref.post_id)
        hook = self._publish_hook(task_id)
        try:
            worker.stage_binding = binding
            if self._pooled and operation in ("download", "download_web_media", "download_audio", "download_original_audio", *GALLERY_MEDIA_OPERATIONS):
                worker.rate_word = self._rates[task_id] = bandwidth.RateWord()
                worker.video_connections = self.video_connections
                worker.web_connections = self.web_worker.web_connections
                worker.web_limit_kib = self.web_worker.web_limit_kib
                self._redistribute()
            if "output" in task:
                from .output_plan import preflight
                try:
                    target = preflight(task["saveDir"], task["output"], operation)
                except (ValueError, OSError):
                    done({"kind": "error", "text": "请检查输出设置、保存目录与磁盘空间。"})
                    return
                if target is None:
                    done({"kind": "skipped"})
                    return
                worker.start(operation, worker_url, directory=task["saveDir"],
                             height=task.get("height"), output=task["output"],
                             resume_id=task_id if operation == "download" else None,
                             clip_range=task.get("clip_range"), subtitle_track=task.get("subtitle_track"),
                             audio_format_id=task.get("audio_format_id"),
                             area=task.get("area"),
                             video_codec=task.get("video_codec"),
                             policy=task.get("policy"),
                             before_publish=hook,
                             **limit_options(task.get("height_limit")))
            elif operation == "download_web_media" and hasattr(worker, "start_web_media"):
                worker.before_publish = hook
                worker.start_web_media(worker_url, directory=task["saveDir"], task_id=task_id)
            elif operation == "download" and hasattr(worker, "start_video"):
                if task.get("skip_existing"):
                    old = product_check.previous(task, self.tasks.values(),
                                                 single_source=bool(channels.code(task["url"])))
                    if old and old.get("media"):
                        done(dict(kind="result", path=old["filePath"], skipped=True, media=old.get("media")))
                        return
                share_id = channels.code(task["url"])
                source = self.channel_sources.get(share_id) if share_id else None
                if task.get("site_video"):
                    source = self.site_sources.get(task_id)
                    if not source:
                        done({"kind": "error", "text": site_media.EXPIRED})
                        return
                if share_id and not source:
                    done({"kind": "error", "text": channels.LOGIN})
                    return
                try:
                    output_plan.check_space(task["saveDir"], task.get("expected_size"))
                except OSError as error:
                    done({"kind": "error", "text": str(error) if error.errno is None else "无法检查保存目录空间。"})
                    return
                # No matching verified record. A name collision alone must not
                # attach the new media's verification to an old file.
                worker.before_publish = hook
                worker.start_video(worker_url, directory=task["saveDir"],
                                   **({"channel_source": source} if source else {}),
                                   **({"policy": task["policy"]} if task.get("policy") else {}),
                                   **({"video_codec": task["video_codec"]} if task.get("video_codec") else {}),
                                   **({"output_stem": task["output_stem"]} if task.get("output_stem") else {}),
                                   height=task.get("height"), task_id=task_id,
                                   **limit_options(task.get("height_limit")))
            elif task.get("height_limit") is not None:
                done({"kind": "error", "text": "当前下载引擎不支持画质上限。"})
                return
            elif operation == "record_live":
                worker.before_publish = hook
                worker.start(operation, worker_url, directory=task["saveDir"],
                             height=task.get("height"), live_seconds=task["live_seconds"])
            elif operation == "download_audio" or operation == "download_original_audio":
                worker.before_publish = hook
                worker.start(operation, worker_url, directory=task["saveDir"],
                             height=task.get("height"),
                             **({"audio_format_id": task["audio_format_id"]}
                                if task.get("audio_format_id") else {}))
            elif operation == "download_clip":
                # The interval and clarity live on the task record, so pause,
                # retry and a restart all resume the same cut.
                worker.before_publish = hook
                worker.start(operation, worker_url, directory=task["saveDir"],
                                  height=task.get("height"), clip_range=task["clip_range"])
            elif operation == "download_danmaku" and task.get("area"):
                worker.before_publish = hook
                worker.start(operation, worker_url, directory=task["saveDir"], area=task["area"])
            elif operation == "download_subtitle":
                options = {}
                if task.get("embed"):
                    parent = self.tasks.get(task["parent_id"], {})
                    source = parent.get("filePath")
                    if (parent.get("status") != "completed" or not parent.get("verified")
                            or parent.get("url") != task["url"] or not parent.get("fileStamp")
                            or product_check.fingerprint(source) != parent["fileStamp"]
                            or Path(source).parent != Path(task["saveDir"])):
                        done(dict(kind="error", text="原视频未完成校验或文件已变动，请先确认原视频再重试字幕。"))
                        return
                    options["embed_source"] = Path(source).name
                worker.before_publish = hook
                worker.start(operation, worker_url, directory=task["saveDir"],
                             height=task.get("height"), subtitle_track=task["subtitle_track"], **options)
            elif context is not None:
                worker.before_publish = hook
                worker.start(operation, worker_url, directory=task["saveDir"],
                                  height=task.get("height"), context_url=context)
            else:
                worker.before_publish = hook
                worker.start(operation, worker_url, directory=task["saveDir"],
                                  height=task.get("height"))
        except OSError:
            done({"kind": "error", "text": "无法写入保存目录，请检查目录和可用空间。"})
        except (ValueError, RuntimeError):
            done({"kind": "error", "text": "任务启动失败，请检查保存路径及下载参数。"})

    def progress(self, phase, percent, task_id=None):
        task_id = task_id or self.current
        if task_id in self.active:
            task = self.tasks[task_id]
            if task["status"] == "running":
                if (task.get("operation", "download") == "download"
                        and getattr(self.active[task_id][0], "dash_ready", False)):
                    task["dashReady"] = True
                task.update(phase=phase, percent=percent)
                transfer = getattr(self.active[task_id][0], "transfer", None)
                # Live measurements belong to the view, never the disk snapshot.
                transport = getattr(self.active[task_id][0], "transport", "")
                self.changed.emit(self._signal_task(dict(task, transfer=transfer or {}, transport=transport)
                                  if transfer or transport else task))

    def finished(self, outcome, task_id=None):
        task_id = task_id or self.current
        if task_id not in self.active:
            return
        worker, progress, done = self.active.pop(task_id)
        if task_id in self._rates:
            worker.rate_word = None
            self._rates.pop(task_id).close()
            self._redistribute()
        worker.progress.disconnect(progress)
        worker.completed.disconnect(done)
        worker.before_publish = None
        if hasattr(worker, "stage_binding"):
            worker.stage_binding = None
        task = self.tasks[task_id]
        paused = task_id in self.pausing or (self.closing and task["status"] != "cancelling")
        self.pausing.discard(task_id)
        kind = outcome["kind"]
        if task["status"] == "cancelling" and kind == "error" and not outcome.get("preserve_stage"):
            kind = "cancelled"
        task = dict(task, phase="", percent=0)
        task.pop("cancelRequested", None)
        if outcome.get("preserve_stage"):
            # A pre-publish record failed to save.  No file was published;
            # keep the persistent stage binding and the staged product for a
            # later reconciled publish (or manual review).
            task.update(status="paused", error=PUBLISH_RECORD_ERROR, stageHold=True)
        elif kind == "result" and outcome.get("partial") and task.get("operation") == "record_live":
            task.update(status="failed", partialPath=outcome["path"],
                        partialStamp=queue_publish.file_identity(outcome["path"]),
                        error=f"录制中断，已保留片段 {outcome['path']}。重试将从当前直播开始。")
        elif kind == "result":
            task.update(status="completed", percent=100, filePath=outcome["path"])
            task["fileStamp"] = product_check.fingerprint(outcome["path"])
            if outcome.get("skipped"):
                task.update(phase="已跳过相同的已验证成品", skipped=True)
            if outcome.get("original_audio"):
                audio = outcome["original_audio"]
                task.update(verified=True, original_audio=audio,
                            phase=f"原音轨 · {audio['codec']} · {audio['rate']} Hz · {audio['channels']} 声道")
            if outcome.get("media"):
                media = outcome["media"]
                task.update(verified=True, media=media)
                if not outcome.get("skipped"):
                    task["phase"] = f"已完成 · {media['height']}p · {media['codec']} · {media['fps']} fps"
                    if media.get("dynamic"):
                        task["phase"] += " · " + media["dynamic"]
                    if task.get("height_limit") and media["height"] < task["height_limit"]:
                        task["phase"] += f" · 上限 {task['height_limit']}p，按可用片源和策略选择"
            if task.get("operation", "download") in ("download", "download_web_media"):
                self.clear_checkpoint(task)
        elif kind == "skipped":
            task.update(status="skipped", phase="同名已跳过")
            self.clear_checkpoint(task)
        elif kind == "cancelled":
            task["status"] = "paused" if paused else "cancelled"
            if task["status"] == "paused":
                task["phase"] = self.paused_label(task)
                # The worker retires its stage before emitting cancelled. The
                # resumable prefix lives beside it, not inside that directory.
                # Never forget an inaccessible folder or a pending product.
                binding = task.get("stage")
                folder = queue_publish.save_directory(task)
                if (folder is not None and queue_publish.valid_binding(binding)
                        and not task.get("stageHold") and not task.get("pendingPublish")):
                    try:
                        (folder / binding["name"]).lstat()
                    except FileNotFoundError:
                        task.pop("stage", None)
                    except OSError:
                        pass
            else:
                task.pop("dashReady", None)
                task["checkpointCleanup"] = True
        else:
            task.update(status="failed", error=outcome["text"])
        if outcome.get("cleanup_path"):
            task["error"] = f"{task.get('error', '')} 临时文件夹未能清理：{outcome['cleanup_path']}".strip()
            record = outcome.get("cleanup")
            if stage_cleanup.valid_record(record):
                task["cleanup"] = {"path": record["path"], "token": record["token"],
                                   "dir": record["dir"]}
        if task["status"] in {"completed", "skipped", "cancelled", "failed"} and not outcome.get("preserve_stage"):
            task.pop("stage", None)
            task.pop("stageHold", None)
            task.pop("pendingPublish", None)
            self.pending_publish.pop(task_id, None)
            self.pending_completion.pop(task_id, None)
            self.publish_retries.pop(task_id, None)
        if task["status"] != "paused":
            self.site_sources.pop(task_id, None)
        if kind == "result" and not outcome.get("preserve_stage"):
            # History and any externally visible "completed" state are only
            # emitted after the final atomic task-file commit succeeds.
            self._finish_completed(task_id, task)
        elif not self.commit_task(task):
            self.tasks[task["id"]] = task
            self.changed.emit(self._signal_task(task))
        if task.get("checkpointCleanup") or task.get("oldCheckpoints") or task.get("cleanup"):
            self._retry_cleanup(task_id)
        if not self.active:
            if self.closing:
                self.lock.unlock()
            self.idle.emit()
        self.schedule()

    def retry_failed(self, ids):
        eligible = {tid for tid in ids if (task := self.tasks.get(tid))
                    and not task.get("site_video") and "stage" not in task
                    and "pendingPublish" not in task and tid not in self.pending_completion
                    and not (task.get("operation", "download") == "download" and channels.code(task.get("url")))
                    and failure_help.classify(task)[0] not in failure_help.MANUAL_ERRORS}
        return self._transition_batch(eligible, "failed", "queued")

    def batch_waiting(self, ids, *, resume):
        source, target = ("paused", "queued") if resume else ("queued", "paused")
        return self._transition_batch(ids, source, target)

    def _transition_batch(self, ids, source, target):
        """Persist the waiting part of a batch in one atomic write."""
        if self.closing or not self.writable:
            return set()
        resume = target == "queued"
        previous = {}
        reconcile = []
        for key in ids:
            task = self.tasks.get(key)
            if not isinstance(task, dict) or task["status"] != source:
                continue
            if resume and self._recovery_hold(key, task):
                # Held/pending stages use the single-item recovery decision
                # instead of becoming a new download in bulk.
                reconcile.append(key)
                continue
            # Batch selections can outlive the in-memory link. Keep the task
            # and its error intact until the user provides a usable locator.
            if resume and task.get("authRequired") and key not in self.private_urls:
                continue
            previous[key] = task
        if not previous and not reconcile:
            return set()
        updated = {key: dict(task, status=target, phase="" if resume else self.paused_label(task))
                   for key, task in previous.items()}
        if source == "failed":
            for task in updated.values():
                task.update(percent=0, error="")
        if previous:
            self.tasks.update(updated)
            try:
                self.save()
            except OSError as error:
                self.tasks.update(previous)
                self.report_error(str(error))
                return set()
            if self.error:
                self.report_error("")
            for task in updated.values():
                self.changed.emit(self._signal_task(task))
        recovered = set()
        for key in reconcile:
            self.retry(key)
            if self.tasks.get(key, {}).get("status") != source:
                recovered.add(key)
        if resume and (previous or recovered):
            self.schedule()
        return set(updated) | recovered

    def pause(self, task_id):
        task = self.tasks[task_id]
        if self.closing or not self.writable:
            return
        if task["status"] == "queued":
            self.commit_task(dict(task, status="paused", phase=self.paused_label(task)))
        elif (task["status"] == "running" and task_id in self.active
              and (task.get("operation") == "download_web_media" or task.get("dashReady"))):
            self.pausing.add(task_id)
            task.update(status="cancelling", phase="正在暂停…")
            self.changed.emit(self._signal_task(task))
            self.active[task_id][0].cancel()

    def cancel(self, task_id):
        task = self.tasks[task_id]
        resumable = task.get("operation") == "download_web_media" or task.get("dashReady")
        if task.get("stageHold") or task.get("pendingPublish") or (task.get("stage") and task["status"] != "running"):
            return
        if task["status"] == "queued" or (resumable and task["status"] in {"paused", "failed"}):
            cancelled = dict(task, status="cancelled", phase="", error="")
            cancelled.pop("dashReady", None)
            cancelled["checkpointCleanup"] = True
            if self.commit_task(cancelled):
                self.site_sources.pop(task_id, None)
                self._retry_cleanup(task_id)
        elif task["status"] == "running" and task_id in self.active:
            self.pausing.discard(task_id)
            cancelling = dict(task, status="cancelling", phase="正在取消…")
            if not self.commit_task(cancelling):
                return
            self.active[task_id][0].cancel()

    REMOVABLE_STATUSES = frozenset({"completed", "failed", "cancelled", "paused", "skipped"})

    def remove_completed(self, task_id):
        """Forget one completed row only. Keep history, files and media intact."""
        return isinstance(task_id, str) and self.remove_completed_many([task_id])

    def remove_completed_many(self, task_ids):
        """Persist the whole selection before notifying subscribers."""
        if self.closing or not self.writable:
            return False
        keys = list(dict.fromkeys(task_ids))
        if not keys or any(self.tasks.get(k, {}).get("provider") != "video"
                           or self.tasks[k].get("status") != "completed" or k in self.active for k in keys):
            return False
        if not self._cleanup_before_forget(keys):
            return False
        previous = self.tasks.copy()
        previous_meta = self._meta_keys.copy()
        records = [r for key in keys if (r := self._removal_record(previous[key]))]
        if records:
            old = self._meta_keys.get("removedPartials")
            self._meta_keys["removedPartials"] = (old if isinstance(old, list) else []) + records
        for key in keys:
            del self.tasks[key]
        try:
            self.save()
        except OSError as error:
            self.tasks.clear()
            self.tasks.update(previous)
            self._meta_keys = previous_meta
            self.report_error(str(error))
            return False
        self._drain_removals()
        if self.error:
            self.report_error("")
        for key in keys:
            self.private_urls.pop(key, None)
            self.site_sources.pop(key, None)
            self.pending_publish.pop(key, None)
            self.pending_completion.pop(key, None)
            self.publish_retries.pop(key, None)
            self.removed.emit(key)
        return True

    def _removal_record(self, task):
        """Snapshot only owned partials before the queue transaction."""
        if task.get("status") not in self.REMOVABLE_STATUSES:
            return None
        folder = Path(task.get("saveDir") or "")
        if not folder.is_absolute():
            return None
        old = task.get("oldCheckpoints")
        records = list(old) if isinstance(old, list) else []
        stamps = {p.name: stamp for p in self._checkpoint_paths(task, folder)
                  if (stamp := self._checkpoint_stamp(p)) is not None}
        if stamps:
            records.append(dict(dir=str(folder), files=stamps))
        entry = dict(id=task["id"], operation=task.get("operation", "download"))
        if records:
            entry["oldCheckpoints"] = records
        if entry["operation"] == "record_live" and task.get("partialStamp"):
            entry.update(partialPath=task.get("partialPath"), partialStamp=task["partialStamp"],
                         saveDir=str(folder))
        return entry if len(entry) > 2 else None

    def _drain_removals(self, retries=2):
        # Queue removal and the cleanup intent share the same atomic save.
        # A locked part survives in the journal, never as an untracked download.
        entries = self._meta_keys.get("removedPartials")
        if not isinstance(entries, list) or not entries or self.closing or not self.writable:
            return
        pending = []
        for entry in entries:
            if not isinstance(entry, dict) or not isinstance(entry.get("id"), str):
                continue
            if entry["id"] in self.tasks or entry["id"] in self.active:
                continue
            work = dict(entry)
            self._old_checkpoints(work)
            if work.get("operation") == "record_live" and isinstance(work.get("partialPath"), str):
                path = Path(work["partialPath"])
                stamp = work.get("partialStamp")
                if (path.is_absolute() and str(path.parent) == work.get("saveDir")
                        and path.name.startswith("未完整 ") and path.suffix.lower() == ".mp4"
                        and isinstance(stamp, dict) and stamp.get("ino")
                        and queue_publish.matches_identity(path, stamp)):
                    try:
                        path.unlink(missing_ok=True)
                    except OSError:
                        pending.append(entry)
                        continue
            if work.get("oldCheckpoints"):
                pending.append(dict(entry, oldCheckpoints=work["oldCheckpoints"]))
        if pending != entries:
            if pending:
                self._meta_keys["removedPartials"] = pending
            else:
                self._meta_keys.pop("removedPartials", None)
            try:
                self.save()
            except OSError:
                self._meta_keys["removedPartials"] = entries
                pending = entries
        if pending and retries:
            QTimer.singleShot(1500, self, lambda: self._drain_removals(retries - 1))

    def remove_tasks(self, task_ids):
        """Remove records and discard only identified unfinished downloads."""
        if self.closing or not self.writable:
            return False
        keys = list(dict.fromkeys(k for k in task_ids if isinstance(k, str)))
        if not keys:
            return False
        for key in keys:
            task = self.tasks.get(key)
            if (not task or task.get("provider") != "video"
                    or task.get("status") not in self.REMOVABLE_STATUSES
                    or key in self.active
                    or (task.get("status") != "completed"
                        and ("pendingPublish" in task or key in self.pending_completion))):
                return False
        if not self._cleanup_before_forget(keys):
            return False
        previous = self.tasks.copy()
        previous_meta = self._meta_keys.copy()
        records = [r for key in keys if (r := self._removal_record(previous[key]))]
        if records:
            old = self._meta_keys.get("removedPartials")
            self._meta_keys["removedPartials"] = (old if isinstance(old, list) else []) + records
        for key in keys:
            del self.tasks[key]
        try:
            self.save()
        except OSError as error:
            self.tasks.clear()
            self.tasks.update(previous)
            self._meta_keys = previous_meta
            self.report_error(str(error))
            return False
        self._drain_removals()
        if self.error:
            self.report_error("")
        for key in keys:
            self.private_urls.pop(key, None)
            self.site_sources.pop(key, None)
            self.pending_publish.pop(key, None)
            self.pending_completion.pop(key, None)
            self.publish_retries.pop(key, None)
            self.removed.emit(key)
        return True

    def retry_in_directory(self, task_id, directory):
        """Keep the history binding. Only the chosen directory may be written."""
        import tempfile
        from pathlib import Path
        from .output_plan import preflight

        task = self.tasks.get(task_id)
        if (self.closing or not self.writable or not task or task["status"] != "failed"
                or task_id in self.active or task.get("provider") != "video"
                or "pendingPublish" in task or task_id in self.pending_completion
                or "stage" in task):
            return False
        try:
            folder = Path(directory)
            if not folder.is_absolute():
                return False
            folder = folder.resolve(strict=True)
            if not folder.is_dir():
                return False
            if "output" in task:
                preflight(folder, task["output"], task.get("operation", "download"))
            # ACLs and quota can defeat os.access on Windows. Probe with a
            # unique file we own; never unlink existing files or old checkpoints.
            with tempfile.NamedTemporaryFile(dir=folder, prefix=".link-write-") as probe:
                probe.write(b"1")
                probe.flush()
        except (OSError, ValueError, TypeError, RuntimeError):
            return False

        if not self._cleanup_before_forget([task_id]):
            return False
        task = self.tasks[task_id]
        updated = dict(task, saveDir=str(folder), status="queued", percent=0, phase="", error="")
        previous = Path(task["saveDir"])
        if previous.is_absolute() and previous != folder:
            stamps = {p.name: stamp for p in self._checkpoint_paths(task, previous)
                      if (stamp := self._checkpoint_stamp(p)) is not None}
            if stamps:
                old = task.get("oldCheckpoints")
                updated["oldCheckpoints"] = [*(old if isinstance(old, list) else []),
                                             dict(dir=str(previous), files=stamps)]
        for key in ("dashReady", "filePath", "transfer"):
            updated.pop(key, None)
        if not self.commit_task(updated):
            return False
        self.schedule()
        return True

    def retry(self, task_id):
        task = self.tasks[task_id]
        if self.closing or task["status"] not in {"queued", "failed", "cancelled", "paused"}:
            return
        # User retry is a reconciliation point: a recorded publish is checked
        # before any requeue, so no download is restarted for a published file.
        if "pendingPublish" in task:
            self.recover_publish(task_id)
            return
        if task_id in self.pending_completion or task_id in self.pending_publish:
            # A published product/document is waiting only for its final
            # task-record commit; never re-enter stage recovery for it.
            self._retry_publish_commit(task_id)
            return
        if "stage" in task and queue_publish.valid_binding(task.get("stage")):
            if self.recover_stage(task_id) is None and "stage" in self.tasks.get(task_id, {}):
                return
            task = self.tasks[task_id]
            if task.get("status") == "completed":
                return
        if task.get("stageHold") is True:
            # Held without a verifiable stage binding: keep the hold, never
            # treat it as an ordinary paused task that may re-download.
            return
        if not self._cleanup_before_forget([task_id]):
            return
        task = self.tasks[task_id]
        if task.get("authRequired") and task_id not in self.private_urls:
            self.commit_task(dict(task, error=AUTH_REPASTE_ERROR))
            return
        task = dict(task)
        task.pop("cancelRequested", None)
        if self.commit_task(dict(task, status="queued", percent=0, error="", phase="")):
            self.schedule()

    def shutdown(self):
        self.channel_sources.clear()
        self.site_sources.clear()
        self.private_urls.clear()
        self._prepared_private.clear()
        self.pending_publish.clear()
        self.pending_completion.clear()
        self.publish_retries.clear()
        self.closing = True
        if self.active:
            for worker, _, _ in list(self.active.values()):
                worker.cancel()
        else:
            self.lock.unlock()
