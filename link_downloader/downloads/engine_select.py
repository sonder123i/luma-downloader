"""Engine registry and capability/policy-based selector (E02 / E04.4)."""
from __future__ import annotations

from .models import EngineCapabilities
from .transport import has_sensitive_context


class EngineRegistry:
    def __init__(self) -> None:
        self._engines: dict[str, object] = {}
        self._feature_enabled: dict[str, bool] = {}

    def register(self, engine, *, enabled: bool = True) -> None:
        caps: EngineCapabilities = engine.capabilities()
        self._engines[caps.engine_id] = engine
        self._feature_enabled.setdefault(caps.engine_id, bool(enabled))

    def unregister(self, engine_id: str) -> None:
        self._engines.pop(engine_id, None)
        self._feature_enabled.pop(engine_id, None)

    def set_enabled(self, engine_id: str, enabled: bool) -> None:
        if engine_id in self._feature_enabled:
            self._feature_enabled[engine_id] = bool(enabled)

    def is_enabled(self, engine_id: str) -> bool:
        return bool(self._feature_enabled.get(engine_id, False))

    def enabled_ids(self) -> list[str]:
        return [k for k in self._engines if self.is_enabled(k)]

    def get(self, engine_id: str):
        return self._engines.get(engine_id)

    def capabilities(self, engine_id: str) -> EngineCapabilities | None:
        e = self._engines.get(engine_id)
        return e.capabilities() if e is not None else None

    def list_capabilities(self) -> list[dict]:
        out = []
        for eid, engine in self._engines.items():
            caps = engine.capabilities().to_dict()
            caps["enabled"] = self.is_enabled(eid)
            out.append(caps)
        return sorted(out, key=lambda c: c["engine_id"])


def select_engine(preference: str, *, headers: dict | None, range_supported: bool,
                  size: int | None, resume_supported: bool, registry: EngineRegistry) -> tuple[str, str]:
    """Return ``(engine_id, reason)``.

    Sensitive contexts (Authorization / Referer) always stay on the native engine.
    aria2 auto-selection requires the user to have explicitly enabled it.
    """
    pref = preference or "auto"
    sensitive = has_sensitive_context(headers)
    aria_usable = (not sensitive and registry.get("aria2") is not None
                   and registry.is_enabled("aria2")
                   and registry.capabilities("aria2") is not None
                   and registry.capabilities("aria2").available)

    if pref == "aria2":
        if aria_usable:
            return "aria2", "用户选择 aria2 引擎（已验证无敏感请求上下文）。"
        if sensitive:
            return "native", "任务包含敏感请求上下文，保留在受信原生引擎。"
        return "native", "aria2 未启用或不可用，回退原生下载引擎。"

    # E01 admission C: aria2 is never auto-routed, even when its optional switch is enabled.
    return "native", "原生引擎（受信、支持断点与分段校验）。"
