"""Qt bridge for zero-cloud LAN collaboration panel (v0.5 L05).

Disabled by default; binds strictly to loopback or RFC 1918 LAN IP.
Incoming handoffs and config bundles enter pending preview queues and never
auto-download or overwrite user settings.
"""

from __future__ import annotations

import socket
from pathlib import Path
from urllib.parse import urlsplit

from PySide6.QtCore import QObject, Property, Qt, Signal, Slot

from ..lan_sync.pairing import PairingManager
from ..lan_sync.protocol import is_lan_ip
from ..lan_sync.server import LanSyncServer


class LanSyncBridge(QObject):
    stateChanged = Signal()
    pairingChanged = Signal()
    inboxChanged = Signal()
    transfersChanged = Signal()
    handoffAccepted = Signal(list, str)   # (links, mode)
    configAccepted = Signal(dict)         # scrubbed config bundle
    _serverEvent = Signal(str, object)

    def __init__(self, receive_dir: str | Path, *, device_name: str = "Luma Desktop", parent=None) -> None:
        super().__init__(parent)
        self._receive_dir = Path(receive_dir)
        self._pairing = PairingManager(device_name=device_name)
        self._server: LanSyncServer | None = None
        self._bind_host = "127.0.0.1"
        self._port = 0
        self._error_text = ""
        self._notice_text = ""
        self._pairing_uri = ""
        self._serverEvent.connect(self._on_server_event, Qt.ConnectionType.QueuedConnection)

    @Property(bool, notify=stateChanged)
    def running(self) -> bool:
        return self._server is not None and self._port > 0

    @Property(str, notify=stateChanged)
    def bindHost(self) -> str:
        return self._bind_host

    @Property(int, notify=stateChanged)
    def port(self) -> int:
        return self._port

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
        self._notice_text = f"局域网协作已开启（{host}:{port}），未配对设备无法发送任务。"
        self.stateChanged.emit()
        self.inboxChanged.emit()
        self.transfersChanged.emit()

    @Slot()
    def stopServer(self) -> None:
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

    @Slot()
    def refreshPairingCode(self) -> None:
        if self._server is None:
            self._error_text = "请先开启局域网协作。"
            self.stateChanged.emit()
            return
        self._error_text = ""
        self._pairing.generate_code()
        self._pairing_uri = self._pairing.build_pairing_uri(self._bind_host, self._port)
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
