"""Run the video worker without blocking the Qt event loop."""

import itertools
import json
import os
import shutil
import sys
from pathlib import Path

from PySide6.QtCore import QObject, QProcess, QTimer, Signal

from .windows_job import attach_process, close_job
from .media_ranges import MAX_CONNECTIONS
from . import output_plan, stage_cleanup, queue_publish


ROOT = Path(__file__).resolve().parents[1]


class ExistingFile(FileExistsError):
    pass


class PublishDeferred(OSError):
    pass


def _stage_candidate(stage, filename, target, outcome=None, token=None):
    candidate = {
        "name": target.name,
        "stage": str(stage),
        "stageToken": token or "",
        "stageParent": str(stage.parent),
        "source": filename,
        "identity": queue_publish.file_identity(stage / filename),
    }
    if isinstance(outcome, dict):
        if isinstance(outcome.get("media"), dict):
            candidate["media"] = outcome["media"]
        if isinstance(outcome.get("original_audio"), dict):
            candidate["originalAudio"] = outcome["original_audio"]
        if outcome.get("skipped") is True:
            candidate["skipped"] = True
    return candidate


def _before_publish(before_publish, candidate):
    if callable(before_publish) and not before_publish(candidate):
        raise PublishDeferred("pending publish record was not persisted")


def publish_video(stage, filename, output_stem=None, skip_existing=False, *, before_publish=None,
                  stage_token=None, outcome=None):
    if not filename or Path(filename).name != filename:
        raise OSError("Invalid completed filename")
    source = stage / filename
    if not output_plan.valid(output_stem, None, stage.parent):
        raise OSError("Invalid output name")
    base = output_stem or source.stem
    target = stage.parent / (base + source.suffix)
    for number in itertools.count(2):
        _before_publish(before_publish, _stage_candidate(
            stage, filename, target, outcome, stage_token))
        try:
            # On Windows rename fails if the target already exists.
            if os.name == "nt":
                return source.rename(target)
            os.link(source, target)
            return target
        except FileExistsError:
            if skip_existing:
                if target.is_symlink() or not target.is_file() or not target.stat().st_size:
                    raise OSError("Invalid existing file")
                raise ExistingFile(str(target))
            target = stage.parent / f"{base} ({number}){source.suffix}"


def publish_output(stage, filename, spec, operation, *, before_publish=None,
                   stage_token=None, outcome=None):
    """Mirror ``output_plan.publish`` with an optional pre-publish hook."""
    output_plan.validate_output(spec, operation)
    if not isinstance(filename, str) or Path(filename).name != filename or output_plan._BAD.search(filename):
        raise ValueError("下载文件名异常。")
    source = stage / filename
    ext = source.suffix.lower()
    if (ext not in output_plan.EXTENSIONS[operation] or source.is_symlink()
            or not source.is_file() or source.stat().st_size == 0):
        raise ValueError("成品格式异常。")
    for _ in range(10):
        target = output_plan.plan_path(stage.parent, spec["stem"], ext, spec["conflict"])
        if target is None:
            return None
        _before_publish(before_publish, _stage_candidate(
            stage, filename, target, outcome, stage_token))
        try:
            if os.name == "nt":
                source.rename(target)
            else:
                os.link(source, target)
            return target
        except FileExistsError:
            continue
    raise OSError("保存目录持续发生冲突。")


class DownloadJob(QObject):
    progress = Signal(str, object)
    completed = Signal(dict)
    metadata_ready = Signal(dict)
    preview_service = None

    def __init__(self, parent=None):
        super().__init__(parent)
        self.process = QProcess(self)
        self.process.setProgram(str(Path(sys.executable).with_name("python.exe")))
        self.process.setArguments(["-m", "link_downloader.worker"])
        self.process.setWorkingDirectory(str(ROOT))
        self.process.readyReadStandardOutput.connect(self.read_messages)
        self.process.readyReadStandardError.connect(self.process.readAllStandardError)
        self.process.finished.connect(self.process_finished)
        self.process.errorOccurred.connect(self.process_error)
        self.active = False
        self.job_handle = None
        self.stage = None
        self.stage_token = None
        self.stage_parent = None
        self.stage_binding = None
        self.before_publish = None
        self.web_connections = MAX_CONNECTIONS
        self.web_limit_kib = 0
        self.rate_word = None
        self.video_connections = 1
        self.transport = ""

    def start(self, operation, url, *, directory=None, height=None, context_url=None,
              subtitle_track=None, clip_range=None, resume_id=None, height_limit=None, output=None,
              live_seconds=None, output_stem=None, video_codec=None, skip_existing=False,
              embed_source=None, area=None, policy=None, preview=False, channel_source=None,
              audio_format_id=None, before_publish=None):
        if self.active:
            return
        if before_publish is not None:
            self.before_publish = before_publish
        if operation == "inspect" and self.preview_service is not None:
            self.preview_service.start(url)
            return
        self.transfer = {}
        self.last_sample = None
        self.transport = ""
        self.output = output
        self.output_stem = output_stem if operation == "download" else None
        self.skip_existing = operation == "download" and skip_existing
        self.request = {"operation": operation, "url": url}
        gallery_media = operation in {
            "download_douyin_media", "download_kuaishou_media", "download_x_media",
            "download_instagram_media", "download_xiaohongshu_media",
            "download_bilibili_media",
        }
        if operation in {"inspect", "download"} and channel_source:
            self.request["channel_source"] = channel_source
        # Explicit opt-in for the worker's preview metadata/cover pipeline.
        if preview and operation.startswith("inspect"):
            self.request["preview"] = True
        if output is not None:
            self.request["verify_output"] = True
        if operation == "download_subtitle" and embed_source:
            self.request["embed_source"] = embed_source
        if operation == "download_danmaku" and area:
            self.request["area"] = area
        if operation == "download_original_audio" and audio_format_id:
            # Only a numeric whitelist id may travel to the worker; it selects
            # exactly one published audio stream.
            self.request["audio_format_id"] = str(audio_format_id)
        if operation == "record_live":
            self.request["live_seconds"] = live_seconds
        if operation == "download" and policy is not None:
            self.request["policy"] = policy
        if operation == "download" and video_codec is not None:
            self.request["video_codec"] = video_codec
        if operation == "download" and height_limit is not None:
            self.request["height_limit"] = height_limit
        self.dash_ready = False
        if operation == "download_web_media" and resume_id:
            self.request.update(resume_id=resume_id, connections=self.web_connections,
                                limit_kib=self.web_limit_kib)
        elif operation == "download" and resume_id:
            self.request["resume_id"] = resume_id
        if operation in ("download", "download_web_media", "download_audio", "download_original_audio") or gallery_media:
            if self.rate_word:
                self.request["rate_word"] = self.rate_word.name
            if operation in ("download", "download_audio", "download_original_audio"):
                self.request["connections"] = self.video_connections
        if context_url is not None:
            # An in-memory share context travels through the existing worker
            # stdin only; it is never persisted or echoed by this process.
            self.request["context_url"] = context_url
        # Only a subtitle task carries the selected track through stdin; no
        # other operation may leak it into a worker request or a task record.
        if operation == "download_subtitle" and subtitle_track is not None:
            self.request["subtitle_track"] = subtitle_track
        # A clip interval travels through the existing worker stdin only when
        # this operation needs it; every other request keeps its old shape.
        if operation == "download_clip" and clip_range is not None:
            self.request["clip_range"] = clip_range
        if directory is not None:
            folder = Path(directory).resolve(strict=True)
            # The stage carries a per-attempt ownership marker so a leftover
            # folder can only ever be removed by a later cleanup that can
            # prove it is ours.  A queue-driven task preallocates the stage
            # name/token in its running record, so the same folder is located
            # again after a restart without scanning.
            binding = getattr(self, "stage_binding", None)
            if binding is not None:
                self.stage, self.stage_token = stage_cleanup.reserve_stage(
                    folder, binding["name"], binding["token"])
            else:
                self.stage, self.stage_token = stage_cleanup.create_stage(folder)
            self.stage_parent = folder
            self.request.update(stage=str(self.stage), height=height)
        self.buffer = b""
        self.outcome = None
        self.cancelled = False
        self._start_failed = False
        self.active = True
        self.process.start()

    def start_web_media(self, url, *, directory, task_id):
        self.start("download_web_media", url, directory=directory, resume_id=task_id)

    def start_video(self, url, *, directory, height, task_id, height_limit=None, output=None,
                    output_stem=None, video_codec=None, skip_existing=False, policy=None, channel_source=None):
        self.start("download", url, directory=directory, height=height, resume_id=task_id,
                   height_limit=height_limit, output=output, output_stem=output_stem,
                   video_codec=video_codec, skip_existing=skip_existing, policy=policy,
                   channel_source=channel_source)

    def start_share(self, url):
        self.start("expand_share", url)

    def start_parts(self, url):
        """Ask the worker for a Bilibili video's part list.

        Kept as a named entry point so callers (and test doubles) can tell a
        worker that understands the ``inspect_parts`` operation from one that
        only knows the original ``inspect`` request.
        """
        self.start("inspect_parts", url)

    def start_collection(self, url):
        """Ask the worker for a Bilibili collection's submission list.

        Mirrors :meth:`start_parts` for the independent ``inspect_collection``
        operation, which reads only the collection metadata.
        """
        self.start("inspect_collection", url)

    def start_space(self, url):
        """Ask the worker for a Bilibili creator home's upload list.

        Mirrors :meth:`start_collection` for the independent ``inspect_space``
        operation, which reads only the public upload metadata.
        """
        self.start("inspect_space", url)

    def start_favorites(self, url):
        """Ask the worker for a Bilibili favourites folder's submission list.

        Mirrors :meth:`start_collection` for the independent
        ``inspect_favorites`` operation, which reads only the public folder
        metadata.
        """
        self.start("inspect_favorites", url)

    def start_youtube_playlist(self, url):
        """Ask the worker for a public YouTube playlist's video list.

        Mirrors :meth:`start_collection` for the independent
        ``inspect_youtube_playlist`` operation, which reads only the flat
        playlist metadata and never inspects or downloads an entry.
        """
        self.start("inspect_youtube_playlist", url)

    def release_job(self):
        if self.job_handle is not None:
            close_job(self.job_handle)
            self.job_handle = None

    def cancel(self):
        if self.preview_service is not None and self.preview_service.current is not None:
            self.preview_service.current.cancel()
            return
        if self.active and self.process.state() != QProcess.ProcessState.NotRunning:
            self.cancelled = True
            self.process.closeWriteChannel()
            self.release_job()

    def send_request(self, pid):
        if self.cancelled:
            self.process.closeWriteChannel()
            return
        try:
            # A Windows venv launcher may spawn the interpreter as a separate process.
            self.job_handle = attach_process(pid)
        except OSError:
            # The worker never received the request: keep this as a real
            # startup error, never let a later cancel()/finished pair mask it.
            self._start_failed = True
            self.outcome = {"kind": "error", "text": "无法启动可取消的下载任务，请重新启动应用后重试。"}
        else:
            self.process.write(json.dumps(self.request).encode("utf-8"))
        self.process.closeWriteChannel()

    def read_messages(self):
        self.buffer += bytes(self.process.readAllStandardOutput())
        messages = self.buffer.split(b"\n")
        self.buffer = messages.pop()
        for line in messages:
            try:
                message = json.loads(line)
            except (UnicodeDecodeError, json.JSONDecodeError):
                continue
            kind = message.get("kind") if isinstance(message, dict) else None
            if kind == "ready":
                self.send_request(message["pid"])
            elif kind == "progress":
                if not self.cancelled:
                    if message.get("dash_ready") and self.request["operation"] == "download":
                        self.dash_ready = True
                    from .transfer_metrics import metrics
                    if message.get("transport"):
                        self.transport = str(message["transport"])[:90]
                        # A window change is metadata, not a zero-speed sample.
                        # The next regular progress event carries the new label.
                        if not message.get("metrics"):
                            continue
                    elif message["text"].startswith("并发上限 "):
                        self.transport = str(message["text"]).split(" · ")[0]
                    elif message["text"].startswith("分段不可用"):
                        self.transport = "分段不可用，已切换单连接"
                    if message.get("dash_ready") and self.last_sample and not message.get("metrics"):
                        self.progress.emit(*self.last_sample)
                        continue
                    self.transfer = metrics(message.get("metrics"))
                    event = message["text"], message.get("percent")
                    self.last_sample = event if self.transfer else None
                    self.progress.emit(*event)
            elif kind == "metadata" and not self.cancelled:
                self.metadata_ready.emit(message)
            elif kind in {"result", "error"}:
                self.outcome = message

    def process_error(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            self.finish({"kind": "error", "text": "无法启动下载引擎，请先运行 setup.ps1。"})

    def process_finished(self, exit_code, exit_status):
        self.read_messages()
        self.release_job()
        outcome = self.outcome
        start_failed = getattr(self, "_start_failed", False)
        if start_failed and outcome is not None:
            pass  # A startup failure is never reported as a successful cancel.
        elif self.cancelled:
            outcome = {"kind": "cancelled"}
        elif exit_code or exit_status != QProcess.ExitStatus.NormalExit or outcome is None:
            outcome = {"kind": "error", "text": "下载引擎意外退出，请重试。"}
        elif outcome["kind"] == "result" and self.stage is not None:
            try:
                if getattr(self, "output", None) is None:
                    outcome["path"] = str(publish_video(
                        self.stage, outcome["filename"],
                        getattr(self, "output_stem", None),
                        getattr(self, "skip_existing", False),
                        before_publish=getattr(self, "before_publish", None),
                        stage_token=self.stage_token, outcome=outcome))
                else:
                    target = publish_output(
                        self.stage, outcome.get("filename"), self.output, self.request["operation"],
                        before_publish=getattr(self, "before_publish", None),
                        stage_token=self.stage_token, outcome=outcome)
                    if target is None:
                        outcome = {"kind": "skipped"}
                    else:
                        outcome["path"] = str(target)
            except ExistingFile as existing:
                outcome = dict(outcome, path=str(existing), skipped=True)
            except PublishDeferred:
                outcome = {"kind": "error", "text": "无法写入待发布记录，已保留暂存成品，请重试。",
                           "preserve_stage": True}
            except (OSError, ValueError):
                outcome = {"kind": "error", "text": "无法保存视频文件，请检查保存目录和可用空间。"}
        self.finish(outcome)

    def finish(self, outcome, retries=8):
        if self.stage is not None and outcome.get("preserve_stage"):
            # The pre-publish record could not be saved: keep the staged
            # product and ownership marker for a later reconciled publish.
            self.stage = None
            self.stage_token = None
            self.stage_parent = None
            self.before_publish = None
            self.request = None
            self.active = False
            self.completed.emit(outcome)
            return
        if self.stage is not None:
            if self.stage_token is None:
                # A stage assigned directly (older callers and fixtures) has
                # no marker; keep the original single-folder removal.
                try:
                    shutil.rmtree(self.stage)
                except FileNotFoundError:
                    if self.stage.exists():
                        outcome["cleanup_path"] = str(self.stage)
                except OSError:
                    if retries:
                        QTimer.singleShot(125, self, lambda: self.finish(outcome, retries - 1))
                        return
                    outcome["cleanup_path"] = str(self.stage)
            else:
                try:
                    stage_cleanup.remove_stage(self.stage, self.stage_token,
                                               parent=self.stage_parent)
                except stage_cleanup.CleanupRefused:
                    if retries:
                        QTimer.singleShot(125, self, lambda: self.finish(outcome, retries - 1))
                        return
                    outcome["cleanup_path"] = str(self.stage)
                    outcome["cleanup"] = {"path": str(self.stage), "token": self.stage_token,
                                          "dir": str(self.stage_parent)}
                except OSError:
                    if retries:
                        QTimer.singleShot(125, self, lambda: self.finish(outcome, retries - 1))
                        return
                    outcome["cleanup_path"] = str(self.stage)
                    outcome["cleanup"] = {"path": str(self.stage), "token": self.stage_token,
                                          "dir": str(self.stage_parent)}
        self.stage = None
        self.stage_token = None
        self.stage_parent = None
        self.request = None
        self.active = False
        self.completed.emit(outcome)
