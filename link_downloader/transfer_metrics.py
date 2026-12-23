"""Transient per-stream transfer measurements, never extractor metadata."""
import math


def metrics(data):
    if not isinstance(data, dict):
        return {}
    clean = {}
    for key in ("downloaded_bytes", "total_bytes", "total_bytes_estimate", "speed", "eta"):
        value = data.get(key)
        if type(value) in (int, float) and 0 <= value < 2**63:
            clean[key] = value
    if "total_bytes" in clean:
        clean.pop("total_bytes_estimate", None)
    return clean


def amount(value):
    for unit in ("B", "KiB", "MiB", "GiB", "TiB", "PiB", "EiB"):
        if value < 1024:
            return f"{value:.1f}".removesuffix(".0") + " " + unit
        value /= 1024


def describe(data):
    m = metrics(data)
    done = m.get("downloaded_bytes")
    total = m.get("total_bytes", m.get("total_bytes_estimate"))
    speed = m.get("speed")
    eta = m.get("eta")
    parts = []
    if total is not None:
        prefix = "约" if "total_bytes_estimate" in m else ""
        parts.append((amount(done) + " / " if done is not None else "总计 ") + prefix + amount(total))
    elif done is not None:
        parts.append("已下载 " + amount(done))
    if speed is not None:
        parts.append(amount(speed) + "/s")
    if eta is None and speed and done is not None and total is not None and total > done:
        eta = (total - done) / speed
    if eta is not None and eta < 2**63:
        minutes, seconds = divmod(math.ceil(eta), 60)
        hours, minutes = divmod(minutes, 60)
        parts.append(f"预计剩余 {hours:02}:{minutes:02}:{seconds:02}")
    return " · ".join(parts)
