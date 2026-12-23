"""Batch only explicit media selections, never transient CDN URLs."""
from collections import Counter, defaultdict
from pathlib import Path
from . import douyin_gallery, kuaishou_gallery, xiaohongshu_gallery, product_check

SITES = {"gallery": (douyin_gallery, "download_douyin_media"),
         "kuaishou": (kuaishou_gallery, "download_kuaishou_media"),
         "xiaohongshu": (xiaohongshu_gallery, "download_xiaohongshu_media")}
OPERATIONS = {op for _, op in SITES.values()}
LIMIT = 100


def eligible(entry):
    return (entry.get("mode") in SITES and entry.get("status") in {"ready", "queued"}
            and bool(entry.get("collection")))


def existing(tasks, directory):
    result = defaultdict(list)
    for task in tasks:
        op = task.get("operation")
        if op in OPERATIONS and task.get("saveDir") and Path(task["saveDir"]) == Path(directory):
            result[op, task.get("url")].append(task)
    return result


def classify(records, directory):
    for task in records:
        if task.get("status") in {"queued", "running", "paused", "cancelling"}:
            return "active"
    for task in records:
        path, stamp = task.get("filePath"), task.get("fileStamp")
        if (task.get("status") == "completed" and isinstance(path, str) and stamp
                and Path(path).parent == Path(directory) and product_check.fingerprint(path) == stamp):
            return "saved"
    return "missing"


def plan(entries, tasks, directory, choice):
    records = existing(tasks, directory)
    counts, seen, items = Counter(), set(), []
    for entry in entries:
        if not eligible(entry):
            continue
        site, op = SITES[entry["mode"]]
        for item in entry["collection"]:
            if choice == "checked":
                if item["index"] not in entry["checked_indexes"]:
                    continue
            elif choice != "all" and item["media_kind"] != choice:
                continue
            try:
                url = site.selection_url(entry["canonical_url"], item["selection"])
            except (douyin_gallery.GalleryError, kuaishou_gallery.KuaishouError,
                    xiaohongshu_gallery.GalleryError, KeyError, TypeError):
                counts["invalid"] += 1
                continue
            key = (op, url)
            if key in seen:
                counts["duplicate"] += 1
                continue
            seen.add(key)
            state = classify(records.get(key, ()), directory)
            counts[state] += 1
            if state == "missing" and len(items) < LIMIT:
                items.append((entry, item, op, url))
    return items, counts


def submit(page, items, directory):
    from . import gallery_bridge
    records = existing(page.video.tasks.values(), directory)
    added = failed = skipped = 0
    for entry, item, op, url in items[:LIMIT]:
        if classify(records.get((op, url), ()), directory) != "missing":
            skipped += 1
            continue
        task = page.video.enqueue(url=url, operation=op, directory=directory,
                                  name=page.collection_name(entry, item), height=None)
        idx = item["index"]
        if not task:
            entry["entry_states"][idx] = "failed"
            entry["checked_indexes"].add(idx)
            failed += 1
        else:
            records[op, url] = [task]
            entry["entry_states"][idx] = "done"
            entry["checked_indexes"].discard(idx)
            added += 1
            gallery_bridge.remember_task(page, entry, item, task)
            if entry.get("history_id"):
                page.history.bind(entry["history_id"], task["id"])
        done = sum(v == "done" for v in entry["entry_states"].values())
        entry["status"] = "queued" if done == len(entry["collection"]) else "ready"
        entry["message"] = f"本次解析已入队 {done}/{len(entry['collection'])} 项"
        if "failed" in entry["entry_states"].values():
            entry["message"] += "，有未加入项"
        page.set_row_status(entry, entry["message"])
    return added, failed, skipped


def choose(page):
    from PySide6.QtWidgets import QDialog, QVBoxLayout, QLabel, QComboBox, QDialogButtonBox
    if page.parsing or page.closing or not page.video.writable:
        return
    directory = page.directory.text()
    if not directory:
        return
    dialog = QDialog(page)
    dialog.setWindowTitle("图集批量补下")
    layout = QVBoxLayout(dialog)
    layout.addWidget(QLabel("范围为本次解析的抖音、快手、小红书图集"))
    box = QComboBox()
    for name, value in (("仅已勾选项","checked"), ("全部媒体","all"), ("仅图片","image"),
                        ("仅实况视频","live"), ("仅背景音乐","audio")):
        box.addItem(name, value)
    layout.addWidget(box)
    label = QLabel()
    layout.addWidget(label)
    layout.addWidget(QLabel("暂停任务请在队列恢复。旧记录缺少文件指纹时会重新下载。"))
    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
    ok = buttons.button(QDialogButtonBox.StandardButton.Ok)
    buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)
    items = []

    def refresh(*_):
        batch, c = plan(page.entries, page.video.tasks.values(), directory, box.currentData())
        items[:] = batch
        label.setText(f"待下载 {c['missing']} · 已保存 {c['saved']} · 队列中 {c['active']}\n"
                      f"重复 {c['duplicate']} · 无效 {c['invalid']} · 本批后剩余 {c['missing']-len(items)}")
        ok.setEnabled(bool(items))
        ok.setText(f"加入队列（{len(items)}）")

    box.currentIndexChanged.connect(refresh)
    refresh()
    try:
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        if (page.closing or page.parsing or page.directory.text() != directory or
                any(not any(e is row for e in page.entries) for row, *_ in items)):
            page.set_notice("解析结果或目录已变更，请重新选择。", error=True)
            return
        added, failed, skipped = submit(page, items, directory)
        current = page.selected_entry()
        if current:
            page.show_detail(current)
        text = f"图集已加入 {added} 项，跳过 {skipped} 项，失败 {failed} 项。"
        if failed:
            text += page.video.error or "请检查保存目录。"
        page.set_notice(text, error=bool(failed))
    finally:
        dialog.deleteLater()
