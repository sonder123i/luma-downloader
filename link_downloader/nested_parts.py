"""Expand a validated Bilibili submission into independent, canonical part rows."""
from . import bilibili
from .clip_download import duration_from_request


def expand(entry, selected, parts):
    ref = bilibili.video_ref(selected["url"])
    if not ref or not isinstance(parts, list) or not 1 <= len(parts) <= 10000:
        raise ValueError("无法确认分 P 列表，原选择已保留。")
    by_page = {}
    for item in parts:
        if not isinstance(item, dict):
            raise ValueError("分 P 数据异常。")
        n = item.get("page")
        if type(n) is not int or not 1 <= n <= 10000 or n in by_page:
            raise ValueError("分 P 序号无效或重复。")
        url = ref.canonical_url(n)
        if item.get("url") != url:
            raise ValueError("分 P 与当前投稿不匹配。")
        title = item.get("title")
        title = title.strip()[:160] if isinstance(title, str) else ""
        row = dict(title=f"P{n} · {selected['title']} · {title}".rstrip(" ·"), url=url,
                   expanded=True)
        duration = duration_from_request(item.get("duration_ms"))
        if duration:
            row["duration_ms"] = duration
        by_page[n] = row

    # Index keys change on insertion. Resolve every previous state by BV and P.
    def key(item):
        return bilibili.video_ref(item["url"]).canonical_url()

    original = entry["collection"]
    existing = {key(row): row for row in original}
    if len(existing) != len(original) or existing.get(key(selected)) is not selected:
        raise ValueError("合集已变化，请重新选择。")
    expanded_urls = {v["url"] for v in by_page.values()}
    if any(bilibili.video_ref(r["url"]).vid == ref.vid and key(r) not in expanded_urls
           for r in original):
        raise ValueError("原分 P 已不存在，未更改列表。")
    rows = []
    inserted = False
    for row in original:
        if bilibili.video_ref(row["url"]).vid != ref.vid:
            rows.append(dict(row))
        elif not inserted:
            rows.extend(by_page[n] for n in sorted(by_page))
            inserted = True
    checked, states = set(), {}
    for i, row in enumerate(rows, 1):
        row["index"] = i
        old = existing.get(key(row))
        if old is None:
            continue
        previous = old["index"]
        if previous in entry.get("checked_indexes", set()):
            checked.add(i)
        if previous in entry.get("entry_states", {}):
            states[i] = entry["entry_states"][previous]
    if entry.get("season") is original:
        entry["season"] = rows
    entry.update(collection=rows, checked_indexes=checked, entry_states=states)
    return len(by_page)
