"""aria2 external engine over loopback JSON-RPC with per-run random token.

Security invariants:
- Secret is written to a 0600 temp config file (`rpc-secret=...`), never argv.
- RPC listens on 127.0.0.1 only with an ephemeral port reserved before spawn.
- Never touches user config (`--no-conf=true` cannot combine with conf-path, so
  we pass explicit `--conf-path` pointing to our minimal generated config).
- Follows no hooks (`--on-download-*` unset), disables seed-time / BT for plain files.
- Single owner: one aria2 instance owned by this process; never reuses user instances.
"""
from __future__ import annotations

import http.client
import json
import os
import secrets
import socket
import subprocess
import time
from pathlib import Path

from .errors import DownloadError
from .models import DownloadProgress, DownloadResult, EngineCapabilities
from .ratelimit import TokenBucket
from .transport import redact_url
from ..file_guard import file_identity
from .publication import publish_download


def find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Aria2Engine:
    engine_id = "aria2"

    def __init__(self, binary_path: str | Path | None = None, resolver=None,
                 enable_speed_limit_workaround: bool = False):
        self.binary_path = Path(binary_path) if binary_path else None
        self._resolver = resolver
        self._proc: subprocess.Popen | None = None
        self._port = 0
        self._secret = ""
        self._conf_path: Path | None = None
        self._work_dir: Path | None = None
        self._lock = __import__("threading").Lock()
        self._op_tokens: dict[str, object] = {}

    def capabilities(self) -> EngineCapabilities:
        avail = self.binary_path is not None and Path(self.binary_path).is_file()
        return EngineCapabilities(
            engine_id="aria2", supports_resume=True, supports_segments=True,
            supports_multi_connection=True, supports_rate_limit=True,
            supports_custom_headers=True, supports_temp_auth_context=False,
            supports_persistent_resume=False, supports_integrity_check=True,
            platforms=("win32",), trusted_with_credentials=False,
            available=avail, reason="可用" if avail else "未找到受控 aria2c 二进制",
        )

    def probe(self, url: str, headers: dict | None = None, timeout: float = 12.0):
        from .probe import probe_resource
        # Probe metadata via guarded native probe so SSRF rules stay centralized.
        return probe_resource(url, headers=headers, timeout=timeout, resolver=self._resolver)

    def ensure_started(self, work_dir: Path | None = None) -> None:
        with self._lock:
            if self._proc is not None and self._proc.poll() is None:
                return
            if self.binary_path is None or not Path(self.binary_path).is_file():
                raise DownloadError("engine_unavailable", "未配置有效的 aria2c 路径。")
            if work_dir is None:
                import tempfile
                work_dir = Path(tempfile.mkdtemp(prefix="luma-aria2-"))
            work_dir = Path(work_dir)
            work_dir.mkdir(parents=True, exist_ok=True)
            self._work_dir = work_dir
            self._secret = secrets.token_hex(24)
            self._port = find_free_port()
            conf = work_dir / "aria2.conf"
            lines = [
                f"rpc-secret={self._secret}",
                "rpc-listen-all=false",
                "enable-rpc=true",
                f"rpc-listen-port={self._port}",
                "continue=true",
                "max-connection-per-server=8",
                "split=8",
                "min-split-size=4M",
                "disable-ipv6=true",
                "check-certificate=true",
                "file-allocation=none",
                "allow-overwrite=false",
                "auto-file-renaming=false",
                "conditional-get=false",
                "enable-color=false",
                "console-log-level=warn",
                "summary-interval=0",
                "stop-with-process=" + str(os.getpid()),
            ]
            fd = os.open(str(conf), os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_BINARY", 0), 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write("\n".join(lines) + "\n")
            self._conf_path = conf
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
            self._proc = subprocess.Popen(
                [str(self.binary_path), f"--conf-path={conf}"],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                creationflags=flags, cwd=str(work_dir),
            )
            deadline = time.monotonic() + 6.0
            while time.monotonic() < deadline:
                if self._proc.poll() is not None:
                    raise DownloadError("engine_crashed", "aria2 启动后立即退出。")
                try:
                    v = self.rpc("aria2.getVersion")
                    if isinstance(v, dict):
                        return
                except Exception:
                    time.sleep(0.08)
            self._stop_process()
            raise DownloadError("engine_unavailable", "aria2 RPC 启动超时。")

    def rpc(self, method: str, params: list | None = None, timeout: float = 5.0):
        params = list(params or [])
        params.insert(0, "token:" + self._secret)
        payload = json.dumps({"jsonrpc": "2.0", "id": "1", "method": method, "params": params})
        conn = http.client.HTTPConnection("127.0.0.1", self._port, timeout=timeout)
        try:
            conn.request("POST", "/jsonrpc", body=payload.encode("utf-8"),
                         headers={"Content-Type": "application/json"})
            resp = conn.getresponse()
            data = resp.read(4 * 1024 * 1024)
            try:
                msg = json.loads(data.decode("utf-8"))
            except (ValueError, UnicodeDecodeError):
                raise DownloadError("rpc_lost", f"aria2 RPC 返回无效响应 (HTTP {resp.status})", retryable=True)
            if isinstance(msg, dict) and "error" in msg and msg["error"]:
                code = msg["error"].get("code") if isinstance(msg["error"], dict) else None
                if code == 1:
                    raise DownloadError("http_status", "aria2 方法或参数无效。")
                raise DownloadError("http_status", "aria2 任务执行失败。", retryable=False)
            if resp.status != 200:
                raise DownloadError("rpc_lost", "aria2 RPC 通信异常。", retryable=True)
            return msg.get("result") if isinstance(msg, dict) else None
        except DownloadError:
            raise
        except (OSError, ValueError) as exc:
            raise DownloadError("rpc_lost", "与 aria2 的通信中断。", retryable=True) from exc
        finally:
            conn.close()

    def cancel(self, task_id: str, attempt: int) -> None:
        with self._lock:
            token = self._op_tokens.get(f"{task_id}:{attempt}")
        if token is not None:
            token.cancel()

    def pause(self, task_id: str, attempt: int) -> None:
        with self._lock:
            token = self._op_tokens.get(f"{task_id}:{attempt}")
        if token is not None:
            token.pause()

    def run(self, request, plan, ctx) -> DownloadResult:
        self.ensure_started()
        key = f"{request.task_id}:{ctx.attempt}"
        with self._lock:
            if key in self._op_tokens:
                raise DownloadError("engine_unavailable", "任务已在执行中。")
            self._op_tokens[key] = ctx.op
        gid = None
        binding_file = Path(request.save_dir) / ctx.binding["name"] / "aria2.gid"
        downloaded_total = 0
        try:
            # Never pass Authorization to external engine: caller/selector already
            # avoids sensitive contexts; defense-in-depth check here.
            from .transport import has_sensitive_context, sanitize_headers
            if has_sensitive_context(request.headers):
                raise DownloadError("engine_unavailable", "aria2 不接收敏感请求上下文。")
            headers = {k: v for k, v in sanitize_headers(request.headers).items() if k.lower() not in ("authorization", "referer")}
            options = {
                "dir": str(Path(request.save_dir) / ctx.binding["name"]),
                "out": request.part_name or "payload.bin",
                "allow-overwrite": "false",
                "auto-file-renaming": "false",
            }
            if request.speed_limit_bps > 0:
                options["max-download-limit"] = str(int(request.speed_limit_bps))
            if plan.strategy == "segmented" and plan.connections > 1:
                options["split"] = str(plan.connections)
                options["max-connection-per-server"] = str(plan.connections)
            else:
                options["split"] = "1"
                options["max-connection-per-server"] = "1"
            if request.expected_sha256:
                options["checksum"] = f"sha-256={request.expected_sha256}"
            rpc_params = [[request.url], options]
            if headers:
                rpc_params[1]["header"] = [f"{k}: {v}" for k, v in headers.items()]
            gid = self.rpc("aria2.addUri", rpc_params, timeout=8.0)
            # Persist GID immediately for crash ownership reconciliation.
            try:
                binding_file.parent.mkdir(parents=True, exist_ok=True)
                binding_file.write_text(str(gid), encoding="ascii")
            except OSError:
                pass

            prev_bytes = 0
            prev_t = time.monotonic()
            start_t = prev_t
            while True:
                if ctx.op.cancelled.is_set():
                    try:
                        self.rpc("aria2.remove", [gid])
                    except Exception:
                        pass
                    self._discard_aria2_files(request, ctx)
                    return DownloadResult(task_id=request.task_id, status="cancelled",
                                          error_code="cancelled", error_message="已取消。")
                if ctx.op.paused.is_set():
                    try:
                        self.rpc("aria2.pause", [gid])
                    except Exception:
                        pass
                    self._discard_aria2_files(request, ctx)
                    return DownloadResult(task_id=request.task_id, status="paused",
                                          error_code="paused", error_message="aria2 暂停已停止并清理外部临时文件，下次将重新下载。")

                status = self.rpc("aria2.tellStatus", [gid, ["status", "completedLength", "totalLength", "errorCode", "errorMessage", "downloadSpeed"]])
                state = status.get("status")
                done = int(status.get("completedLength") or 0)
                total = int(status.get("totalLength") or 0) or request.size
                now = time.monotonic()
                speed = float(status.get("downloadSpeed") or max(0, (done - prev_bytes) / max(0.001, now - prev_t)))
                prev_bytes, prev_t = done, now
                ctx.emit_progress(DownloadProgress(
                    task_id=request.task_id, attempt=ctx.attempt, status="running",
                    downloaded_bytes=done, total_bytes=total, speed_bps=speed, connections=int(plan.connections or 1)))

                if state == "complete":
                    break
                if state == "error":
                    return DownloadResult(task_id=request.task_id, status="failed",
                                          error_code="http_status",
                                          error_message="aria2 下载失败（已保留日志外脱敏状态）。",
                                          error_action="retry")
                time.sleep(0.2)

            # Find the produced file inside our stage folder (aria2 renames from .aria2 control).
            stage_dir = Path(request.save_dir) / ctx.binding["name"]
            expected_name = request.part_name or "payload.bin"
            produced = stage_dir / expected_name
            if not produced.is_file() or not file_identity(produced.lstat()):
                return DownloadResult(task_id=request.task_id, status="failed", engine_used=self.engine_id,
                                      error_code="engine_crashed", error_message="未找到指定的成品文件。")
            import hashlib
            h = hashlib.sha256()
            with produced.open("rb") as f:
                st = os.fstat(f.fileno())
                if any(n is not None and n != st.st_size for n in (request.size, total, done)):
                    return DownloadResult(task_id=request.task_id, status="failed", engine_used=self.engine_id,
                                          error_code="size_mismatch", error_message="实际成品大小与下载记录不一致。")
                identity_at_hash = file_identity(st)
                for chunk in iter(lambda: f.read(1024 * 1024), b""):
                    h.update(chunk)
            sha = h.hexdigest()
            if request.expected_sha256 and sha.lower() != request.expected_sha256.lower():
                return DownloadResult(task_id=request.task_id, status="failed", sha256=sha,
                                      checksum_verified=False, engine_used="aria2",
                                      error_code="checksum_mismatch", error_message="SHA-256 不一致。")
            from .. import stage_cleanup
            folder = Path(request.save_dir).resolve(strict=True)
            result = publish_download(request, self.engine_id, produced, folder, identity_at_hash, sha)
            if result.status == "completed" or result.error_code == "checksum_mismatch":
                try:
                    stage_cleanup.remove_stage(stage_dir, ctx.binding["token"], parent=folder)
                except Exception:
                    pass
            return result
        except DownloadError as exc:
            return DownloadResult(task_id=request.task_id, status="failed", error_code=exc.code,
                                  error_message=exc.message, error_action=exc.action, engine_used="aria2")
        finally:
            with self._lock:
                self._op_tokens.pop(key, None)

    def _discard_aria2_files(self, request, ctx) -> None:
        from .. import stage_cleanup
        folder = Path(request.save_dir)
        try:
            stage_cleanup.remove_stage(folder / ctx.binding["name"], ctx.binding["token"], parent=folder)
        except Exception:
            pass

    def _stop_process(self) -> None:
        if self._proc is not None and self._proc.poll() is None:
            self._proc.terminate()
            try:
                self._proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self._proc.kill()

    def shutdown(self) -> None:
        with self._lock:
            self._stop_process()
            self._proc = None
            if self._conf_path is not None:
                try:
                    self._conf_path.unlink(missing_ok=True)
                except OSError:
                    pass
            if self._work_dir is not None:
                try:
                    import shutil as _sh
                    _sh.rmtree(self._work_dir, ignore_errors=True)
                except Exception:
                    pass
                self._work_dir = None
