"""Speed sampler, file category rules and optional browser takeover policy (E06/E07).

Pure Python (no Qt dependency) so rules and curve semantics are unit-testable and
mirrored cleanly on Android.
"""
from __future__ import annotations

from collections import deque


def format_size(n: int | None) -> str:
    if n is None or n < 0:
        return "待定"
    units = ("B", "KB", "MB", "GB", "TB")
    val = float(n)
    for unit in units:
        if val < 1024 or unit == units[-1]:
            if unit == "B":
                return f"{int(val)} {unit}"
            return f"{val:.1f} {unit}"
        val /= 1024
    return "待定"


def format_speed(bps: float | int | None) -> str:
    if not bps or bps <= 0:
        return "0 KB/s"
    return format_size(int(bps)) + "/s"


def format_eta(seconds: float | None) -> str:
    if seconds is None or seconds < 0 or seconds > 86400 * 30:
        return "待定"
    s = int(seconds)
    if s < 60:
        return f"{s} 秒"
    if s < 3600:
        return f"{s // 60} 分 {s % 60} 秒"
    return f"{s // 3600} 小时 {(s % 3600) // 60} 分"


class SpeedSampler:
    """Bounded real-sample ring buffer; marks paused gaps explicitly."""

    def __init__(self, window: int = 120):
        self.window = max(10, min(int(window), 600))
        self._samples: deque = deque(maxlen=self.window)  # (bps, is_paused)

    def record(self, speed_bps: float, *, paused: bool = False, visible: bool = True) -> None:
        # When page is hidden we still bound memory via deque but caller records less often.
        val = max(0.0, float(speed_bps)) if not paused else 0.0
        self._samples.append((val, bool(paused)))

    def clear(self) -> None:
        self._samples.clear()

    def series(self) -> list[dict]:
        return [{"speed": round(s, 1), "paused": p} for s, p in self._samples]

    def peak(self) -> float:
        return max((s for s, _ in self._samples if s > 0), default=0.0)


class TakeoverPolicy:
    """Optional browser download handoff rules (default OFF).

    Handoff only happens after the host confirms a task was actually accepted;
    `should_takeover` only evaluates candidate rules, never performs handoff.
    """

    DEFAULT_EXTS = ("zip", "7z", "rar", "exe", "msi", "pdf", "iso", "dmg", "apk")

    def __init__(self, config: dict | None = None):
        cfg = dict(config or {})
        self.enabled = bool(cfg.get("enabled", False))
        self.paused_until = float(cfg.get("paused_until", 0))
        self.extensions = tuple(e.lower().lstrip(".") for e in cfg.get("extensions", self.DEFAULT_EXTS))
        self.min_bytes = int(cfg.get("min_bytes", 1024 * 1024))
        self.max_bytes = int(cfg.get("max_bytes", 0))  # 0 = unlimited
        self.allow_hosts = tuple(h.lower() for h in cfg.get("allow_hosts", ()))
        self.block_hosts = tuple(h.lower() for h in cfg.get("block_hosts", ()))
        self.skip_once_urls: set[str] = set(cfg.get("skip_once_urls", ()))

    def pause_for(self, seconds: float) -> None:
        import time
        self.paused_until = max(self.paused_until, time.time() + max(0, float(seconds)))

    def skip_once(self, url: str) -> None:
        self.skip_once_urls.add(url)

    def should_takeover(self, url: str, size: int | None = None) -> tuple[bool, str]:
        import time
        from urllib.parse import urlsplit
        if not self.enabled:
            return False, "下载接管未开启"
        if self.paused_until and time.time() < self.paused_until:
            return False, "下载接管已临时关闭"
        if url in self.skip_once_urls:
            self.skip_once_urls.discard(url)
            return False, "本次已跳过"
        p = urlsplit(url)
        host = (p.hostname or "").lower()
        ext = p.path.rsplit(".", 1)[-1].lower() if "." in p.path.rsplit("/", 1)[-1] else ""
        if any(host == b or host.endswith("." + b) for b in self.block_hosts):
            return False, "命中网站排除列表"
        if self.allow_hosts and not any(host == a or host.endswith("." + a) for a in self.allow_hosts):
            return False, "不在网站允许列表"
        if ext and self.extensions and ext not in self.extensions:
            return False, "不在指定文件类型内"
        if size is not None:
            if size < self.min_bytes:
                return False, "文件小于接管最小体积"
            if self.max_bytes and size > self.max_bytes:
                return False, "文件超过接管最大体积"
        return True, "符合接管规则"


def category_folder(save_dir: str, category: str, rules: dict | None = None) -> str:
    """Compute category subfolder only when rules map that category to one."""
    rules = rules or {}
    sub = rules.get(category) or rules.get("*") or ""
    return str(__import__("pathlib").Path(save_dir) / sub) if sub else str(save_dir)
