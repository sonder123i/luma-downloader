"""Only static labels can cross the diagnostic/clipboard boundary."""

_OPERATIONS = {
    "download": "视频", "download_audio": "音频", "download_clip": "片段",
    "download_cover": "封面", "download_subtitle": "字幕", "download_danmaku": "弹幕",
    "download_web_media": "网页媒体",
}
# Brackets distinguish native file errors from HTTP codes and socket errors.
# Match before generic site refusals such as "拒绝访问".
_FILE_RULES = (
    (("[winerror 32]", "[winerror 33]"), "文件占用", "请关闭正在使用该文件的程序，再手动重试。"),
    (("[winerror 5]", "[errno 13]"), "写入受限", "请检查文件和保存目录的访问权限，或更换目录。"),
    (("[winerror 39]", "[winerror 112]", "[errno 28]"), "存储空间", "清理空间或更换保存目录后重试。"),
)
_RULES = (
    (("空间不足", "磁盘已满", "no space left", "disk full", "enospc"), "存储空间", "清理空间或更换保存目录后重试。"),
    (("http 429", "429 too many", "频繁", "限流", "too many requests"), "请求受限", "请稍后重试，避免连续提交。"),
    (("登录", "http 401", "unauthorized", "未授权"), "登录或权限", "请检查登录状态和访问权限后重试。"),
    (("写入失败", "permission denied", "目录不可写"), "写入受限", "请检查保存目录的写入权限。"),
    (("链接过期", "地址已失效", "重新解析"), "资源失效", "请重新解析原链接，确认资源仍可用。"),
)


# Static messages only. Specific refusals win over generic "check network/login" text.
_VIDEO_RULES = (
    (("验证码", "风控", "安全验证", "risk control", "captcha", "http 412"), "安全验证", "请在站点完成验证，稍后手动重试。"),
    (("请求频率", "请求受限", "限制了请求", "http 429", "限流", "频繁", "too many requests"), "请求受限", "请稍后手动重试，避免连续提交。"),
    (("视频号任务", "元宝", "重新授权解析"), "视频号授权", "单独重试，在元宝窗口核对作品并确认授权。"),
    (("网页视频地址",), "网页辅助", "重新打开网页辅助，核对并选择这条作品。"),
    (("drm", "受保护内容"), "内容保护", "仅支持站点允许保存的普通视频。"),
    (("当前地区", "地区限制", "geo-restricted"), "地区限制", "请在原站核对当前地区的可用范围。"),
    (("已移除", "已删除", "没有找到这个视频", "分 p 不存在", "http 404"), "资源不存在", "请核对作品及分 P 是否仍然可用。"),
    (("大会员", "会员权限", "会员专享", "vip only", "members-only"), "会员权限", "请核对账号权益，或重新解析并选择可用画质。"),
    (("会话已失效", "cookie 过期", "cookie已过期", "cookie expired", "登录态已过期", "cookies have expired"), "会话失效", "请重新登录或导入有效会话后重试。"),
    (("未登录", "需要登录", "login required"), "未登录", "请登录有权限的账号后重试。"),
    (("http 403", "访问受限", "拒绝访问", "当前不可访问", "forbidden"), "访问受限", "请先在原站确认访问权限，再重新解析分享链接。"),
    (("所选编码", "所选清晰度", "可用的视频格式", "画质上限内"), "画质不可用", "请重新解析，选择自动最佳或恢复默认编码。"),
    (("播放地址已过期", "http 410"), "资源失效", "请重新解析原作品，核对分集与画质。"),
    (("无法写入保存目录", "目录不可写", "写入失败"), "写入受限", "请检查保存目录的写入权限。"),
    (("证书", "安全连接"), "安全连接", "检查系统时间和网络证书后手动重试。"),
)
# A nested network failure must not hide a reason requiring manual recovery.
_NETWORK_RULES = (
    (("超时", "timeout", "timed out", "网络", "连接失败"), "网络连接", "请检查网络连接后重试。"),
)
_VIDEO_NETWORK_RULES = (
    (("http 408", "http 500", "http 502", "http 503", "http 504", "connection reset"), "网络连接", "网络或站点暂时不可用，稍后重试。"),
)
_COMMON_RULES = _FILE_RULES + _RULES + _NETWORK_RULES
_LOCAL_RULES = _FILE_RULES + _VIDEO_RULES + _RULES + _VIDEO_NETWORK_RULES + _NETWORK_RULES

ACCOUNT_ERRORS = {"登录或权限", "未登录", "会话失效", "会员权限"}
MANUAL_ERRORS = ACCOUNT_ERRORS | {"文件占用", "存储空间", "写入受限", "安全验证", "请求受限", "内容保护", "地区限制", "资源不存在",
                                   "访问受限", "画质不可用", "资源失效", "安全连接", "视频号授权", "网页辅助"}


def classify(task):
    if not isinstance(task, dict) or task.get("status") != "failed":
        return "", ""
    error = task.get("error")
    if isinstance(error, dict):
        error = error.get("message")
    text = error[:2048].casefold() if isinstance(error, str) else ""
    # urllib formats HTTPError as "HTTP Error 404: Not Found".
    text = text.replace("http error ", "http ")
    category, hint = "未分类", "请确认资源仍可访问，再重试。"
    rules = _LOCAL_RULES if task.get("provider", "video") == "video" else _COMMON_RULES
    for tokens, label, suggestion in rules:
        if any(token in text for token in tokens):
            category, hint = label, suggestion
            break
    return category, hint


def failure_help(task):
    category, hint = classify(task)
    if not category:
        return "", ""
    kind = "网盘或其他来源"
    if task.get("provider") == "video":
        operation = task.get("operation", "download")
        kind = "本地 · " + (_OPERATIONS.get(operation, "媒体") if isinstance(operation, str) else "媒体")
    return hint, f"任务类型 {kind}    状态 失败    可能原因 {category}"
