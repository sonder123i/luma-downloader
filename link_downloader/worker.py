"""Resolve or download one video and send newline-delimited JSON to the UI."""

import copy
import json
import os
import re
import shutil
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

from yt_dlp import YoutubeDL
from yt_dlp.utils import DownloadError

from . import live_capture, douyin_series, product_check, danmaku_ass, source_choice, native_audio, url_guard, platform_errors
from . import (
    bilibili,
    bilibili_collection,
    bilibili_favorites,
    bilibili_login,
    bilibili_space,
    channels,
    site_media,
    clip_download,
    dash_resume,
    cover_download,
    danmaku_download,
    domestic_short_links,
    douyin_gallery,
    http_resume,
    native_ranges,
    bandwidth,
    instagram_gallery,
    kuaishou_gallery,
    public_network,
    reparse_guard,
    subtitle_download,
    web_media,
    x_gallery,
    xiaohongshu_gallery,
    youtube_login,
    youtube_playlist,
)


ENGINE_DIR = Path(__file__).resolve().parents[1] / ".tools" / "bin"
VIDEO_EXTENSIONS = {"3gp", "avi", "flv", "m4v", "mkv", "mov", "mp4", "mpeg", "mpg", "ogv", "ts", "webm", "wmv"}


class UserError(Exception):
    """A message that can be displayed without exposing the source URL."""


_BILI_VIP_QUALITIES = frozenset({127, 126, 125, 120, 116, 112})
_BILI_LOGIN_QUALITIES = frozenset({80, 74, 64})


def _bili_locked_qualities(play_info, parsed=None):
    """Whitelisted list of tiers the account may not unlock yet.

    Only the fixed fields of the site's ``support_formats`` rows cross this
    boundary: the tier name, the site's own description and the entitlement
    flags (or, when B站 omits those booleans on ``wbi/playurl``, a quality-id
    fallback for formats absent from ``parsed``).  No URL, signature, cookie
    or id ever leaves here.
    """
    if not isinstance(play_info, dict):
        return []
    rows = play_info.get("support_formats")
    if not isinstance(rows, (list, tuple)):
        return []
    locked = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        quality = row.get("quality")
        if type(quality) is not int:
            continue
        label = row.get("new_description") or row.get("display_desc") or ""
        if not isinstance(label, str) or not label.strip():
            continue
        has_flags = "need_vip" in row or "need_login" in row
        if has_flags:
            need_vip = bool(row.get("need_vip"))
            need_login = bool(row.get("need_login"))
            if not need_vip and not need_login:
                continue
            reason = "需要大会员账号" if need_vip else "登录后可用"
        else:
            if parsed is None or quality in parsed:
                continue
            superscript = row.get("superscript")
            if (isinstance(superscript, str) and "大会员" in superscript) or quality in _BILI_VIP_QUALITIES:
                reason = "需要大会员账号"
            elif quality in _BILI_LOGIN_QUALITIES:
                reason = "登录后可用"
            else:
                reason = "需要大会员或登录后可用"
        locked.append({"quality": quality, "label": label.strip(), "reason": reason})
    return locked


class SingleVideoDL(YoutubeDL):
    dash_task = None
    _file_state = None
    _fragment_transfer = False
    range_connections = 1
    pacer = None
    refresh_page = ""
    _renewed = False
    _media_read = False
    _bili_locked = ()

    def __init__(self, params=None, *args, **kwargs):
        super().__init__(params, *args, **kwargs)
        self._bili_locked = []
        try:
            self._request_director = public_network.build_director(self)
        except ImportError:
            # Offline fixtures replace yt-dlp with a synthetic package that
            # has no networking layer. They never issue a real request.
            pass

    def get_info_extractor(self, ie_key):
        """Wrap the site's extractor so locked tiers can be reported.

        Only the site's own ``support_formats`` rows are read, and only the
        fixed tier name plus the entitlement flags are kept.  Everything else
        (URLs, signatures, cookies) stays inside the locked extractor.
        """
        extractor = super().get_info_extractor(ie_key)
        if ie_key != "BiliBili":
            return extractor
        original = getattr(extractor, "extract_formats", None)
        if not callable(original) or getattr(original, "_luma_locked", False):
            return extractor

        def extract_formats(play_info, _original=original):
            formats = _original(play_info)
            try:
                parsed = {
                    fmt.get("quality") for fmt in formats or []
                    if isinstance(fmt, dict) and type(fmt.get("quality")) is int
                }
                self._bili_locked = [
                    row for row in _bili_locked_qualities(play_info, parsed)
                    if row["quality"] not in parsed
                ]
            except Exception:  # noqa: BLE001 - a missing lock list is not an error
                self._bili_locked = []
            try:
                backups = {}
                dash = play_info.get("dash") if isinstance(play_info, dict) else None
                if isinstance(dash, dict):
                    streams = list(dash.get("video") or []) + list(dash.get("audio") or [])
                    dolby = dash.get("dolby")
                    if isinstance(dolby, dict):
                        streams.extend(dolby.get("audio") or [])
                    flac = dash.get("flac")
                    if isinstance(flac, dict) and isinstance(flac.get("audio"), dict):
                        streams.append(flac["audio"])
                    for s in streams:
                        if isinstance(s, dict):
                            b = s.get("baseUrl") or s.get("base_url") or s.get("url")
                            if b:
                                backups[b] = list(s.get("backupUrl") or s.get("backup_url") or [])
                for d in (play_info.get("durl") if isinstance(play_info, dict) else None) or []:
                    if isinstance(d, dict) and d.get("url"):
                        backups[d["url"]] = list(d.get("backup_url") or [])
                for fmt in formats or []:
                    if isinstance(fmt, dict) and fmt.get("url") in backups and not fmt.get("fragments"):
                        cands = _bili_url_candidates(fmt["url"], backups[fmt["url"]])
                        if cands and self.params.get("luma_rank_mirrors") and len(cands) > 1:
                            from . import fastdl_rank
                            cands = fastdl_rank.rank_urls(
                                cands,
                                headers=dict(fmt.get("http_headers") or {}),
                                timeout=2.0,
                                probe_bytes=256 * 1024,
                            )
                        if cands:
                            if cands[0] != fmt["url"]:
                                fmt["url"] = cands[0]
                            if len(cands) > 1:
                                fmt["url_candidates"] = cands
            except Exception:  # noqa: BLE001 - keep original formats if mirror sorting fails
                pass
            return formats

        extract_formats._luma_locked = True
        extractor.extract_formats = extract_formats
        return extractor

    def _window(self, count, reason):
        self.connection_label = f"{count} 路上限 · {reason}" if count > 1 else reason
        send("progress", text=self.connection_label, transport=self.connection_label)

    def extract_info(self, url, download=True, *args, **kwargs):
        short = domestic_short_links.short_ref(url)
        if short and short.platform == "douyin" and not args and not kwargs:
            resolved = domestic_short_links.resolve(short)
            if resolved.media_type == "video":
                url = resolved.canonical_url
        ks = kuaishou_gallery.gallery_ref(url)
        if ks and not args and not kwargs:
            try:
                share = site_media.kuaishou_video(ks)
            except web_media.RequestLimited:
                raise
            except (kuaishou_gallery.KuaishouError, web_media.WebMediaError):
                share = None
            if share:
                return self.process_ie_result(share, download=download)
        canonical = domestic_short_links.douyin_video_url(url)
        if canonical and not args and not kwargs:
            try:
                share = douyin_gallery.public_video(canonical)
            except web_media.RequestLimited:
                raise
            except (douyin_gallery.GalleryError, web_media.WebMediaError) as error:
                if str(error) in (douyin_gallery.PAGE_ACCESS, douyin_gallery.ID_MISMATCH) or "已移除" in str(error):
                    raise
                share = None
            if share:
                return self.process_ie_result(share, download=download)
            try:
                return super().extract_info(url, download)
            except DownloadError as error:
                if not download and download_diagnostic(error, "inspect")[0] == "unknown":
                    raise UserError("抖音未返回可用的公开视频，请核对作品或使用网页辅助。") from error
                raise
        return super().extract_info(url, download, *args, **kwargs)

    def urlopen(self, request):
        from yt_dlp.networking.exceptions import HTTPError
        if self._file_state is not None:
            try:
                return native_ranges.open_media(self._file_state, request, super().urlopen,
                    self.range_connections, self._window, self.pacer)
            except HTTPError as error:
                if native_ranges.should_wait(error):
                    error.close()
                    raise native_ranges.ServerBusy from None
                if (self.refresh_page and not self._renewed and request.url != self.refresh_page
                        and native_ranges.expired(request.url, error.status)):
                    error.close()
                    raise native_ranges.ExpiredMedia from None
                raise
        try:
            response = super().urlopen(request)
            if self.pacer and self._media_read:
                return bandwidth.PacedResponse(response, self.pacer)
            return response
        except HTTPError as error:
            # Native fragment retries use the status only. Release the failed
            # response before retrying, without changing extractor error bodies.
            if self._fragment_transfer:
                error.close()
            raise

    def _hls_info(self, info):
        from yt_dlp.downloader import get_suitable_downloader
        from yt_dlp.downloader.hls import HlsFD
        from yt_dlp.networking import Request
        if get_suitable_downloader(info, self.params) is not HlsFD:
            return None
        if info.get("hls_media_playlist_data"):
            return info
        copy_info = self._copy_infodict(info)
        if copy_info.get("http_headers") is None:
            copy_info["http_headers"] = self._calc_headers(copy_info)
        # The fingerprint and the native reader must use the same response,
        # including the final URL used to resolve relative segment names.
        from yt_dlp.networking.exceptions import HTTPError
        try:
            with self.urlopen(Request(copy_info["url"], headers=copy_info["http_headers"])) as response:
                data = response.read().decode("utf-8", "ignore")
                copy_info.update(url=response.url, hls_media_playlist_data=data)
        except HTTPError as error:
            error.close()
            raise
        return copy_info

    def _http_file(self, name, info):
        for attempt in range(2):
            state = http_resume.FileState(self.dash_task[0], name, info)
            state.fallback = False
            raw_cands = [u for u in (info.get("url_candidates") or ()) if isinstance(u, str) and u.startswith("https://")]
            if not raw_cands and isinstance(info.get("url"), str) and info["url"].startswith("https://"):
                raw_cands = _bili_url_candidates(info["url"], []) if str(info.get("extractor_key") or "").lower() == "bilibili" else [info["url"]]
            state.candidates = tuple(dict.fromkeys([info.get("url"), *raw_cands])) if raw_cands else ()
            state.restore()
            if state.point.offset and state.extractor.lower() == "bilibili":
                from .media_resume import fingerprint
                # Prefer the original verified endpoint on resume.
                for candidate in state.candidates:
                    if (isinstance(candidate, str) and candidate.startswith("https://")
                            and fingerprint(http_resume.resource(candidate, state.extractor)) == state.point.target):
                        info = dict(info, url=candidate)
                        break
            # Select a single primary before establishing the representation.
            # Never change the source of a restored prefix, or probe under a cap.
            if (not state.point.offset and not attempt and self.range_connections > 1
                    and len(state.candidates) > 1 and state.extractor.lower() == "bilibili"
                    and not (self.pacer and self.pacer.word.read())):
                from yt_dlp.networking import Request
                origin = http_resume.resource(info["url"], state.extractor)
                urls = [u for u in state.candidates if isinstance(u, str)
                        and http_resume.resource(u, state.extractor) == origin]
                if len(urls) > 1:
                    ranked = native_ranges.rank_candidate_urls(
                        urls, Request(info["url"], headers=dict(info.get("http_headers") or {})),
                        super().urlopen, probe_bytes=512 * 1024, timeout=2.5, strict=True)
                    if ranked:
                        info = dict(info, url=ranked[0])
                        state.candidates = tuple(ranked[:4])
                        state._candidates_ranked = True
            if state.point.offset:
                send("progress", text="本地断点已校验，正在核对远端文件…", dash_ready=True)

            def observe(event):
                if state.observe(event):
                    send("progress", text="已保存视频文件断点", dash_ready=True)

            self._file_state = state
            self.add_progress_hook(observe)
            try:
                return super().dl(name, info)
            except native_ranges.ServerBusy:
                raise UserError("站点要求降低请求频率，请稍后重试或调低视频连接上限。") from None
            except http_resume.ChangedSource:
                if attempt:
                    raise UserError("下载源持续变化，已停止拼接，请重新解析。") from None
                state.part.unlink(missing_ok=True)
                state.point.clear()
                send("progress", text="远端文件或续传条件已变化，正在从头下载…")
            finally:
                if getattr(state, "reader", None):
                    state.reader.close()
                self._file_state = None
                self._progress_hooks.remove(observe)

    def dl(self, name, info, subtitle=False, test=False):
        self._media_read = not subtitle and not test
        try:
            return self._download_stream(name, info, subtitle, test)
        finally:
            self._media_read = False

    def _download_stream(self, name, info, subtitle=False, test=False):
        if (not self.dash_task or subtitle or test or not name or name == "-"
                or Path(name).resolve().parent != self.dash_task[1]):
            return super().dl(name, info, subtitle, test)
        if (http_resume.eligible(info, self.params) and not Path(str(name) + ".part").exists()
                and not Path(name).exists()):
            try:
                return self._http_file(name, info)
            except native_ranges.ExpiredMedia:
                self._renewed = True
                send("progress", text="播放地址已过期，正在从原作品重新读取…")
                fresh = self.extract_info(self.refresh_page, download=False)
                try:
                    stream_id = info.get("format_id")
                    reparse_guard.verify_reparse_identity(
                        info, fresh, stream_ids=(stream_id,) if stream_id else ())
                except reparse_guard.ReparseMismatchError as error:
                    raise UserError(str(error)) from None
                new_info = native_ranges.replacement(info, fresh)
                if not new_info or not http_resume.eligible(new_info, self.params):
                    raise UserError("播放地址已过期，原作品或画质已变化，请重新解析。") from None
                Path(str(name) + ".part").unlink(missing_ok=True)
                return self._http_file(name, new_info)
        if info.get("protocol") in ("http_dash_segments", "m3u8_native"):
            self._window(self.params.get("concurrent_fragment_downloads", 1), "原生分段下载")
        if dash_resume.hls_candidate(info):
            prepared = self._hls_info(info)
            if prepared is None:
                return super().dl(name, info, subtitle, test)
            info = prepared
        signature = dash_resume.manifest(info)
        if not signature:
            return super().dl(name, info, subtitle, test)
        state = dash_resume.DashState(self.dash_task[0], name, info, signature)
        state.restore()
        if state.done:
            send("progress", text=f"从第 {state.done + 1} 个分片继续…", dash_ready=True)

        def observe(event):
            previous = state.done
            state.observe(event)
            if not previous and state.done:
                send("progress", text="已保存视频分片断点", dash_ready=True)

        self.add_progress_hook(observe)
        self._fragment_transfer = True
        try:
            return super().dl(name, info, subtitle, test)
        finally:
            self._fragment_transfer = False
            self._progress_hooks.remove(observe)

    def process_ie_result(self, ie_result, download=True, extra_info=None):
        if ie_result.get("_type") in {"playlist", "multi_video", "compat_list"}:
            raise UserError("这个链接包含多个视频，请粘贴其中一条视频的链接。")
        if ie_result.get("duration"):
            self.source_seconds = source_choice.number(ie_result["duration"])
        return super().process_ie_result(ie_result, download, extra_info)


_BILI_PCDN_RE = re.compile(r"(?:^|\.)(?:mcdn\.bilivideo\.cn|szbdyd\.com|pcdn\.|bilivideo\.net)$|\bxy\d+x\d+x\d+x\d+", re.I)
_BILI_MIRRORS = (
    "upos-sz-mirrorali.bilivideo.com",
    "upos-sz-mirrorhw.bilivideo.com",
    "upos-sz-mirrorcos.bilivideo.com",
)
_PROXY_HOST_RE = re.compile(
    r"(?:^|\.)(?:youtube\.com|youtu\.be|youtube-nocookie\.com|googlevideo\.com|google\.com|"
    r"x\.com|twitter\.com|twimg\.com|tiktok\.com|tiktokv\.com|instagram\.com|facebook\.com|"
    r"fb\.watch|threads\.net|reddit\.com|redd\.it|vimeo\.com|twitch\.tv|dailymotion\.com|"
    r"soundcloud\.com|pixiv\.net|nicovideo\.jp|bilibili\.tv|t\.me|telegram\.org|telegram\.me|"
    r"mega\.nz|mega\.io|mypikpak\.com|bsky\.app|tumblr\.com|pinterest\.com)$",
    re.I,
)
_X_HOST_RE = re.compile(r"(?:^|\.)(?:x\.com|twitter\.com)$", re.I)
NEED_PROXY = (
    "网络连接失败：该站点通常需要开启代理/VPN 才能访问，请确认代理可用后重试。"
)
X_SENSITIVE = (
    "该推文可能需要登录 X 并开启「显示可能含有敏感内容的媒体」后才能访问。"
)


def _is_bili_pcdn(url):
    p = urlsplit(str(url or ""))
    return bool(_BILI_PCDN_RE.search(p.hostname or "")) or p.port not in (None, 80, 443)


def _bili_url_candidates(base, backups):
    urls = [u for u in [base, *(backups or [])] if isinstance(u, str) and u]
    official = [u for u in urls if not _is_bili_pcdn(u)]
    pcdn = [u for u in urls if _is_bili_pcdn(u)]
    src = next((u for u in urls if urlsplit(u).path.startswith("/upgcxcode/")), None)
    mirrors = []
    if src:
        parts = urlsplit(src)
        mirrors = [parts._replace(scheme="https", netloc=h).geturl() for h in _BILI_MIRRORS]
    return list(dict.fromkeys(official + mirrors + pcdn))


def _request_host(request):
    if not isinstance(request, dict):
        return ""
    try:
        return (urlsplit(str(request.get("url") or "")).hostname or "").lower()
    except ValueError:
        return ""


_ALREADY_RE = re.compile(r"\[download\] (.+) has already been downloaded")
_FRAG_FILE_RE = re.compile(r"\.part-Frag\d+ has already been downloaded")
_RETRY_RE = re.compile(r"Retrying(?: fragments?(?: \d+)?)? \((\d+)/(\d+)\)")
_FILE_ACCESS_WAITS = (0.3, 0.7, 1.5, 3.0, 5.0)


def _retry_sleep(n):
    """Exponential backoff capped at 10s so sleep/wake recovers without blocking pause."""
    return min(10, 2 ** max(0, int(n)))


def _file_access_sleep(n):
    """Backoff for Windows Defender / indexer / thumbnail WinError 32 rename locks."""
    idx = max(0, min(int(n), len(_FILE_ACCESS_WAITS) - 1))
    return _FILE_ACCESS_WAITS[idx]


class QuietLogger:
    """Keep raw extractor output and signed URLs out of the UI protocol."""

    def __init__(self, stream_ids=(), on_retry=None):
        self.on_retry = on_retry
        self.already_downloaded = False
        self.fragment_resumes = 0
        ids = sorted({str(x) for x in stream_ids if x}, key=len, reverse=True)
        self._stream_re = re.compile(r"\.f(?:%s)\.\w+$" % "|".join(map(re.escape, ids))) if ids else None

    def debug(self, message):
        if not isinstance(message, str):
            return
        if "has already been downloaded" in message:
            if _FRAG_FILE_RE.search(message):
                self.fragment_resumes += 1
                return
            match = _ALREADY_RE.search(message)
            if match and self._stream_re and self._stream_re.search(match.group(1).strip()):
                return
            self.already_downloaded = True
        if self.on_retry and "Retrying" in message:
            found = _RETRY_RE.search(message)
            if found:
                self.on_retry(int(found.group(1)), int(found.group(2)))

    warning = error = debug


class YouTubePlaylistLogger(QuietLogger):
    def __init__(self):
        self.pagination_loop = False

    def debug(self, message):
        if "Detected YouTube feed looping - assuming end of feed." in message:
            self.pagination_loop = True


def send(kind, **fields):
    print(json.dumps({"kind": kind, **fields}), flush=True)


def is_video(fmt):
    if fmt.get("has_drm") or fmt.get("vcodec") == "none":
        return False
    return bool(fmt.get("vcodec") or fmt.get("height") or fmt.get("ext") in VIDEO_EXTENSIONS)


def check_engines():
    if any(not (ENGINE_DIR / name).is_file() for name in ("deno.exe", "ffmpeg.exe", "ffprobe.exe")):
        raise UserError("缺少 Deno、FFmpeg 或 FFprobe。请先运行 setup.ps1 初始化环境。")


def _audio_format_selector(format_id):
    """Build the yt-dlp selector for one explicitly chosen audio stream.

    ``None`` means the request did not name a stream, so the ordinary
    ``bestaudio/best`` choice stays.  An invalid value raises ``ValueError``,
    so an arbitrary selector can never reach the extractor.
    """
    if format_id is None:
        return None
    if not isinstance(format_id, str) or not re.fullmatch(r"[0-9]{1,12}", format_id):
        raise ValueError("invalid audio format id")
    return f'ba[format_id="{format_id}"]/bestaudio/best'


def check_url(url):
    try:
        url_guard.check_url(url)
    except public_network.BlockedAddress as error:
        raise UserError(str(error)) from None


def discard_stage(stage):
    """Remove every partial file a failed clip attempt left in its stage."""
    stage = Path(stage)
    try:
        entries = list(stage.iterdir())
    except OSError:
        return
    for path in entries:
        try:
            if path.is_dir():
                shutil.rmtree(path, ignore_errors=True)
            else:
                path.unlink()
        except OSError:
            pass


def progress_reporter():
    last_update = 0.0
    last_stream = None
    first_byte = 0
    samples = []

    def report(data):
        nonlocal last_update, last_stream, first_byte
        if data["status"] == "finished":
            send("progress", text="正在处理文件…")
        elif data["status"] == "downloading":
            stream = data.get("filename")
            now = time.monotonic()
            count = data.get("downloaded_bytes")
            count = count if type(count) in (float, int) else 0
            if stream != last_stream or (samples and count < samples[-1][1]):
                samples.clear()
                last_stream, first_byte, last_update = stream, count, 0.
            # The first 1 KiB read can include the time to fetch an entire
            # range. Let the writer catch up before projecting a finish time.
            size, elapsed = data.get("total_bytes"), data.get("elapsed")
            if (not last_update and type(size) in (float, int) and size >= 8 * 1048576
                    and count - first_byte < 1048576 and type(elapsed) in (float, int) and 0 <= elapsed < 1):
                return
            if last_update and now - last_update < 0.15:
                return
            last_update = now
            from .transfer_metrics import metrics
            stats = metrics(data)
            total = stats.get("total_bytes", stats.get("total_bytes_estimate"))
            done = stats.get("downloaded_bytes")
            if done is not None:
                samples.append((now, done))
                while len(samples) > 2 and samples[1][0] <= now - 4:
                    samples.pop(0)
                elapsed = now - samples[0][0]
                if elapsed >= 1:
                    speed = (done - samples[0][1]) / elapsed
                    stats["speed"] = speed
                    stats.pop("eta", None)
                    if total and speed and total > done:
                        stats["eta"] = int((total - done) / speed + .999)
            percent = int(min(99, done * 100 / total)) if total and done is not None else None
            info = data.get("info_dict", {})
            text = "正在下载音频…" if info.get("vcodec") == "none" else "正在下载视频…"
            send("progress", text=text, percent=percent, metrics=stats)

    return report


def _platform_diagnostic(text):
    if any(word in text for word in ("需要登录", "登录后才能", "请先登录", "未登录")):
        return "login_required"
    if any(word in text for word in ("访问受限", "无权访问")):
        return "access_denied"
    if any(word in text for word in ("安全验证", "完成验证", "验证码", "风控")):
        return "verify"
    if any(word in text for word in ("限流", "请求过于频繁", "暂时限制")):
        return "rate_limit"
    if any(word in text for word in ("已删除", "不存在", "已移除")):
        return "removed"
    return None


def download_diagnostic(error, operation, request=None):
    message = str(error).lower()
    if operation == "download_clip":
        return "clip", clip_download.clip_error(error)
    if operation in {"inspect", "download"}:
        if "drm protected" in message or "drm-protected" in message:
            return "drm", "该视频受 DRM 保护，无法下载。"
        if "not a bot" in message:
            return "verify", "YouTube 暂时拦截了当前网络（多半是代理/VPN 节点被风控），请换节点或登录后重试。"
        if "rate-limited by youtube" in message or "captcha challenge before playback" in message:
            return "rate_limit", "YouTube 暂时限制了当前请求或要求验证，请稍后或换节点重试。"
        if any(word in message for word in ("http error 412", "captcha", "risk control", "风控", "验证码")):
            return "verify", "站点要求安全验证，请在官网核对后重试。"
        if any(word in message for word in ("http error 429", "too many requests", "retry-after", "请求过于频繁")):
            return "rate_limit", "站点暂时限制了请求，请稍后再试。"
        if any(word in message for word in ("winerror 32", "being used by another process", "另一个程序正在使用此文件")):
            return "file_locked", "文件被其他程序占用（可能是杀毒软件或播放器正在使用），稍等后重试。"
        if any(word in message for word in ("no space left", "disk is full", "disk full", "winerror 112", "winerror 39", "errno 28")):
            return "disk_full", "磁盘空间不足，请清理空间后重试。"
        if any(word in message for word in ("winerror 5", "errno 13", "permission denied")):
            return "permission", "没有写入保存目录的权限，请更换保存目录后重试。"
        if any(word in message for word in ("not currently live", "isn't currently live", "is offline")):
            return "offline", "当前未开播，等开播后再解析。"
        if any(word in message for word in ("live event will begin", "premieres in", "premiere will begin")):
            return "upcoming", "视频尚未开始（预告），等开播后再解析。"
        if any(word in message for word in ("live event has ended", "stream recording is not available")):
            return "ended", "直播已经结束，暂无可下载回放。"
        if "incompleteread" in message or re.search(r"bytes read,\s*\d+\s*more expected", message):
            return "partial", "服务器返回数据不完整（传输中断），重试可从断点继续。"
        if operation == "download" and "http error 410" in message:
            return "expired", "播放地址已过期，请重新解析并核对原作品。"
        if any(word in message for word in ("http error 404", "http error 410", "has been removed", "已删除")):
            return "removed", "页面不存在或作品已移除，请检查原始链接。"
        if any(word in message for word in ("geo-restricted", "not available in your country", "not available in your region", "地区限制")):
            return "region", "作品在当前地区不可用。"
        if any(word in message for word in ("大会员", "会员专享", "vip only", "premium only", "members-only")):
            return "membership", "当前内容或画质需要会员权限，请核对账号权益或选择开放画质。"
        if any(word in message for word in ("cookies have expired", "cookie expired", "cookies are no longer valid",
                                            "session expired", "登录已过期", "登录失效", "cookie 过期")):
            return "session_expired", "登录会话已失效，请重新登录或导入有效会话。"
        if any(word in message for word in ("login required", "log in", "sign in", "未登录", "请先登录")):
            return "login_required", "该视频需要登录，请切换到有权限的账号后重试。"
        if "private video" in message or "http error 401" in message:
            return "access_denied", "该视频有访问限制，请检查登录状态和账号权限。"
        if any(word in message for word in ("http error 403", "forbidden")):
            return "forbidden", "站点拒绝访问（HTTP 403），请确认作品可访问并重新复制分享链接。"
        if "certificate" in message or "ssl error" in message:
            return "certificate", "无法建立安全连接，请检查系统时间和网络证书。"
    if any(hint in message for hint in ("no video formats", "format is not available", "drm protected")):
        if operation == "inspect":
            return "no_formats", "没有可用的视频格式。"
        if operation == "download" and request:
            if request.get("video_codec"):
                return "codec_unavailable", "所选编码与清晰度组合已不可用，请重新解析并恢复默认编码。"
            if request.get("height_limit"):
                return "limit_unavailable", "画质上限内没有可用视频，请调整上限后重新解析。"
            if bilibili_login.trusted_url(request.get("url", "")):
                return "quality_unavailable", "所选清晰度已不可用，请核对 B 站登录状态与会员权益，或改用自动最佳。"
        return "quality_unavailable", "所选清晰度已不可用，请重新解析链接。"
    if any(hint in message for hint in ("nsig", "n-sig", "unable to extract")):
        return "outdated", "解析内核可能需要更新（站点签名或页面结构变化）。"
    if "unsupported url" in message:
        return "unsupported", "暂不支持这个链接，或该页面没有可下载的视频。"
    if status := re.search(r"http error (\d{3})", message):
        action = "解析" if operation == "inspect" else "下载"
        return "http", f"{action}失败，站点返回 HTTP {status[1]}。"
    if _X_HOST_RE.search(_request_host(request)) and any(
        hint in message for hint in ("sensitive", "nsfw", "no video could be found", "log in", "login required")
    ):
        return "login_required", X_SENSITIVE
    if "timed out" in message or "connection" in message:
        if _PROXY_HOST_RE.search(_request_host(request)):
            return "network", NEED_PROXY
        return "network", "连接站点失败，请检查网络后重试。"
    if "sign in" in message or "login" in message:
        return "login_required", "这个视频需要登录后才能访问。"
    if "postprocessing" in message:
        return "postprocess", "视频文件处理失败，请检查 FFmpeg 和保存目录。"
    return "unknown", "无法解析该视频，请检查链接后重试。" if operation == "inspect" else "下载失败，请重试或选择其他清晰度。"


def download_error(error, operation, request=None):
    return download_diagnostic(error, operation, request)[1]


def audio_download_error(error):
    """Fixed, readable messages for the MP3 extraction path."""
    message = str(error).lower()
    if any(hint in message for hint in (
        "unable to obtain file audio codec", "no audio", "audio codec",
        "requested format is not available", "no video formats",
        "format is not available",
    )):
        return "没有可用的音轨，无法提取音频。"
    if any(hint in message for hint in (
        "audio conversion failed", "postprocessing", "ffmpeg",
    )):
        return "音频转换失败或未完成，请重试。"
    return download_error(error, "download_audio")


def subtitle_extract_error(error):
    """Fixed, readable messages for the subtitle-only metadata path."""
    message = str(error).lower()
    if any(hint in message for hint in ("unsupported url", "no video formats", "not found", "private", "removed")):
        return "这个视频没有可下载的字幕，请检查链接后重试。"
    if any(hint in message for hint in ("sign in", "login", "login required")):
        return "这个视频的字幕需要登录后才能访问。"
    if status := re.search(r"http error (\d{3})", message):
        return f"读取字幕信息失败，站点返回 HTTP {status[1]}。"
    if "timed out" in message or "connection" in message:
        return "连接站点失败，请检查网络后重试。"
    return "字幕信息读取失败，请重新解析链接后重试。"


def cover_download_error(error):
    """Fixed, readable messages for the cover-only metadata path."""
    message = str(error).lower()
    if any(hint in message for hint in (
        "unsupported url", "sign in", "login", "private", "removed",
    )):
        return "这个视频没有可访问的封面，或需要登录后才能查看。"
    if status := re.search(r"http error (\d{3})", message):
        return f"解析封面失败，站点返回 HTTP {status[1]}。"
    if "timed out" in message or "connection" in message:
        return "连接站点失败，请检查网络后重试。"
    return "无法解析该视频的封面，请检查链接后重试。"


def video_parts(ref, source_url, season=None):
    try:
        return bilibili.lookup_parts(ref, source_url=source_url, season=season)
    except bilibili.ViewUnavailable as api_error:
        if os.environ.get(bilibili.API_ENV):
            raise
        # Use the video page's embedded metadata through the same transport
        # and session policy as ordinary video inspection.
        from yt_dlp.networking.exceptions import RequestError
        try:
            with SingleVideoDL({"quiet": True, "logger": QuietLogger(), "cachedir": False,
                                "socket_timeout": 6}) as engine:
                bilibili_login.attach_session(engine, source_url)
                with engine.urlopen(ref.canonical_url()) as response:
                    html = response.read(4 * 1024 * 1024).decode("utf-8", "replace")
            return bilibili.page_view(ref, html, season)
        except (OSError, RequestError, bilibili.ViewUnavailable) as exc:
            raise api_error from exc


def postprocess_progress(event):
    """Emit only known stage names, never yt-dlp metadata or paths."""
    if not isinstance(event, dict) or event.get("status") != "started":
        return
    processor = event.get("postprocessor")
    if processor == "Merger":
        send("progress", text="正在合并音视频…")
    elif processor == "ExtractAudio":
        send("progress", text="正在提取音频…")


def verify_selected_output(request, path, **options):
    if request.get("verify_output") is True:
        from .output_verify import verify
        send("progress", text="正在校验成品…")
        try:
            verify(path, ENGINE_DIR, **options)
        except Exception:
            raise UserError("成品音视频流、分辨率或时长校验失败，未保存。") from None


def _video_source(engine, request, url, download):
    if request.get("channel_source") and not channels.code(url):
        info = site_media.video_info(url, request["channel_source"])
        return engine.process_ie_result(info, download=download)
    if channels.code(url):
        info = channels.video_info(url, request.get("channel_source"))
        return engine.process_ie_result(info, download=download)
    return engine.extract_info(url, download=download)


GALLERY_DOWNLOAD_OPERATIONS = frozenset({
    "download_douyin_media", "download_kuaishou_media", "download_x_media",
    "download_instagram_media", "download_xiaohongshu_media",
    "download_bilibili_media",
})


def run(request):
    mapping = request.get("rate_word")
    if mapping and request["operation"] in ("download", "download_web_media", "download_audio", "download_original_audio", *GALLERY_DOWNLOAD_OPERATIONS):
        word = bandwidth.RateWord(mapping)
        try:
            return _run(dict(request, pacer=bandwidth.Pacer(word)))
        finally:
            word.close()
    return _run(request)


def _run(request):
    from . import video_output
    operation = request["operation"]
    if operation == "expand_share":
        from .domestic_share import expand
        send("result", expanded_url=expand(request["url"]))
        return
    if operation in {"inspect_web_media", "download_web_media"}:
        # The web-media path owns its own transport and validation; it never
        # reaches yt-dlp, a login session or an engine file.
        send(**web_media.run(request, send=send, engine_dir=ENGINE_DIR))
        return
    if operation == "inspect_douyin_series":
        title, rows = douyin_series.inspect(request["url"])
        send("result", title=title, entries=rows)
        return
    if operation in {"inspect_douyin_gallery", "download_douyin_media"}:
        # A public Douyin image post is read through its own share page and
        # transport; it never reaches yt-dlp, a login session or an engine
        # file. Only the selected resource is ever requested.
        if operation == "inspect_douyin_gallery":
            short = domestic_short_links.short_ref(request["url"])
            resolved = domestic_short_links.resolve(short) if short else None
            if resolved is not None and resolved.media_type in ("video", "series"):
                send("result", media_type=resolved.media_type,
                     inspect_url=resolved.canonical_url)
                return
            title, entries = douyin_gallery.inspect_gallery(
                resolved.canonical_url if resolved else request["url"]
            )
            extra = ({"canonical_url": resolved.canonical_url}
                     if resolved and resolved.media_type == "gallery" else {})
            send("result", title=title, entries=entries, **extra)
        else:
            filename = douyin_gallery.download_media(
                request["url"],
                Path(request["stage"]),
                progress=lambda text, percent: send(
                    "progress", text=text, percent=percent
                ),
                pacer=request.get("pacer"),
            )
            send("result", filename=filename)
        return
    if operation in {"inspect_kuaishou_gallery", "download_kuaishou_media"}:
        # A public Kuaishou image post is read through its mobile share page and
        # the shared public transport; it never reaches yt-dlp, a login session
        # or an engine file. Only the selected resource is ever requested.
        if operation == "inspect_kuaishou_gallery":
            short = domestic_short_links.short_ref(request["url"])
            resolved = domestic_short_links.resolve(short) if short else None
            try:
                title, entries = kuaishou_gallery.inspect_gallery(
                    resolved.canonical_url if resolved else request["url"]
                )
            except kuaishou_gallery.NotGalleryVideo:
                # A trusted, same-id ordinary video: the entry page runs its
                # existing single-video inspection exactly once instead of
                # treating the work as a gallery.
                extra = ({"inspect_url": resolved.canonical_url}
                         if resolved is not None else {})
                send("result", media_type="video", **extra)
            else:
                extra = ({"canonical_url": resolved.canonical_url}
                         if resolved is not None else {})
                send("result", media_type="gallery", title=title, entries=entries,
                     **extra)
        else:
            filename = kuaishou_gallery.download_media(
                request["url"],
                Path(request["stage"]),
                progress=lambda text, percent: send(
                    "progress", text=text, percent=percent
                ),
                pacer=request.get("pacer"),
            )
            send("result", filename=filename)
        return
    if operation in {"inspect_instagram_gallery", "download_instagram_media"}:
        # A public Instagram post is read through the locked extractor's own
        # public anonymous access path; no cookie, browser profile, generated
        # signature or invented API is used and only the selected media is ever
        # requested.
        if operation == "inspect_instagram_gallery":
            try:
                inspection = instagram_gallery.inspect_gallery(request["url"])
            except instagram_gallery.NotGalleryVideo:
                # A trusted, same-id post with video evidence: the entry page
                # runs its existing single-video inspection exactly once on the
                # original address instead of treating the post as a gallery.
                send("result", media_type="video")
            else:
                title, entries = inspection
                unavailable = int(getattr(inspection, "unavailable", 0) or 0)
                send("result", media_type="gallery", title=title,
                     entries=list(entries),
                     **({"unavailable_count": unavailable} if unavailable else {}))
        else:
            filename = instagram_gallery.download_media(
                request["url"],
                Path(request["stage"]),
                progress=lambda text, percent: send(
                    "progress", text=text, percent=percent
                ),
                pacer=request.get("pacer"),
            )
            send("result", filename=filename)
        return
    if operation in {"inspect_x_gallery", "download_x_media"}:
        # A public X post is read through the locked extractor's own public
        # access path; no cookie, browser profile or anti-bot trick is used and
        # only the selected media is ever requested.
        if operation == "inspect_x_gallery":
            try:
                inspection = x_gallery.inspect_gallery(request["url"])
            except x_gallery.NotGalleryVideo:
                # A trusted, same-id post with video evidence: the entry page
                # runs its existing single-video inspection exactly once on the
                # original address instead of treating the post as a gallery.
                send("result", media_type="video")
            else:
                title, entries = inspection
                unavailable = int(getattr(inspection, "unavailable", 0) or 0)
                send("result", media_type="gallery", title=title,
                     entries=list(entries),
                     **({"unavailable_count": unavailable} if unavailable else {}))
        else:
            filename = x_gallery.download_media(
                request["url"],
                Path(request["stage"]),
                progress=lambda text, percent: send(
                    "progress", text=text, percent=percent
                ),
                pacer=request.get("pacer"),
            )
            send("result", filename=filename)
        return
    if operation in {"inspect_xiaohongshu_gallery", "download_xiaohongshu_media"}:
        # A public Xiaohongshu image note is read through the shared public
        # transport; no login, browser profile or script execution is used and
        # only the selected media is ever requested.  A share context, when
        # present, is bound to this note and used for its page request only.
        short = domestic_short_links.short_ref(request["url"])
        resolved = domestic_short_links.resolve(short) if short else None
        context = resolved.context_url if resolved else request.get("context_url")
        note_url = resolved.canonical_url if resolved else request["url"]
        if operation == "inspect_xiaohongshu_gallery":
            ref = xiaohongshu_gallery.gallery_ref(note_url)
            if request.get("preview") and ref:
                context = context or xiaohongshu_gallery.share_context(note_url)
                note_url = ref.canonical_url
            scoped = request.get("preview") and context and ref
            try:
                title, entries = xiaohongshu_gallery.inspect_gallery(
                    note_url, context_url=context, **({"preview_video": True} if scoped else {})
                )
            except xiaohongshu_gallery.NotGalleryVideo as video:
                if scoped:
                    source = site_media.note_source(note_url, video.note)
                    send("result", media_type="video", inspect_url=note_url,
                         **({"site_source": source} if source else {}))
                    return
                # A trusted, same-id ordinary video: the entry page runs its
                # existing single-video inspection exactly once on the note.
                extra = ({"inspect_url": resolved.canonical_url}
                         if resolved is not None else {})
                send("result", media_type="video", **extra)
            except xiaohongshu_gallery.GalleryError as error:
                # A short link may identify a video note that only exposes the
                # generic video reader after expansion.  Do not silently pass
                # the share token into the queue; use the token-free canonical
                # address once and let the existing reader report its own
                # access error when that address needs a login context.
                if (resolved is not None
                        and str(error) == xiaohongshu_gallery.VIDEO_WITH_CONTEXT):
                    send("result", media_type="video",
                         inspect_url=resolved.canonical_url)
                else:
                    raise
            else:
                extra = {}
                if resolved is not None:
                    extra["canonical_url"] = resolved.canonical_url
                    if resolved.context_url:
                        extra["context_url"] = resolved.context_url
                send("result", media_type="gallery", title=title, entries=entries,
                     **extra)
        else:
            filename = xiaohongshu_gallery.download_media(
                request["url"],
                Path(request["stage"]),
                progress=lambda text, percent: send(
                    "progress", text=text, percent=percent
                ),
                context_url=context,
                pacer=request.get("pacer"),
            )
            send("result", filename=filename)
        return
    if operation == "download_danmaku":
        # Raw B 站弹幕 XML only.  The queued canonical part URL carries the
        # requested P (P1 when none was given); the public view response is
        # rechecked on every attempt, including a retry.  No yt-dlp engine,
        # format selection, video stream or login session is involved.
        page, cid, title = danmaku_download.resolve_page(request["url"])
        filename = danmaku_download.download_danmaku(
            cid,
            page,
            Path(request["stage"]),
            title=title,
            progress=lambda text, percent: send("progress", text=text, percent=percent),
        )
        if request.get("area") is not None:
            filename = danmaku_ass.convert(Path(request["stage"]) / filename, request["area"])
        send("result", filename=filename)
        return

    if operation == "bili_tv_status":
        from . import bilibili_tv_login
        try:
            bilibili_tv_login.TvCredentials.from_env()
            configured = True
        except bilibili_tv_login.TvLoginError:
            configured = False
        store_dir = request.get("store_dir")
        saved = bilibili_tv_login.load_session(store_dir) if store_dir else None
        send(
            "result",
            configured=configured,
            logged_in=saved is not None and not bilibili_tv_login.is_expired(saved),
            needs_refresh=bilibili_tv_login.needs_refresh(saved),
            expired=saved is not None and bilibili_tv_login.is_expired(saved),
        )
        return

    if operation == "core_update_status":
        from . import core_update
        data_dir = request.get("data_dir") or ""
        active = Path(data_dir) / "core_update" if data_dir else None
        version = core_update.dir_version(active) if active else None
        verified = core_update.verify_dir(active) if (active and active.is_dir()) else False
        send("result", version=version or "", verified=verified)
        return

    check_url(request["url"])
    # The session may only follow the origin the user actually asked for: an
    # http link is canonicalized to https for extraction, but it must not
    # receive the login cookies.
    source_url = request["url"]
    try:
        url = bilibili.request_url(request["url"])
    except bilibili.PartError as error:
        raise UserError(str(error))

    if operation == "inspect_youtube_playlist":
        # Only the public playlist metadata is read here: one bounded flat
        # traversal, no per-entry inspect and no download, so no engine files
        # are needed either. The canonical address drops every tracking
        # parameter and keeps only the validated list id.
        ref = youtube_playlist.playlist_ref(url)
        if ref is None:
            raise UserError("公开播放列表仅支持 youtube.com、www.youtube.com 或 m.youtube.com 的 /playlist 链接。")
        logger = YouTubePlaylistLogger()
        options = {
            "logger": logger,
            "noprogress": True,
            "quiet": True,
            # yt-dlp only sends its pagination-loop signal in verbose mode.
            "verbose": True,
            "noplaylist": False,
            "extract_flat": True,
            "ignoreerrors": False,
            "playlistend": youtube_playlist.PROBE_LIMIT,
            "cachedir": False,
            "socket_timeout": 12,
        }
        try:
            with YoutubeDL(options) as engine:
                # Authenticate on the raw input: an http playlist address is
                # canonicalised to https for extraction but must stay
                # anonymous, and the stored session is only read for a
                # trusted https YouTube address.
                youtube_login.attach_session(engine, source_url)
                info = engine.extract_info(ref.canonical_url, download=False)
        except DownloadError as error:
            raise UserError(youtube_playlist.lookup_error(error))
        try:
            title, entries = youtube_playlist.read_playlist(
                info, expected_id=ref.list_id, pagination_loop=logger.pagination_loop
            )
        except youtube_playlist.PlaylistLookupError as error:
            raise UserError(str(error))
        send("result", title=title, entries=[entry.as_result() for entry in entries])
        return

    if operation == "inspect_space":
        # Only the public upload metadata is read here: no per-submission
        # inspect, no nested collection expansion and no download, so no
        # engine files are needed either.
        ref = bilibili_space.space_ref(url)
        if ref is None:
            raise UserError("UP 主主页仅支持 B 站公开空间页面。")
        try:
            title, entries = bilibili_space.lookup_space(ref)
        except bilibili_space.SpaceLookupError as error:
            raise UserError(str(error))
        send("result", title=title, entries=[entry.as_result() for entry in entries])
        return

    if operation == "inspect_favorites":
        # Only the public folder metadata is read here: no per-submission
        # inspect, no nested collection expansion and no download, so no
        # engine files are needed either.
        ref = bilibili_favorites.favorites_ref(url)
        if ref is None:
            raise UserError("收藏夹仅支持 B 站公开收藏夹页面。")
        try:
            title, entries = bilibili_favorites.lookup_favorites(ref)
        except bilibili_favorites.FavoritesLookupError as error:
            raise UserError(str(error))
        send("result", title=title, entries=[entry.as_result() for entry in entries])
        return

    if operation in {"inspect_bilibili_opus", "download_bilibili_media"}:
        from . import bilibili_opus
        if operation == "inspect_bilibili_opus":
            inspection = bilibili_opus.inspect_opus(source_url)
            title, entries = inspection
            extra = {}
            author = getattr(inspection, "author", "")
            if isinstance(author, str) and author:
                extra["author"] = author
            canonical = getattr(inspection, "canonical_url", "")
            if isinstance(canonical, str) and canonical:
                extra["canonical_url"] = canonical
            send("result", media_type="gallery", title=title, entries=entries, **extra)
        else:
            filename = bilibili_opus.download_media(
                source_url,
                Path(request["stage"]),
                progress=lambda text, percent: send(
                    "progress", text=text, percent=percent
                ),
                pacer=request.get("pacer"),
            )
            send("result", filename=filename)
        return

    if operation == "sniff_static":
        from . import page_sniff
        candidates = page_sniff.sniff_static(source_url)
        send("result", media_type="sniff", candidates=candidates)
        return

    if operation == "check_login":
        from . import login_check
        key = login_check.key_of(source_url) if source_url else str(request.get("site") or "")
        result = login_check.check(key, request.get("cookies") or (), saved=bool(request.get("saved")))
        send(
            "result",
            key=result.key,
            name=result.name,
            state=result.state,
            offline=result.offline,
            text=result.safe_text(),
        )
        return

    if operation == "inspect_collection":
        # Only the public collection metadata is read here: no per-submission
        # inspect and no download, so no engine files are needed either.
        ref = bilibili_collection.collection_ref(url)
        if ref is None:
            raise UserError("合集列表仅支持 B 站公开合集页面。")
        try:
            title, entries = bilibili_collection.lookup_collection(ref)
        except bilibili_collection.CollectionLookupError as error:
            raise UserError(str(error))
        send("result", title=title, entries=[entry.as_result() for entry in entries])
        return

    if operation == "inspect_parts":
        ref = bilibili.video_ref(url)
        if ref is None:
            raise UserError("分 P 列表仅支持 B 站公开视频页面。")
        try:
            season = []
            title, parts = video_parts(ref, source_url, season)
        except bilibili.ViewUnavailable as error:
            send("error", text=str(error), try_single=ref.page == 1)
            return
        except bilibili.PartLookupError as error:
            raise UserError(str(error))
        if ref.page is not None and all(part.page != ref.page for part in parts):
            raise UserError(f"请求的分 P 不存在，共 {len(parts)} 个分 P。")
        send("result", title=title, parts=[part.as_result() for part in parts],
             **({"season": season} if season else {}))
        return

    ref = bilibili.video_ref(url)
    if ref is not None and ref.page is not None and ref.page > 1:
        # An explicit part past the end must not fall back to another part.
        try:
            bilibili.require_part(ref, lambda item: video_parts(item, source_url))
        except bilibili.PartLookupError as error:
            raise UserError(str(error))

    check_engines()
    options = {
        "ffmpeg_location": str(ENGINE_DIR),
        "js_runtimes": {"deno": {"path": str(ENGINE_DIR / "deno.exe")}},
        "logger": QuietLogger(),
        "noprogress": True,
        "quiet": True,
        "noplaylist": True,
        "cachedir": False,
        "socket_timeout": 12,
        "retry_sleep_functions": {"http": _retry_sleep, "fragment": _retry_sleep},
    }
    if os.name == "nt":
        options["file_access_retries"] = len(_FILE_ACCESS_WAITS)
        options["retry_sleep_functions"]["file_access"] = _file_access_sleep

    # A subtitle-aware metadata read asks the locked extractor for the track
    # list only (no format selection, no paths and no media download), exactly
    # as the reference sets writesubtitles while parsing.
    subtitle_options = dict(options)
    subtitle_options.update(writesubtitles=True, writeautomaticsub=True)

    if operation == "download_comments":
        from . import comment_export
        if not comment_export.supported(source_url):
            raise UserError("仅支持 B 站和 YouTube 单视频评论。")
        send("progress", text="正在读取公开评论（最多导出 100 条）", percent=None)
        class CommentLogger(QuietLogger):
            warned = False
            def warning(self, *args, **kwargs):
                self.warned = True

        logger = CommentLogger()
        options.update(getcomments=True, skip_download=True, logger=logger,
                       extractor_args={"youtube": {"max_comments": ["100"]}})
        with SingleVideoDL(options) as engine:
            info = engine.extract_info(url, download=False)
            pending = info.pop("__post_extractor", None) if isinstance(info, dict) else None
            if callable(pending) and not info.get("is_live") and not info.get("comments"):
                try:
                    info.update(pending() or {})
                except Exception:
                    logger.warned = True
            try:
                filename = comment_export.export(info, request["stage"], logger.warned)
            except comment_export.CommentError as error:
                raise UserError(str(error)) from None
        send("result", filename=filename)
        return

    if operation == "record_live":
        if not live_capture.site(url) or not live_capture.valid(request.get("live_seconds")):
            raise UserError("直播地址或录制时长无效。")
        with SingleVideoDL(options) as engine:
            info = engine.extract_info(url, download=False)
        send("progress", text=f"正在录制直播 · {request['live_seconds']//60} 分钟", percent=None)
        try:
            send("result", filename=live_capture.record(request, info, ENGINE_DIR))
        except live_capture.Partial as recovered:
            send("result", filename=str(recovered), partial=True)
        return

    if operation == "inspect_subscription":
        # Use the same selector as download. Never pass formats, titles or
        # playback URLs back to the subscription store.
        with SingleVideoDL(options) as engine:
            bilibili_login.attach_session(engine, source_url)
            info = _video_source(engine, request, url, False)
            if info.get("is_live"):
                raise UserError("直播不能自动订阅。")
            selected = engine._select_formats(info.get("formats") or [info],
                source_choice.make_selector(engine, {"policy": "quality"}))
            if len(selected) != 1:
                raise UserError("无法确定视频规格。")
            fmt = selected[0]
            send("result", height=fmt.get("height"), codec=source_choice.codec(fmt),
                 extension=fmt.get("ext"))
        return

    if operation == "inspect":
        with SingleVideoDL(subtitle_options) as engine:
            bili_session = bilibili_login.attach_session(engine, source_url)
            youtube_session = youtube_login.attach_session(engine, source_url)
            info = _video_source(engine, request, url, False)
            locked = list(getattr(engine, "_bili_locked", ()))
        formats = [fmt for fmt in (info.get("formats") or [info]) if is_video(fmt)]
        if not formats:
            raise UserError("没有可用的视频格式。")
        heights = sorted({fmt["height"] for fmt in formats if fmt.get("height")}, reverse=True)
        # Only a resolved, non-live video with a finite positive duration may
        # offer the clip mode; other pages simply omit the field.
        result = {"title": info.get("title") or "未命名视频", "heights": heights,
                  "video_codecs": video_output.available(formats),
                  "source_choices": {} if info.get("is_live") else source_choice.previews(
                      info.get("formats") or [info], info.get("duration")),
                  "subtitle_tracks": subtitle_download.subtitle_tracks(info)}
        duration_ms = clip_download.info_duration_ms(info)
        if duration_ms is not None:
            result["duration_ms"] = duration_ms
        if info.get("is_live"):
            streams = live_capture.choices(url, info)
            if not streams:
                raise UserError("未找到支持定时录制的公开音视频合流。")
            result.update(is_live=True, heights=sorted({h for h, _ in streams}, reverse=True))
        if request.get("preview") is True:
            from .preview_worker import deliver
            result["permission"] = ("scoped" if request.get("channel_source") else
                                    "session" if bili_session or youtube_session else "public")
            if ref and not info.get("is_live"):
                if not bili_session:
                    result["bili_public"] = True
                else:
                    parsed_qs = [f.get("quality") for f in formats if type(f.get("quality")) is int]
                    if (parsed_qs and max(parsed_qs) <= 32
                            and any(r.get("quality") in _BILI_LOGIN_QUALITIES for r in locked)):
                        result["bili_session_expired"] = True
            if info.get("extractor") == "Douyin" and info.get("format_id") == "share":
                result["douyin_share"] = True
            result["audio_available"] = any(
                not f.get("has_drm") and f.get("acodec") != "none"
                for f in info.get("formats") or [info])
            from . import quality_details
            result["audio_streams"] = quality_details.build_audio(info)
            result["locked_qualities"] = quality_details.sanitize_locked(locked)
            from .preview_worker import label
            result["collection_title"] = label(info.get("playlist_title") or info.get("series"))
            index = info.get("playlist_index") or info.get("episode_number")
            if type(index) is int and 0 < index < 10**9:
                result["output_index"] = index
            result["public_cover"] = (bili_session is False and youtube_session is False
                                      and info.get("availability") == "public"
                                      and info.get("is_private") is not True)
            deliver(info, result, request, send)
        else:
            send("result", **result)
        return

    if operation == "download_subtitle":
        # Same single-video URL cleaning and B站/YouTube session boundary as
        # an ordinary download.  The locked extractor refreshes metadata with
        # download=False; the selected language and source must still exist or
        # this fails explicitly, with no fallback to a different track.
        with SingleVideoDL(subtitle_options) as engine:
            bilibili_login.attach_session(engine, source_url)
            youtube_login.attach_session(engine, source_url)
            info = engine.extract_info(url, download=False)
        if info.get("_type") in {"playlist", "multi_video", "compat_list"} or info.get("entries"):
            raise UserError("这个链接包含多个视频，请粘贴其中一条视频的链接。")
        from . import bili_batch
        track = bili_batch.resolve(info, request.get("subtitle_track"), source_url)
        filename = subtitle_download.download_subtitle(
            info,
            track,
            Path(request["stage"]),
            title=info.get("title") or "未命名视频",
            progress=lambda text, percent: send("progress", text=text, percent=percent),
        )
        if request.get("embed_source"):
            send("progress", text="正在封装并校验字幕轨…", percent=None)
            name, details = product_check.mux(request["stage"], request["embed_source"], filename,
                                               track["language"], ENGINE_DIR)
            send("result", filename=name, media=details)
        else:
            send("result", filename=filename)
        return

    if operation == "download_cover":
        # Cover-only keeps the ordinary single-video URL cleaning and the
        # B站/YouTube session boundary.  The locked extractor reads one
        # video's metadata with download=False; no format is selected and no
        # media/playlist entry is fetched.  The declared cover address stays
        # in this process only and is never echoed to the queue, history, an
        # error frame or a log.
        with SingleVideoDL(options) as engine:
            bilibili_login.attach_session(engine, source_url)
            youtube_login.attach_session(engine, source_url)
            info = engine.extract_info(url, download=False)
        if info.get("_type") in {"playlist", "multi_video", "compat_list"} or info.get("entries"):
            raise UserError("这个链接包含多个视频，请粘贴其中一条视频的链接。")
        cover_url = cover_download.pick_thumbnail(info)
        if cover_url is None:
            raise UserError(cover_download.NO_COVER)
        filename = cover_download.download_cover(
            cover_url,
            Path(request["stage"]),
            title=info.get("title") or "未命名视频",
            progress=lambda text, percent: send("progress", text=text, percent=percent),
        )
        send("result", filename=filename)
        return

    if operation == "download_clip":
        # One already-resolved single video.  Its metadata is read exactly once
        # here; the selected interval is then handed to yt-dlp's own section
        # path, which re-checks that same metadata in its native callback.
        clip_range = clip_download.validate_clip_range(request.get("clip_range"))
        height = request.get("height")
        constraint = f"[height={int(height)}]" if height else ""
        stage = Path(request["stage"])
        applied = []
        with SingleVideoDL(options) as engine:
            bilibili_login.attach_session(engine, source_url)
            youtube_login.attach_session(engine, source_url)
            info = engine.extract_info(url, download=False)
        if info.get("_type") in {"playlist", "multi_video", "compat_list"} \
                or info.get("entries"):
            raise UserError("这个链接包含多个视频，请粘贴其中一条视频的链接。")
        if info.get("is_live"):
            raise UserError(clip_download.LIVE_NOT_SUPPORTED)
        source_ms = clip_download.info_duration_ms(info)
        clip_download.validate_against_duration(clip_range, source_ms)
        completed = []
        clip_options = dict(options)
        clip_options.update(
            paths={"home": str(stage), "temp": str(stage)},
            outtmpl=f"%(title)s [%(id)s] {clip_download.file_label(clip_range)}.%(ext)s",
            windowsfilenames=True,
            trim_file_name=140,
            format=f"bv*{constraint}+ba/bv*{constraint}",
            # yt-dlp applies one -ss/-t section through FFmpeg; this is not a
            # promise of minimal physical network bytes on every site.
            download_ranges=clip_download.native_ranges(clip_range, applied.append),
            force_keyframes_at_cuts=True,
            progress_hooks=[progress_reporter()],
            postprocessor_hooks=[postprocess_progress],
            post_hooks=[completed.append],
            retries=2,
            fragment_retries=2,
            skip_unavailable_fragments=False,
        )
        try:
            with SingleVideoDL(clip_options) as engine:
                bilibili_login.attach_session(engine, source_url)
                youtube_login.attach_session(engine, source_url)
                # yt-dlp mutates the info dict while processing it, so the
                # validated metadata is handed over as an independent copy.
                # yt-dlp's section downloader probes FFmpeg without a YoutubeDL
                # instance. Match the CLI's context-local lookup for this cut.
                from yt_dlp.postprocessor.ffmpeg import FFmpegPostProcessor

                location = FFmpegPostProcessor._ffmpeg_location
                token = location.set(str(ENGINE_DIR))
                try:
                    engine.process_ie_result(copy.deepcopy(info), download=True)
                finally:
                    location.reset(token)
                # The interval must have reached yt-dlp's section path; a run
                # that never asked for it is not a clip.
                clip_download.require_applied(clip_range, applied, required=True)
        except Exception:
            # A failed cut must leave nothing behind in the stage: no full
            # source, no half-finished segment.
            discard_stage(stage)
            raise
        if len(completed) != 1:
            discard_stage(stage)
            raise UserError(clip_download.OUTPUT_MISSING)
        saved = Path(completed[0]).resolve()
        videos = [path for path in stage.iterdir()
                  if path.is_file() and path.suffix.lower().lstrip(".") in VIDEO_EXTENSIONS]
        if saved.parent != stage.resolve() or not saved.is_file():
            discard_stage(stage)
            raise UserError(clip_download.OUTPUT_MISSING)
        try:
            send("progress", text="正在校验片段…")
            clip_download.verify_output(saved, clip_range, ENGINE_DIR, source_ms)
        except clip_download.ClipError:
            discard_stage(stage)
            raise
        if len(videos) != 1 or videos[0].resolve() != saved:
            discard_stage(stage)
            raise UserError(clip_download.OUTPUT_MISSING)
        verify_selected_output(request, saved, height=height)
        send("result", filename=saved.name)
        return

    if operation in ("download_audio", "download_original_audio"):
        # MP3 extraction keeps the ordinary single-video URL cleaning,
        # extractor and B站/YouTube session boundary.  Only the format choice
        # and the locked FFmpeg postprocessor differ.
        completed = []
        audio_options = dict(options)
        audio_options.update(
            paths={"home": str(request["stage"]), "temp": str(request["stage"])},
            outtmpl="%(title)s [%(id)s].%(ext)s",
            windowsfilenames=True,
            trim_file_name=140,
            # bestaudio first; sites exposing only a progressive file fall
            # back to that single file.  A trackless file is rejected below
            # by the extractor/FFmpeg with a fixed, readable message.
            format="bestaudio/best",
            postprocessors=[{
                "key": "FFmpegExtractAudio",
                "preferredcodec": "mp3",
                "preferredquality": "0",
            }],
            progress_hooks=[progress_reporter()],
            postprocessor_hooks=[postprocess_progress],
            post_hooks=[completed.append],
            retries=2,
            fragment_retries=2,
            skip_unavailable_fragments=False,
        )
        if operation == "download_original_audio":
            audio_options.pop("postprocessors")
            try:
                selected = _audio_format_selector(request.get("audio_format_id"))
            except ValueError:
                raise UserError("所选音轨无效，请重新选择仅音频档位。") from None
            if selected is not None:
                audio_options["format"] = selected
        with SingleVideoDL(audio_options) as engine:
            engine.pacer = request.get("pacer")
            cap = request.get("connections", 1)
            if type(cap) is int and 1 <= cap <= 8:
                engine.params["concurrent_fragment_downloads"] = min(4, cap)
            bilibili_login.attach_session(engine, source_url)
            youtube_login.attach_session(engine, source_url)
            engine.extract_info(url, download=True)
        if len(completed) != 1:
            raise UserError("音频转换失败或未完成，请重试。")
        saved = Path(completed[0]).resolve()
        stage = Path(request["stage"]).resolve()
        if operation == "download_original_audio":
            if saved.parent != stage or not saved.is_file():
                raise UserError("下载未生成可用的音轨文件。")
            send("progress", text="正在无转码提取和校验原音轨…", percent=None)
            filename, audio = native_audio.extract(saved, ENGINE_DIR)
            send("result", filename=filename, original_audio=audio)
            return
        mp3_files = [path for path in stage.iterdir()
                     if path.is_file() and path.suffix.lower() == ".mp3"]
        if (saved.parent != stage or saved.suffix.lower() != ".mp3"
                or not saved.is_file() or len(mp3_files) != 1
                or mp3_files[0].resolve() != saved):
            raise UserError("音频转换失败或未完成，请重试。")
        # An empty or unreadable post-processed file is never a finished
        # product: check the file and its audio track before reporting it.
        try:
            if saved.stat().st_size <= 0:
                raise ValueError
            if request.get("verify_output") is True:
                verify_selected_output(request, saved, audio=True)
            else:
                from .output_verify import verify
                send("progress", text="正在校验音频成品…", percent=None)
                verify(saved, ENGINE_DIR, audio=True)
        except UserError:
            raise
        except Exception:
            raise UserError("音频成品为空、损坏或缺少有效音轨，未保存。") from None
        send("result", filename=saved.name)
        return

    from .batch_quality import constraint_for
    constraint = constraint_for(request.get("height"), request.get("height_limit"))
    stage = Path(request["stage"])
    completed = []
    # On Bilibili the site offers H.264, H.265 and AV1 for the same tier.
    # Without an explicit choice the widely compatible H.264 stream is
    # preferred at the chosen height; an explicit codec or source policy
    # always wins, and the resolution is never lowered to find H.264.
    prefer_h264 = (request.get("video_codec") is None and request.get("policy") is None
                   and bilibili.video_ref(source_url) is not None)
    from . import ffprog, fragfix
    ffprog.install()
    frag_state = fragfix.FragState()
    post_state = {"pp": None, "eta": None}
    pp_labels = {"Merger": "正在合并音视频", "ExtractAudio": "正在提取音频", "VideoRemuxer": "正在封装视频"}

    def post_file_progress(event):
        pp = event.get("pp")
        label = pp_labels.get(pp)
        if not label:
            return
        if post_state["pp"] != pp:
            post_state["pp"] = pp
            post_state["eta"] = ffprog.Eta()
        raw_frac = ffprog.fraction(event.get("steps", ""), None, event.get("size") or None)
        if event.get("tail"):
            raw_frac = min(raw_frac * (1.0 - ffprog.TAIL), 0.99)
        left = post_state["eta"].update(raw_frac)
        if raw_frac > 0:
            send("progress", text=f"{label}{ffprog.post_text(raw_frac, left)}",
                 percent=min(99, int(raw_frac * 100)))

    options.update(
        paths={"home": str(stage), "temp": str(stage)},
        outtmpl="%(title)s [%(id)s].%(ext)s",
        windowsfilenames=True,
        trim_file_name=140,
        format=video_output.selector(request.get("video_codec"), constraint),
        progress_hooks=[progress_reporter()],
        postprocessor_hooks=[postprocess_progress],
        post_hooks=[completed.append],
        luma_post_progress=post_file_progress,
        luma_frag=frag_state,
        retries=2,
        fragment_retries=2,
        skip_unavailable_fragments=False,
    )
    if prefer_h264:
        def select_h264(context):
            return video_output.h264_preferred(engine, constraint)(context)
        options["format"] = select_h264
    if request.get("policy") is not None:
        if request["policy"] not in source_choice.POLICIES:
            raise UserError("视频输出策略无效。")
        def select_formats(context):
            return source_choice.make_selector(engine, request)(context)
        options["format"] = select_formats
    with SingleVideoDL(options) as engine:
        if request.get("resume_id"):
            engine.dash_task = (request["resume_id"], stage.resolve())
        cap = request.get("connections")
        from .media_ranges import MAX_CONNECTIONS as _MAX_RANGE_CONNS
        engine.range_connections = cap if type(cap) is int and 1 <= cap <= _MAX_RANGE_CONNS else 1
        # Native fragmented media has its own executor. Keep its memory
        # footprint bounded even when HTTP byte ranges allow eight readers.
        engine.params["concurrent_fragment_downloads"] = min(4, engine.range_connections)
        engine.pacer = request.get("pacer")
        if (not request.get("channel_source") and not channels.code(url)
                and url.startswith("https://")):
            engine.refresh_page = url
        bilibili_login.attach_session(engine, source_url)
        youtube_login.attach_session(engine, source_url)
        metadata = _video_source(engine, request, url, True)
    if len(completed) != 1:
        raise UserError("下载没有生成完整的视频文件。")
    saved = Path(completed[0]).resolve()
    if saved.parent != stage.resolve() or not saved.is_file():
        raise UserError("无法找到下载完成的视频文件。")
    verify_selected_output(request, saved, height=request.get("height"), metadata=metadata)
    send("progress", text="正在核对成品画质与音轨…", percent=None)
    info = metadata if isinstance(metadata, dict) else {}
    audio = info.get("acodec") not in (None, "none") or any(
        isinstance(f, dict) and f.get("acodec") not in (None, "none") for f in info.get("requested_formats") or [])
    expected = None if info.get("is_live") else info.get("duration")
    details = product_check.inspect(saved, ENGINE_DIR, request, audio=audio, expected_duration=expected)
    send("result", filename=saved.name, media=details)


def main():
    operation = "inspect"
    update_dir = os.environ.get("LUMA_CORE_UPDATE_DIR")
    if update_dir:
        try:
            from . import core_update
            core_update.install_override(update_dir)
        except Exception:  # noqa: BLE001 - hot-update override must never block startup
            pass
    try:
        send("ready", pid=os.getpid())
        payload = sys.stdin.buffer.read()
        if not payload:
            return
        request = json.loads(payload)
        operation = request["operation"]
        run(request)
    except (UserError, live_capture.LiveError, product_check.OutputError) as error:
        send("error", text=str(error))
    except clip_download.ClipError as error:
        send("error", text=str(error))
    except bilibili.PartLookupError as error:
        send("error", text=str(error))
    except bilibili_collection.CollectionLookupError as error:
        send("error", text=str(error))
    except bilibili_space.SpaceLookupError as error:
        send("error", text=str(error))
    except bilibili_favorites.FavoritesLookupError as error:
        send("error", text=str(error))
    except web_media.WebMediaError as error:
        send("error", text=str(error), diagnostic="redirect" if operation == "expand_share" else "web")
    except platform_errors.PlatformError as error:
        text = str(error)
        diagnostic = _platform_diagnostic(text)
        send("error", text=text, **({"diagnostic": diagnostic} if diagnostic else {}))
    except DownloadError as error:
        if operation in {"inspect", "inspect_subscription", "download"}:
            code, text = download_diagnostic(error, "inspect" if operation == "inspect_subscription" else operation, request)
            send("error", text=text, diagnostic=code)
            return
        if operation == "download_cover":
            text = cover_download_error(error)
        elif operation == "download_subtitle":
            text = subtitle_extract_error(error)
        else:
            text = (audio_download_error(error) if operation == "download_audio"
                    else download_error(error, operation, request))
        send("error", text=text)
    except OSError:
        send("error", text="无法访问文件或启动下载引擎，请检查保存目录和开发环境。")
    except Exception:
        send("error", text="下载引擎发生错误，请重新解析链接后重试。")


if __name__ == "__main__":
    main()
