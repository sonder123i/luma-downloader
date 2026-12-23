"""Qt transport for the pinned pan-engine JSON protocol."""

import json
import tempfile
import time
from pathlib import Path

from PySide6.QtCore import QObject, QProcess, QProcessEnvironment, QStandardPaths, QTimer, Signal

from .storage import PAN_STORAGE_ERROR, pan_storage_error, read_tasks


PAN_BINARY = Path(__file__).resolve().parents[1] / ".tools" / "bin" / "pan-engine.exe"
PROVIDERS = {
    "baidu": "百度网盘",
    "quark": "夸克网盘",
    "pan123": "123云盘",
    "mega": "Mega",
    "pikpak": "PikPak",
    "torrent": "BT 种子",
}
# MEGA shares download anonymously; no account or QR sign-in is involved.
LOGINLESS_PROVIDERS = frozenset({"mega", "torrent"})


def is_loginless(provider: str | None) -> bool:
    """True when ``provider`` downloads without any account."""
    return provider in LOGINLESS_PROVIDERS


def error_text(detail, fallback, *, provider=None, retry_at=0):
    message = (detail or "").lower()
    if storage := pan_storage_error(message):
        return storage
    if "已退出" in message or "未连接" in message:
        return "网盘引擎已断开，请重新连接后重试。"
    if provider == "mega":
        return _mega_error_text(message, retry_at)
    if provider == "pikpak" and any(word in message for word in ("登录", "授权", "login", "转存")):
        return "此文件需要 PikPak 登录授权，当前仅支持匿名下载。"
    if "解析结果已过期" in message:
        return "解析结果已过期，请重新解析链接。"
    # A download attempt without a 123 token is not an expired session; keep
    # the two apart so the UI can ask for a first login instead of a re-login.
    if "需要登录后才能下载" in message:
        return "123云盘需要登录后才能下载，请先扫码登录。"
    if any(word in message for word in (
        "登录已失效", "登录已过期", "登录失效", "会话过期", "登录过期",
    )):
        return "网盘登录已过期，请重新扫码登录。"
    if any(word in message for word in ("未登录", "未登陆", "先登录", "还没有登录")):
        return "网盘未登录，请先扫码登录。"
    if "不存在、已取消或已过期" in message or "分享不存在" in message or any(
        word in message for word in ("分享已失效", "分享已取消")
    ):
        return "分享已取消或过期，请换一条链接。"
    if "提取码" in message or "访问码" in message:
        return "提取码不正确或缺失，请核对后重新输入提取码。"
    # 123 transfers a share into the user's drive only when the sharer's
    # traffic is exhausted; distinguish the terminal 5113 failure (both
    # sharer and user exhausted) from the temporary-transfer phase message.
    if any(word in message for word in ("自用下载流量", "都用完了", "权益套餐")):
        return "分享者和你自己的 123 下载流量都已用完，无法继续下载（123 官方限制，5113）。"
    if "5113" in message or "提取流量" in message:
        return "分享者的提取流量不足，123云盘会先临时转存到你的网盘再下载。"
    if "转存未产生可独立清理的新文件" in message:
        return "123云盘临时转存未完成，请稍后重试。"
    if "验证码" in message:
        return "验证码未通过或已过期，请重试。"
    if "timeout" in message or "deadline" in message or "超时" in message:
        return "网盘连接超时，请稍后重试。"
    if "空间不足" in message or "no space" in message:
        return "存储空间不足，请检查网盘或本地磁盘的剩余空间。"
    if "没有下载权限" in message or "禁止下载" in message:
        return "网盘分享限制了下载权限。"
    return fallback


_TELEGRAM_RPC_MESSAGES = {
    "FILE_REFERENCE_EXPIRED": "Telegram 文件引用已过期，正在重新获取来源。",
    "SESSION_REVOKED": "Telegram 登录已在其他设备上被退出，请重新登录。",
    "AUTH_KEY_UNREGISTERED": "Telegram 登录已失效，请重新登录。",
    "SESSION_EXPIRED": "Telegram 登录已过期，请重新登录。",
    "CHANNEL_PRIVATE": "这是私有频道或群组，你还没有加入（或已被移出）。",
    "INVITE_HASH_EXPIRED": "Telegram 邀请链接已失效。",
    "INVITE_HASH_INVALID": "Telegram 邀请链接无效。",
    "API_ID_PUBLISHED_FLOOD": "该 API ID 已被 Telegram 限制，请更换自己申请的凭据。",
    "API_ID_INVALID": "Telegram API ID / API Hash 不正确，请核对配置。",
    "USER_DEACTIVATED": "该 Telegram 账号已被注销或封禁。",
    "USER_DEACTIVATED_BAN": "该 Telegram 账号已被封禁。",
    "PHONE_CODE_EXPIRED": "Telegram 验证码已过期，请重新获取。",
    "PASSWORD_HASH_INVALID": "Telegram 两步验证密码不正确。",
    "FROZEN_METHOD_INVALID": "该 Telegram 账号已被冻结，暂时无法操作。",
}

_OFFLINE_CODES = ("10050", "10051", "10065", "enetunreach", "enetdown", "ehostunreach")


def is_offline_error(message: str) -> bool:
    """True only for OS-reported network-down/unreachable errors, not single-node timeouts."""
    low = str(message or "").lower()
    if any(skip in low for skip in ("proxyconnect", "http 4", "http 5", "flood_wait", "certificate")):
        return False
    return any(token in low for token in _OFFLINE_CODES)


def quark_ok(http_status: int, code: int) -> bool:
    """Guard against gateway replies returning code=0 with a non-200 HTTP status."""
    return http_status == 200 and code == 0


def friendly_transfer_error(message: str, *, provider: str = "", code: str = "") -> str:
    """Map engine protocol codes, HTTP 412, Winsock offline and Telegram RPC symptoms."""
    text = str(message or "")
    low = text.lower()
    upper = text.upper()
    if code == "login_expired" or "登录已过期" in text or "登录已失效" in text:
        return "网盘登录已过期，请重新扫码登录。"
    if code == "session_expired" or "解析结果已过期" in text:
        return "解析结果已过期，请重新解析链接。"
    if code == "api_required" or "api id" in low:
        return "缺少 Telegram API 凭据，请先检查运行环境配置。"
    if code == "proxy":
        return "代理连接失败，请检查代理地址或节点后重试。"
    if "412" in low and (provider == "quark" or "quark" in low or "夸克" in text or "precondition" in low):
        return "夸克下载凭证已失效（412），请重新获取地址或刷新登录状态后重试。"
    if is_offline_error(text):
        return "当前网络不可达，请检查本地网络连接后重试。"
    if any(k in low for k in ("tls handshake", "handshake timeout", "tls eof")) or "tls 握手" in low:
        return "TLS 握手中断：若已开启代理或 TUN，请检查该网盘域名的分流规则后重试。"
    if provider == "telegram" or "FLOOD_WAIT" in upper:
        if "flood_wait" in low or "flood wait" in low:
            return "Telegram 正在限速，请按提示等待后再试。"
        for rpc_key, rpc_msg in _TELEGRAM_RPC_MESSAGES.items():
            if rpc_key in upper:
                return rpc_msg
    return text


def telegram_start_hint(url: str) -> str:
    """Explain Telegram bot ``?start=`` links before scanning."""
    if isinstance(url, str) and "t.me/" in url.lower() and "start=" in url.lower():
        return "该机器人取件链接需先在 Telegram 中打开并点击「开始」，再回到这里扫描文件。"
    return ""


def cleanup_notice(pending: int = 0, retained: int = 0) -> str:
    """Summarize leftover temporary transfer copies without deleting anything."""
    parts = []
    if pending > 0:
        parts.append(f"{pending} 个临时转存副本待清理")
    if retained > 0:
        parts.append(f"{retained} 个副本因无法确认归属已保留")
    return "，".join(parts) + "（请到网盘「临时转存」目录手动核对）。" if parts else ""


def _mega_error_text(message: str, retry_at) -> str:
    """Fixed MEGA wording; never interpolates engine detail or a locator."""
    if "解析结果已过期" in message:
        return "解析结果已过期，请重新解析链接。"
    if "暂不支持登录" in message:
        return "MEGA 分享不需要登录，请直接下载。"
    if "密钥损坏" in message:
        return "任务的解密信息已损坏，请删除任务后重新解析分享。"
    if any(word in message for word in (
        "文件校验失败", "mega 校验失败", "mac 校验失败", "mac mismatch",
        "内容已损坏",
    )):
        return "MEGA 校验失败（内容已损坏），将从头重新下载；请点“继续 / 重试”。"
    if any(word in message for word in ("-17", "509", "流量配额", "配额已用完")):
        try:
            retry_at = float(retry_at or 0)
        except (TypeError, ValueError):
            retry_at = 0
        if retry_at > 1e12:
            # The engine stores retryAt as UnixMilli; a bare seconds value is
            # still accepted so an older snapshot keeps working.
            retry_at /= 1000
        # Only promise automatic retry when the queue actually scheduled one.
        if retry_at > time.time():
            return "MEGA 匿名下载配额已用完，任务会自动重试；也可稍后手动重试。"
        return "MEGA 匿名下载配额已用完，请稍后重试。"
    if "不存在、已取消或已过期" in message or "分享不存在" in message or any(
        word in message for word in ("分享已失效", "分享已取消", "-8", "-9", "-11")
    ):
        return "分享已取消或过期，请换一条链接。"
    return "MEGA 下载失败，请稍后重试；若持续失败请重新解析分享。"


def engine_events(engine):
    """Support older adapters without overriding QObject.event on PanEngine."""
    return engine.engine_event if isinstance(engine, PanEngine) else engine.event


class PanEngine(QObject):
    ready = Signal()
    stopped = Signal(str)
    engine_event = Signal(str, object)

    def __init__(self, download_dir, parent=None):
        super().__init__(parent)
        location = QStandardPaths.StandardLocation.AppLocalDataLocation
        self.data_dir = Path(QStandardPaths.writableLocation(location)) / "pan"
        self.download_dir = download_dir
        self.process = QProcess(self)
        environment = QProcessEnvironment.systemEnvironment()
        environment.remove("PAN_ENGINE_KEY")
        self.process.setProcessEnvironment(environment)
        self.process.started.connect(self.process_started)
        self.process.readyReadStandardOutput.connect(self.read_messages)
        self.process.readyReadStandardError.connect(self.read_errors)
        self.process.errorOccurred.connect(self.process_error)
        self.process.finished.connect(self.process_finished)
        self.deadline = QTimer(self, singleShot=True)
        self.deadline.timeout.connect(self.process_deadline)
        self.online = False
        self.closing = False
        self.failure = ""
        self.buffer = b""
        self.error_buffer = b""
        self.probe = None
        self.sequence = 0
        self.callbacks = {}

    @property
    def running(self):
        return self.process.state() != QProcess.ProcessState.NotRunning

    def set_download_dir(self, path):
        """The engine consumes -download at launch. Never stop active transfers."""
        if not path:
            return False
        try:
            folder = Path(path)
            if not folder.is_absolute() or not folder.is_dir():
                return False
            if self.running or self.online or self.probe is not None or self.closing:
                return folder == Path(self.download_dir)
        except (TypeError, ValueError, OSError):
            return False
        self.download_dir = str(folder)
        return True

    def start(self):
        if self.running:
            return
        self.closing = False
        self.failure = ""
        self.buffer = b""
        self.error_buffer = b""
        if not PAN_BINARY.is_file():
            self.stopped.emit("找不到网盘引擎，请先运行 setup.ps1。")
            return
        try:
            self.data_dir.mkdir(parents=True, exist_ok=True)
            self.probe = tempfile.TemporaryDirectory(prefix="persistence-check-", dir=self.data_dir)
        except OSError:
            self.stopped.emit(PAN_STORAGE_ERROR)
            return
        self.launch(self.probe.name, self.probe.name)

    def launch(self, data_dir, download_dir):
        self.process.setProgram(str(PAN_BINARY))
        self.process.setArguments(["-data", str(data_dir), "-download", str(download_dir)])
        self.deadline.start(10_000)
        self.process.start()

    def process_started(self):
        if self.probe is not None and not self.closing:
            self.write(0, "shutdown", {})
            self.process.closeWriteChannel()

    def write(self, request_id, method, params):
        data = json.dumps({"id": request_id, "method": method, "params": params})
        self.process.write(data.encode("utf-8") + b"\n")

    def request(self, method, params=None, callback=None):
        if not self.online or self.closing:
            if callback is not None:
                callback(None, "网盘引擎未连接。")
            return 0
        request_id = 0
        if callback is not None:
            self.sequence += 1
            request_id = self.sequence
            self.callbacks[request_id] = callback
        self.write(request_id, method, params or {})
        return request_id

    def cancel(self, request_id):
        if self.callbacks.pop(request_id, None) is not None:
            self.request("cancel", {"request": request_id})

    def read_messages(self):
        output = bytes(self.process.readAllStandardOutput())
        if self.probe is not None:
            return
        self.buffer += output
        lines = self.buffer.split(b"\n")
        self.buffer = lines.pop()
        for line in lines:
            try:
                message = json.loads(line)
            except ValueError:
                continue
            if not isinstance(message, dict):
                continue
            name = message.get("event")
            if name == "ready" and not self.closing:
                self.deadline.stop()
                self.online = True
                self.ready.emit()
            elif name == "fatal":
                detail = message.get("data", "")
                self.failure = ("网盘数据正在被另一个窗口使用。" if "另一个窗口" in detail
                                else "无法初始化网盘数据目录或网盘引擎。")
            elif self.online and not self.closing:
                if name:
                    self.engine_event.emit(name, message.get("data"))
                elif callback := self.callbacks.pop(message.get("id"), None):
                    callback(message.get("result"), message.get("error", ""))

    def read_errors(self):
        self.error_buffer += bytes(self.process.readAllStandardError())
        lines = self.error_buffer.split(b"\n")
        self.error_buffer = lines.pop()
        if self.probe is None:
            for line in lines:
                if message := pan_storage_error(line.decode("utf-8", errors="replace")):
                    if self.closing:
                        self.failure = message
                    else:
                        self.engine_event.emit("storageError", message)

    def finish_probe(self, exit_code, exit_status):
        probe, self.probe = self.probe, None
        failure = self.failure
        try:
            if not self.closing and not failure:
                if exit_code or exit_status != QProcess.ExitStatus.NormalExit:
                    raise OSError("probe process did not exit successfully")
                directory = Path(probe.name)
                if read_tasks(directory / "tasks.json") or (directory / "tasks.json.tmp").exists():
                    raise ValueError("incomplete task snapshot")
        except (OSError, ValueError):
            failure = PAN_STORAGE_ERROR
        finally:
            try:
                probe.cleanup()
            except OSError:
                failure = failure or PAN_STORAGE_ERROR
        if self.closing or failure:
            self.stopped.emit(failure)
        else:
            QTimer.singleShot(0, self, self.start_live)

    def start_live(self):
        if not self.closing and not self.running:
            self.error_buffer = b""
            self.launch(self.data_dir, self.download_dir)

    def shutdown(self):
        if self.closing:
            return
        self.closing = True
        if not self.running:
            return
        self.callbacks.clear()
        if self.online:
            self.write(0, "shutdown", {})
        self.process.closeWriteChannel()
        self.deadline.start(15_000)

    def process_deadline(self):
        self.failure = "网盘引擎退出超时。" if self.closing else "网盘引擎启动超时。"
        self.process.kill()

    def process_error(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            self.failure = "无法启动网盘引擎，请先运行 setup.ps1。"
            self.process_finished(1, QProcess.ExitStatus.CrashExit)

    def process_finished(self, exit_code, exit_status):
        self.read_messages()
        self.read_errors()
        self.deadline.stop()
        if self.probe is not None:
            self.finish_probe(exit_code, exit_status)
            return
        self.online = False
        failure = self.failure
        if not failure and not (self.closing and exit_code == 0 and exit_status == QProcess.ExitStatus.NormalExit):
            failure = "网盘引擎已退出，可以重新连接。"
        callbacks, self.callbacks = self.callbacks, {}
        for callback in callbacks.values():
            callback(None, failure)
        self.stopped.emit(failure)
