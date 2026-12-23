"""Validate persisted queue files and classify local storage failures."""

import json


PAN_STORAGE_ERROR = "网盘数据目录无法保存账号或任务。请检查目录写入权限或可用空间。"


def pan_storage_error(detail):
    text = (detail or "").lower()
    if "rename " in text or any(marker in text for marker in (
        "保存账号失败", "保存任务列表失败", "写入任务列表失败", "保存任务列表（退出）失败", "无法保存临时转存记录",
    )):
        return PAN_STORAGE_ERROR
    return ""


def read_tasks(path):
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict) or not isinstance(value.get("tasks"), list):
        raise ValueError("expected a task list")
    return value["tasks"]
