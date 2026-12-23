"""One anonymous post lookup per preview dialog. Only decoded pixels leave the worker."""
import json
import os
import sys
from collections import OrderedDict

from . import bilibili_opus, douyin_gallery, kuaishou_gallery, x_gallery, instagram_gallery, xiaohongshu_gallery
from .cover_download import fetch_image
from .preview_worker import thumbnail

SITES = {"gallery": douyin_gallery, "kuaishou": kuaishou_gallery,
         "x": x_gallery, "instagram": instagram_gallery, "xiaohongshu": xiaohongshu_gallery,
         "bilibili": bilibili_opus}


def resolve(request):
    site = SITES[request["site"]]
    ref = site.gallery_ref(request["url"])
    if ref is None:
        raise ValueError("invalid post")
    if site is instagram_gallery:
        post = site._product(ref.post_id)
        site._check_identity(post, ref.post_id)
        _, rows, _ = site._read(post, ref.post_id, posters=True)
    elif site is x_gallery:
        _, rows, _ = site._read(site._status(ref.post_id), ref.post_id, posters=True)
    elif site is xiaohongshu_gallery:
        context = site._require_context(request.get("context_url"), ref.post_id)
        _, rows = site._read_gallery(ref, context)
    else:
        _, rows = site._read_gallery(ref)
    allowed = site._allowed_host if site is instagram_gallery else site._resource_host
    return targets(site, rows), allowed


def targets(site, rows):
    links = {}
    stills = {}
    for item in rows:
        token = item["selection"]
        if not site.is_selection(token) or not token.startswith(item["kind"] + "."):
            continue
        slot = token.split(".")[1]
        if item["kind"] == "image":
            links[token] = stills[slot] = item["url"]
        elif item["kind"] == "live" and slot in stills:
            links[token] = stills[slot]
        elif item["kind"] == "video" and item.get("poster"):
            links[token] = item["poster"]
    return links


class Images:
    def __init__(self, request):
        self.links, self.allowed = resolve(request)
        self.cache = OrderedDict()
        self.bytes = 0

    def render(self, token, large):
        url = self.links.get(token)
        if not url:
            return {}
        if url not in self.cache:
            body, ext = fetch_image(url, allowed=self.allowed)
            while self.cache and self.bytes + len(body) > 24 * 1024 * 1024:
                self.bytes -= len(self.cache.popitem(last=False)[1][0])
            self.cache[url] = body, ext
            self.bytes += len(body)
        self.cache.move_to_end(url)
        return thumbnail(*self.cache[url], edge=1024 if large else 256)


def main():
    print(json.dumps({"kind":"ready", "pid":os.getpid()}), flush=True)
    try:
        images = Images(json.loads(sys.stdin.buffer.readline(65536)))
        for line in sys.stdin.buffer:
            request = json.loads(line)
            try:
                pixels = images.render(request["selection"], request.get("large") is True)
            except Exception:
                pixels = {}
            print(json.dumps({"kind":"pixels", **pixels}), flush=True)
    except Exception:
        # No raw transport errors, URLs or share parameters in the response.
        return


if __name__ == "__main__":
    main()
