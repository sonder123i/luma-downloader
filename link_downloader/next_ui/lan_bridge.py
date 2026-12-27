"""Qt bridge for zero-cloud LAN collaboration panel (v0.5 L05).

Disabled by default; binds strictly to loopback or RFC 1918 LAN IP.
Incoming handoffs and config bundles enter pending preview queues and never
auto-download or overwrite user settings.
"""

from __future__ import annotations

import json
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

from PySide6.QtCore import QObject, Property, Qt, Signal, Slot

from ..lan_sync.discovery import LanDiscoveryService, scan_lan_subnet
from ..lan_sync.localsend_compat import (
    LOCALSEND_DEFAULT_PORT,
    LocalSendClient,
    LocalSendError,
    discover_localsend_peers,
)
from ..lan_sync.pairing import PairingManager
from ..lan_sync.protocol import ResolveError, is_lan_ip
from ..lan_sync.server import LanSyncServer

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
_RESOLVE_TIMEOUT_SEC = 60


def _default_resolve_url(url: str, cancel_event: threading.Event | None = None) -> dict:
    """Resolve one public URL through the existing worker inspect pipeline.

    Runs in a bounded subprocess so the Qt event loop and LAN HTTP thread are
    never blocked by the download engine. Only sanitized metadata is returned;
    only public standalone files may include a validated direct URL.
    """
    request = json.dumps(
        {"operation": "inspect", "url": url, "preview": True, "lan_direct_files": True}, ensure_ascii=False
    ).encode("utf-8")
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
    popen_kwargs: dict = {"cwd": str(_PROJECT_ROOT), "creationflags": flags}
    if sys.platform != "win32":
        popen_kwargs["start_new_session"] = True
    if cancel_event is not None and cancel_event.is_set():
        raise ResolveError("resolver_unavailable")
    try:
        proc = subprocess.Popen(
            [sys.executable, "-m", "link_downloader.worker"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            **popen_kwargs,
        )
    except (OSError, ValueError, subprocess.SubprocessError):
        raise ResolveError("resolver_unavailable") from None
    job_handle = None
    if sys.platform == "win32":
        try:
            from ..windows_job import attach_process
            job_handle = attach_process(proc.pid)
        except OSError:
            job_handle = None

    job_close_lock = threading.Lock()

    def _close_job_once() -> None:
        nonlocal job_handle
        with job_close_lock:
            h = job_handle
            job_handle = None
            if h is not None:
                try:
                    from ..windows_job import close_job
                    close_job(h)
                except Exception:
                    pass

    def _kill_tree() -> None:
        _close_job_once()
        try:
            if sys.platform == "win32":
                subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5)
            else:
                import os, signal
                os.killpg(proc.pid, signal.SIGKILL)
        except Exception:
            pass
        try:
            proc.kill()
        except OSError:
            pass

    timed_out = threading.Event()
    cancelled = threading.Event()
    def _on_timeout() -> None:
        timed_out.set()
        _kill_tree()
    timer = threading.Timer(_RESOLVE_TIMEOUT_SEC, _on_timeout)
    cancel_watch: threading.Thread | None = None
    if cancel_event is not None:
        def _watch_cancel() -> None:
            while proc.poll() is None:
                if cancel_event.is_set() or cancel_event.wait(0.2):
                    cancelled.set()
                    _kill_tree()
                    return
        cancel_watch = threading.Thread(target=_watch_cancel, daemon=True)
        cancel_watch.start()
    timer.start()
    try:
        stdout, _ = proc.communicate(input=request, timeout=_RESOLVE_TIMEOUT_SEC + 10)
    except subprocess.TimeoutExpired:
        _kill_tree()
        try:
            stdout, _ = proc.communicate(timeout=5)
        except Exception:
            stdout = b""
        timed_out.set()
    except (OSError, ValueError, subprocess.SubprocessError):
        _kill_tree()
        raise ResolveError("resolver_unavailable") from None
    finally:
        timer.cancel()
        _close_job_once()
    if timed_out.is_set() or cancelled.is_set() or (proc.returncode not in (0, None) and not (stdout or b"").strip()):
        raise ResolveError("resolve_failed") from None
    meta: dict = {}
    error_frame = False
    for line in (stdout or b"").decode("utf-8", "replace").splitlines():
        try:
            msg = json.loads(line)
        except ValueError:
            continue
        if not isinstance(msg, dict):
            continue
        kind = msg.get("kind")
        if kind == "metadata":
            meta = msg
        elif kind == "error":
            error_frame = True
        elif kind == "result" and meta:
            break
    if error_frame and not meta:
        raise ResolveError("resolve_failed")
    if not meta:
        raise ResolveError("resolve_failed")

    heights = meta.get("heights") if isinstance(meta.get("heights"), list) else []
    sizes = meta.get("sizes") if isinstance(meta.get("sizes"), dict) else {}
    quality = meta.get("quality_details") if isinstance(meta.get("quality_details"), dict) else {}
    direct = meta.get("lan_files") if isinstance(meta.get("lan_files"), dict) else {}
    formats: list[dict] = []
    for raw_h in heights:
        try:
            height = int(raw_h)
        except (TypeError, ValueError):
            continue
        if not (0 < height <= 16384):
            continue
        key = str(height)
        detail = quality.get(key) if isinstance(quality.get(key), dict) else {}
        tier = detail.get("tier") if isinstance(detail.get("tier"), str) else ""
        label = f"{tier or f'{height}P'} MP4"
        file = direct.get(key)
        direct_url = file.get("url") if isinstance(file, dict) else None
        direct_size = file.get("size") if isinstance(file, dict) else -1
        size = direct_size if direct_url and isinstance(direct_size, int) and direct_size > 0 else sizes.get(key, sizes.get(height))
        size_bytes = -1
        if isinstance(size, dict):
            val = size.get("bytes")
            if isinstance(val, (int, float)) and not isinstance(val, bool) and 0 < val < 2**60:
                size_bytes = int(val)
        elif isinstance(size, (int, float)) and not isinstance(size, bool) and 0 < size < 2**60:
            size_bytes = int(size)
        entry = {"id": f"{height}p", "label": label, "size_bytes": size_bytes}
        if direct_url:
            entry["url"] = direct_url
        formats.append(entry)
    if not formats:
        formats.append({"id": "auto", "label": "自动最佳", "size_bytes": -1})
    duration_ms = meta.get("duration_ms")
    duration_sec = 0
    if isinstance(duration_ms, (int, float)) and not isinstance(duration_ms, bool) and duration_ms > 0:
        duration_sec = int(duration_ms // 1000)
    return {
        "title": str(meta.get("title") or ""),
        "author": str(meta.get("author") or ""),
        "duration_sec": duration_sec,
        "cover_url": "",
        "site": str(meta.get("platform") or ""),
        "formats": formats,
    }


class LanSyncBridge(QObject):
    stateChanged = Signal()
    pairingChanged = Signal()
    inboxChanged = Signal()
    transfersChanged = Signal()
    discoveryChanged = Signal()
    localSendChanged = Signal()
    handoffAccepted = Signal(list, str)   # (links, mode)
    configAccepted = Signal(dict)         # scrubbed config bundle
    _serverEvent = Signal(str, object)
    _discoveryResult = Signal(object)
    _scanFinished = Signal(object, str)
    _localSendPeersReady = Signal(object, str)
    _localSendFinished = Signal(bool, str)

    def __init__(self, receive_dir: str | Path, *, device_name: str = "Luma Desktop",
                 resolver_fn=None, parent=None) -> None:
        super().__init__(parent)
        self._receive_dir = Path(receive_dir)
        self._resolver_fn = resolver_fn if resolver_fn is not None else _default_resolve_url
        self._pairing = PairingManager(device_name=device_name)
        self._server: LanSyncServer | None = None
        self._discovery: LanDiscoveryService | None = None
        self._discovered_peers: list[dict] = []
        self._scanning = False
        self._scan_cancel = threading.Event()
        self._localsend_peers: list[dict] = []
        self._localsend_busy = False
        self._localsend_status = ""
        self._bind_host = "127.0.0.1"
        self._port = 0
        self._error_text = ""
        self._notice_text = ""
        self._pairing_uri = ""
        self._serverEvent.connect(self._on_server_event, Qt.ConnectionType.QueuedConnection)
        self._discoveryResult.connect(self._on_discovery_update, Qt.ConnectionType.QueuedConnection)
        self._scanFinished.connect(self._on_scan_finished, Qt.ConnectionType.QueuedConnection)
        self._localSendPeersReady.connect(self._on_localsend_peers, Qt.ConnectionType.QueuedConnection)
        self._localSendFinished.connect(self._on_localsend_finished, Qt.ConnectionType.QueuedConnection)

    @Property(bool, notify=stateChanged)
    def running(self) -> bool:
        return self._server is not None and self._port > 0

    @Property(str, notify=stateChanged)
    def bindHost(self) -> str:
        return self._bind_host

    @Property(int, notify=stateChanged)
    def port(self) -> int:
        return self._port

    @Property(bool, notify=stateChanged)
    def tlsEnabled(self) -> bool:
        return self._server is not None and bool(self._server.tls_fingerprint)

    @Property(str, notify=stateChanged)
    def tlsFingerprint(self) -> str:
        return self._server.tls_fingerprint if self._server is not None else ""

    @Property(str, notify=stateChanged)
    def errorText(self) -> str:
        return self._error_text

    @Property(str, notify=stateChanged)
    def noticeText(self) -> str:
        return self._notice_text

    @Property(str, notify=pairingChanged)
    def pairingCode(self) -> str:
        return self._pairing.current_code_info()["code"]

    @Property(float, notify=pairingChanged)
    def pairingExpiresInSec(self) -> float:
        return float(self._pairing.current_code_info()["expiresInSec"])

    @Property(str, notify=pairingChanged)
    def pairingUri(self) -> str:
        return self._pairing_uri

    @Property("QVariantList", notify=pairingChanged)
    def pairedDevices(self) -> list:
        return self._pairing.list_devices()

    @Property("QVariantList", notify=stateChanged)
    def localLanAddresses(self) -> list:
        """Return selectable loopback + RFC 1918 local IPv4 addresses."""
        found = ["127.0.0.1"]
        try:
            for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
                ip = info[4][0]
                if ip not in found and is_lan_ip(ip):
                    found.append(ip)
        except OSError:
            pass
        return found

    @Property("QVariantList", notify=inboxChanged)
    def handoffInbox(self) -> list:
        if self._server is None:
            return []
        out = []
        for x in self._server.list_handoff_inbox():
            if x["status"] != "pending":
                continue
            hosts = []
            for u in x.get("links", []):
                h = urlsplit(u).hostname or ""
                if h and h not in hosts:
                    hosts.append(h)
            item = dict(x)
            item["domains"] = hosts[:4]
            out.append(item)
        return out

    @Property("QVariantList", notify=inboxChanged)
    def configInbox(self) -> list:
        if self._server is None:
            return []
        return [x for x in self._server.list_config_inbox() if x["status"] == "pending"]

    @Property("QVariantList", notify=transfersChanged)
    def transfers(self) -> list:
        if self._server is None:
            return []
        return self._server.transfers.list_transfers()

    @Property("QVariantList", notify=discoveryChanged)
    def discoveredPeers(self) -> list:
        return list(self._discovered_peers)

    @Property(bool, notify=discoveryChanged)
    def scanning(self) -> bool:
        return self._scanning

    @Property("QVariantList", notify=localSendChanged)
    def localSendPeers(self) -> list:
        return list(self._localsend_peers)

    @Property(bool, notify=localSendChanged)
    def localSendBusy(self) -> bool:
        return self._localsend_busy

    @Property(str, notify=localSendChanged)
    def localSendStatus(self) -> str:
        return self._localsend_status

    def _on_discovery_update(self, peers: object) -> None:
        if self._server is None:
            return
        self._discovered_peers = list(peers) if isinstance(peers, list) else []
        self.discoveryChanged.emit()

    def _on_scan_finished(self, found: object, err: str) -> None:
        self._scanning = False
        if err:
            self._notice_text = err
            self.stateChanged.emit()
        elif isinstance(found, list):
            if self._discovery is not None:
                for p in found:
                    self._discovery.cache.upsert(p)
                self._discovered_peers = self._discovery.list_peers()
            else:
                self._discovered_peers = list(found)
            self._notice_text = f"局域网扫描完成，发现 {len(self._discovered_peers)} 台微光设备。"
            self.stateChanged.emit()
        self.discoveryChanged.emit()

    def _on_localsend_peers(self, peers: object, err: str) -> None:
        self._localsend_busy = False
        if err:
            self._localsend_status = err
        elif isinstance(peers, list):
            self._localsend_peers = list(peers)
            self._localsend_status = f"发现 {len(self._localsend_peers)} 台 LocalSend 设备。" if peers else "未发现 LocalSend 设备，可手动填写 IP。"
        self.localSendChanged.emit()

    def _on_localsend_finished(self, ok: bool, msg: str) -> None:
        self._localsend_busy = False
        self._localsend_status = msg
        self.localSendChanged.emit()
        if ok:
            self._notice_text = msg
            self.stateChanged.emit()

    def _on_server_event(self, kind: str, payload: object) -> None:
        del payload
        if self._server is None:
            return
        if kind == "paired":
            self._pairing_uri = ""
            self._error_text = ""
            self._notice_text = "已配对新设备，一次性配对码已失效。"
            self.pairingChanged.emit()
            self.stateChanged.emit()
        elif kind in ("handoff", "config"):
            self.inboxChanged.emit()
        elif kind == "transfer":
            self.transfersChanged.emit()

    @Slot(str)
    def startServer(self, bind_host: str = "127.0.0.1") -> None:
        self._start_server_impl(bind_host, use_tls=True)

    @Slot(str, bool)
    def startServerWithTls(self, bind_host: str = "127.0.0.1", use_tls: bool = True) -> None:
        self._start_server_impl(bind_host, use_tls=bool(use_tls))

    def _start_server_impl(self, bind_host: str = "127.0.0.1", *, use_tls: bool = True) -> None:
        host = (bind_host or "127.0.0.1").strip()
        if not is_lan_ip(host):
            self._error_text = "仅允许绑定回环或 RFC 1918 内网 IP 地址。"
            self.stateChanged.emit()
            return
        if self._server is not None:
            return
        self._error_text = ""
        try:
            srv = LanSyncServer(
                bind_host=host,
                port=0,
                receive_dir=self._receive_dir,
                pairing=self._pairing,
                resolver_fn=self._resolver_fn,
                use_tls=use_tls,
                on_event=lambda k, p: self._serverEvent.emit(k, p),
            )
            port = srv.start()
        except Exception as exc:
            self._error_text = f"局域网服务启动失败：{type(exc).__name__}"
            self.stateChanged.emit()
            return
        self._server = srv
        self._bind_host = host
        self._port = port
        self._discovered_peers = []
        try:
            disc = LanDiscoveryService(
                bind_host=host,
                service_port=port,
                device_id=self._pairing.device_id,
                alias=self._pairing.device_name,
                device_type="desktop",
                tls=bool(srv.tls_fingerprint),
                fp=srv.tls_fingerprint,
                on_change=lambda peers: self._discoveryResult.emit(peers),
            )
            disc.start()
            self._discovery = disc
        except OSError:
            # Non-fatal: manual pairing URI / HTTP scan fallback remain available.
            self._discovery = None
        proto = "HTTPS/TLS" if srv.tls_fingerprint else "HTTP"
        self._notice_text = f"局域网协作已开启（{proto} {host}:{port}），未配对设备无法发送任务。"
        self.stateChanged.emit()
        self.inboxChanged.emit()
        self.transfersChanged.emit()
        self.discoveryChanged.emit()

    @Slot()
    def stopServer(self) -> None:
        self._scan_cancel.set()
        self._scanning = False
        disc = self._discovery
        self._discovery = None
        if disc is not None:
            disc.stop()
        self._discovered_peers = []
        srv = self._server
        self._server = None
        self._port = 0
        self._pairing_uri = ""
        self._error_text = ""
        if srv is not None:
            srv._on_event = None
            srv.stop()
        self._notice_text = "局域网协作已关闭。"
        self.stateChanged.emit()
        self.pairingChanged.emit()
        self.inboxChanged.emit()
        self.transfersChanged.emit()
        self.discoveryChanged.emit()

    @Slot()
    def scanLan(self) -> None:
        if self._server is None or self._scanning:
            return
        if self._discovery is not None:
            self._discovery.announce()
        self._scan_cancel = threading.Event()
        cancel_ev = self._scan_cancel
        host = self._bind_host
        port = self._port
        use_tls = bool(self._server.tls_fingerprint)
        dev_id = self._pairing.device_id
        fp = self._server.tls_fingerprint
        self._scanning = True
        self.discoveryChanged.emit()

        def _worker() -> None:
            try:
                found = scan_lan_subnet(
                    host,
                    port,
                    use_tls=use_tls,
                    cancel_event=cancel_ev,
                    self_device_id=dev_id,
                    self_fp=fp,
                )
                self._scanFinished.emit(found, "")
            except Exception as exc:
                self._scanFinished.emit([], f"局域网扫描失败：{type(exc).__name__}")

        threading.Thread(target=_worker, name="luma-lan-scan", daemon=True).start()

    @Slot()
    def cancelScan(self) -> None:
        self._scan_cancel.set()
        self._scanning = False
        self.discoveryChanged.emit()

    @Slot(str)
    def discoverLocalSend(self, bind_host: str = "") -> None:
        if self._localsend_busy:
            return
        host = (bind_host or self._bind_host or "127.0.0.1").strip()
        if not is_lan_ip(host):
            self._localsend_status = "请选择 RFC 1918 内网或回环地址。"
            self.localSendChanged.emit()
            return
        self._localsend_busy = True
        self._localsend_status = "正在发现附近 LocalSend 设备…"
        self.localSendChanged.emit()

        def _worker() -> None:
            try:
                peers = discover_localsend_peers(bind_host=host, alias=self._pairing.device_name)
                self._localSendPeersReady.emit(peers, "")
            except Exception as exc:
                self._localSendPeersReady.emit([], f"发现失败：{type(exc).__name__}")

        threading.Thread(target=_worker, name="luma-localsend-discover", daemon=True).start()

    @Slot(str, int, str, str, str, bool)
    def sendFileToLocalSend(
        self,
        host: str,
        port: int,
        file_path: str,
        expected_fp: str = "",
        pin: str = "",
        allow_insecure_http: bool = False,
    ) -> None:
        if self._localsend_busy:
            return
        target_host = (host or "").strip()
        target_port = int(port or LOCALSEND_DEFAULT_PORT)
        path_str = (file_path or "").strip()
        if not is_lan_ip(target_host):
            self._localsend_status = "目标地址必须是 RFC 1918 内网或回环 IP。"
            self.localSendChanged.emit()
            return
        if not path_str or not Path(path_str).is_file():
            self._localsend_status = "待发送文件不存在。"
            self.localSendChanged.emit()
            return
        self._localsend_busy = True
        self._localsend_status = "正在请求对方确认接收…"
        self.localSendChanged.emit()

        def _worker() -> None:
            try:
                client = LocalSendClient(
                    target_host,
                    target_port,
                    alias=self._pairing.device_name,
                    use_https=not bool(allow_insecure_http),
                    allow_insecure_http=bool(allow_insecure_http),
                    expected_fingerprint=expected_fp,
                )
                prep = client.prepare_upload([path_str], pin=pin)
                if prep.get("noFilesNeeded"):
                    self._localSendFinished.emit(True, "对方无需重复接收。")
                    return
                session_id = prep["sessionId"]
                for fid, token in prep["files"].items():
                    fpath = prep["paths"].get(fid)
                    if fpath is not None:
                        client.upload_file(session_id, fid, str(token), fpath)
                self._localSendFinished.emit(True, f"已发送到 LocalSend（{Path(path_str).name}）。")
            except LocalSendError as exc:
                self._localSendFinished.emit(False, str(exc))
            except Exception as exc:
                self._localSendFinished.emit(False, f"发送失败：{type(exc).__name__}")

        threading.Thread(target=_worker, name="luma-localsend-send", daemon=True).start()

    @Slot(str, int, str, str, bool)
    def pickAndSendFileToLocalSend(
        self,
        host: str,
        port: int,
        expected_fp: str = "",
        pin: str = "",
        allow_insecure_http: bool = False,
    ) -> None:
        """Open native file dialog (no extra QML import needed) and send directly to LocalSend."""
        if self._localsend_busy:
            return
        from PySide6.QtWidgets import QFileDialog
        file_path, _ = QFileDialog.getOpenFileName(
            None,
            "选择要发送到 LocalSend 的文件",
            str(self._receive_dir) if self._receive_dir.exists() else "",
        )
        if not file_path:
            return
        self.sendFileToLocalSend(host, port, file_path, expected_fp, pin, allow_insecure_http)

    @Slot()
    def refreshPairingCode(self) -> None:
        if self._server is None:
            self._error_text = "请先开启局域网协作。"
            self.stateChanged.emit()
            return
        self._error_text = ""
        self._pairing.generate_code()
        tls_fp = self._server.tls_fingerprint if self._server is not None else ""
        self._pairing_uri = self._pairing.build_pairing_uri(self._bind_host, self._port, tls_fp=tls_fp)
        self.pairingChanged.emit()
        self.stateChanged.emit()

    @Slot()
    def pruneTransfers(self) -> None:
        if self._server is None:
            return
        removed = self._server.transfers.prune_stale()
        if removed:
            self._notice_text = f"已清理 {removed} 条过期传输记录或残留临时文件。"
            self.transfersChanged.emit()
            self.stateChanged.emit()

    @Slot(str)
    def revokeDevice(self, device_id: str) -> None:
        if self._pairing.revoke_device(str(device_id or "").strip()):
            self._error_text = ""
            self._notice_text = "已撤销设备授权。"
            self.pairingChanged.emit()
            self.stateChanged.emit()

    @Slot(str)
    def acceptHandoff(self, entry_id: str) -> None:
        if self._server is None:
            return
        item = self._server.resolve_handoff(str(entry_id or ""), "accepted")
        if item is not None:
            self.handoffAccepted.emit(list(item["links"]), str(item["mode"]))
            self._notice_text = f"已导入 {len(item['links'])} 条链接到待确认预览。"
            self.inboxChanged.emit()
            self.stateChanged.emit()

    @Slot(str)
    def dismissHandoff(self, entry_id: str) -> None:
        if self._server is None:
            return
        if self._server.resolve_handoff(str(entry_id or ""), "dismissed") is not None:
            self.inboxChanged.emit()

    @Slot(str)
    def acceptConfig(self, entry_id: str) -> None:
        if self._server is None:
            return
        item = self._server.resolve_config(str(entry_id or ""), "accepted")
        if item is not None:
            self.configAccepted.emit(dict(item["bundle"]))
            self._notice_text = "已载入脱敏配置预览（不会覆盖账号或本地目录）。"
            self.inboxChanged.emit()
            self.stateChanged.emit()

    @Slot(str)
    def dismissConfig(self, entry_id: str) -> None:
        if self._server is None:
            return
        if self._server.resolve_config(str(entry_id or ""), "dismissed") is not None:
            self.inboxChanged.emit()

    @Slot(str, str)
    def cancelTransfer(self, transfer_id: str, peer_id: str) -> None:
        if self._server is None:
            return
        ok, _ = self._server.transfers.cancel(str(transfer_id or ""), peer_id=str(peer_id or ""))
        if ok:
            self.transfersChanged.emit()
