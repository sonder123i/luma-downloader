"""Shared download error taxonomy (mirrored by Android ErrorMapper/GeneralDownload)."""
from __future__ import annotations


class DownloadError(Exception):
    """Structured download failure. ``detail`` is sanitized and safe to display."""

    def __init__(self, code: str, message: str = "", *, retryable: bool = False,
                 http_status: int | None = None, retry_after: float | None = None):
        super().__init__(message or code)
        self.code = code
        self.message = message or USER_MESSAGES.get(code, code)
        self.retryable = retryable
        self.http_status = http_status
        self.retry_after = retry_after

    @property
    def action(self) -> str:
        if self.code in ("checksum_mismatch", "resource_changed", "resume_incompatible", "range_untrusted"):
            return "restart_fresh"
        if self.code in ("auth_required", "http_status") and self.http_status in (401, 403, 404, 410):
            return "reauthorize" if self.http_status in (401, 403) else "check_url"
        if self.code in ("disk_full", "conflict"):
            return "change_location"
        if self.code == "network_blocked":
            return "check_network"
        return "retry" if self.retryable else "check_url"


USER_MESSAGES = {
    "invalid_url": "链接无效，请输入 http 或 https 文件地址。",
    "network_blocked": "目标地址未通过公网安全校验，已阻止访问。",
    "dns_failed": "域名解析失败，请检查网络或稍后重试。",
    "connect_failed": "无法连接服务器，请检查网络。",
    "timeout": "连接或读取超时，可稍后重试。",
    "http_status": "服务器返回错误状态。",
    "auth_required": "链接需要登录或授权已过期，请重新获取下载链接。",
    "rate_limited": "服务器限流中，请稍后重试。",
    "not_a_file": "目标返回的是网页而非文件，未按文件保存。",
    "range_untrusted": "服务器分段响应校验失败，已停止拼接以保护文件。",
    "resource_changed": "下载过程中文件在服务器上发生变化，已停止以免拼接错版本。",
    "resume_incompatible": "原有断点与当前资源不匹配，需要重新下载。",
    "checksum_mismatch": "文件完整性校验失败（SHA-256 不一致），未发布成品。",
    "disk_full": "磁盘可用空间不足。",
    "conflict": "目标位置已有同名文件且无法避让。",
    "cancelled": "已取消。",
    "paused": "已暂停。",
    "engine_unavailable": "所选下载引擎当前不可用。",
    "engine_crashed": "下载引擎进程异常退出，任务可安全恢复。",
    "rpc_lost": "与下载引擎的控制连接中断，正在核对任务归属。",
    "plan_missing": "保存目录无效或不可写。",
}


def from_http(status: int, retry_after: float | None = None) -> DownloadError:
    if status in (401, 403):
        return DownloadError("auth_required", http_status=status, retryable=False)
    if status == 429:
        return DownloadError("rate_limited", http_status=status, retryable=True, retry_after=retry_after)
    if status in (404, 410):
        return DownloadError("http_status", f"链接已失效（HTTP {status}）。", http_status=status)
    retryable = status in (408, 425, 500, 502, 503, 504) or status >= 500
    return DownloadError("http_status", f"服务器返回 HTTP {status}。", http_status=status,
                         retryable=retryable, retry_after=retry_after)
