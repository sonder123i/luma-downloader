"""Bilibili batch settings. Resolve languages independently after refreshing each part."""
from . import bilibili, subtitle_download, web_media

LANGUAGES = {"zh": "中文（简体优先）", "zh-Hant": "中文（繁体优先）",
             "en": "英文", "ja": "日文", "any": "任意语言（人工优先）"}


def supported(url):
    try:
        return bilibili.video_ref(url) is not None
    except bilibili.PartError:
        return False


def preference(track, url):
    if (isinstance(track, dict) and set(track) == {"bili_preference"}
            and isinstance(track["bili_preference"], str)
            and track["bili_preference"] in LANGUAGES and supported(url)):
        return dict(track)
    return None


def resolve(info, track, url):
    if not preference(track, url):
        return track
    wanted = track["bili_preference"]
    choices = []
    for i, t in enumerate(subtitle_download.subtitle_tracks(info)):
        language = t["language"].lower().replace("_", "-")
        ai = language.startswith("ai-")
        language = language.removeprefix("ai-")
        base = language.split("-")[0]
        if wanted != "any" and base != wanted.split("-")[0]:
            continue
        traditional = any(code in language.split("-") for code in ("hant", "tw", "hk", "mo"))
        mismatch = base == "zh" and wanted != "any" and traditional != (wanted == "zh-Hant")
        choices.append((ai or t["kind"] == "automatic", mismatch, i, t))
    if not choices:
        raise web_media.WebMediaError(
            f"该分 P 没有可用的{LANGUAGES[wanted]}字幕，请检查字幕语言或登录状态。")
    picked = min(choices)[-1]
    return dict(kind=picked["kind"], language=picked["language"])


def options(settings, url):
    if not settings or not supported(url):
        return {}
    result, attachments = {}, {}
    if settings.get("codec"):
        result["video_codec"] = settings["codec"]
    if settings.get("skip"):
        result["skip_existing"] = True
    if settings.get("cover"):
        attachments["download_cover"] = True
    if settings.get("audio"):
        attachments["download_original_audio"] = True
    if settings.get("language"):
        attachments["download_subtitle"] = dict(bili_preference=settings["language"])
        if settings.get("embed"):
            result["embed"] = True
    if settings.get("danmaku"):
        attachments["download_danmaku"] = True
        if settings["danmaku"] != "xml":
            result["area"] = settings["danmaku"]
    if attachments:
        result["attachments"] = attachments
    return result


def edit(page):
    from PySide6.QtWidgets import (QDialog, QFormLayout, QComboBox, QCheckBox,
                                   QDialogButtonBox, QLabel)
    from . import video_output, danmaku_ass
    dialog = QDialog(page)
    dialog.setWindowTitle("B 站批量下载设置")
    layout = QFormLayout(dialog)
    layout.addRow(QLabel("适用于勾选的分 P、合集、主页、收藏夹，以及“全部加入队列”中的 B 站视频。"))
    fields = {}

    def combo(key, title, choices):
        widget = QComboBox()
        widget.setObjectName(key)
        for value, label in choices:
            widget.addItem(label, value)
        if page.bili_settings.get(key):
            widget.setCurrentIndex(max(0, widget.findData(page.bili_settings[key])))
        layout.addRow(title, widget)
        fields[key] = widget
        return widget

    def flag(key, text):
        widget = QCheckBox(text)
        widget.setObjectName(key)
        widget.setChecked(page.bili_settings.get(key, False))
        layout.addRow(widget)
        fields[key] = widget
        return widget

    combo("codec", "视频编码", [(None, "自动选择")] + [(k, v[0]) for k,v in video_output.CODECS.items()])
    layout.addRow(QLabel("沿用结果区的画质上限。指定编码不可用时，该视频会报错。"))
    lang = combo("language", "逐集字幕", [(None, "不下载")] + list(LANGUAGES.items()))
    embed = flag("embed", "封装为带字幕的 MKV（保留原视频）")
    embed.setEnabled(lang.currentIndex() > 0)
    lang.currentIndexChanged.connect(lambda i: embed.setEnabled(i > 0))
    combo("danmaku", "弹幕", [(None, "不下载"), ("xml", "原始 XML")] +
          [(a, f"ASS · 显示区域 {a}%") for a in danmaku_ass.AREAS])
    flag("cover", "附封面")
    flag("audio", "另存原音轨（独立下载，不转码）")
    flag("skip", "跳过已校验且设置匹配的主视频")
    layout.addRow(QLabel("附件独立入队。缺少字幕时该字幕任务会失败，主视频仍可下载。"))
    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
    buttons.button(QDialogButtonBox.StandardButton.Ok).setText("应用")
    buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    layout.addRow(buttons)
    try:
        if dialog.exec() == QDialog.DialogCode.Accepted:
            values = {k: (w.currentData() if isinstance(w, QComboBox) else w.isEnabled() and w.isChecked())
                      for k, w in fields.items()}
            page.bili_settings = {k: v for k, v in values.items() if v}
            page.bili_button.setText("B 站批量设置" + (" · 已启用" if page.bili_settings else ""))
    finally:
        dialog.deleteLater()
