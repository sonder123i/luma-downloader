"""Local input guards for the pinned engine's torrent provider."""
import base64
import hashlib
import json
import re
from pathlib import Path
from urllib.parse import parse_qsl

MAX_FILE = 32 << 20
INVALID = "种子文件无效或不支持。请选择有效的本地 BT v1 种子。"
V2 = "当前下载引擎不支持纯 BT v2，请使用带 BTIH 的磁力链接或 v1 种子。"
PRIVATE = "私有种子仅支持离线校验，未向下载引擎发送。"
BAD_MAGNET = "请单独粘贴一条包含有效 BTIH 的磁力链接。"


def _decode(data):
    """Bound nesting and total objects before handing an input to the engine."""
    pos = 0
    budget = 250000

    def read(depth):
        nonlocal pos, budget
        budget -= 1
        if depth > 32 or budget < 0:
            raise ValueError(INVALID)
        token = data[pos]
        if token in (100, 108):
            pos += 1
            result = {} if token == 100 else []
            while data[pos] != 101:
                item = read(depth + 1)
                if token == 100:
                    if not isinstance(item, bytes) or item in result:
                        raise ValueError(INVALID)
                    result[item] = read(depth + 1)
                else:
                    result.append(item)
            pos += 1
            return result
        if token == 105:
            end = data.index(b"e", pos + 1, pos + 23)
            raw = data[pos+1:end]
            if not re.fullmatch(rb"0|-?[1-9][0-9]*", raw):
                raise ValueError(INVALID)
            pos = end + 1
            return int(raw)
        colon = data.index(b":", pos, pos + 10)
        raw = data[pos:colon]
        if not re.fullmatch(rb"0|[1-9][0-9]*", raw):
            raise ValueError(INVALID)
        pos = colon + 1 + int(raw)
        if pos > len(data):
            raise ValueError(INVALID)
        return data[colon+1:pos]

    result = read(0)
    if pos != len(data):
        raise ValueError(INVALID)
    return result


def _component(value):
    name = value.decode("utf-8")
    if (not name or name.endswith((" ", ".")) or re.search(r'[\\/:*?"<>|\x00-\x1f]', name)
            or re.fullmatch(r"(?i:con|prn|aux|nul|com[1-9]|lpt[1-9])", name.split(".")[0])):
        raise ValueError(INVALID)
    return name.casefold()


def _read_metadata(path):
    try:
        if (path.suffix.lower() != ".torrent" or not path.is_absolute()
                or str(path).startswith("\\\\") or not path.is_file()
                or path.stat().st_size > MAX_FILE):
            raise ValueError(INVALID)
        with path.open("rb") as f:
            data = f.read(MAX_FILE + 1)
        if len(data) > MAX_FILE:
            raise ValueError(INVALID)
        info = _decode(data)[b"info"]
        if info.get(b"meta version")==2 and b"pieces" not in info:
            raise ValueError(V2)
        _component(info[b"name"])
        _component(info.get(b"name.utf-8", info[b"name"]))
        size = info[b"piece length"]
        pieces = info[b"pieces"]
        if type(size) is not int or size <= 0 or not isinstance(pieces, bytes):
            raise ValueError(INVALID)
        files = info.get(b"files", [info])
        if not isinstance(files, list) or (b"files" in info) == (b"length" in info):
            raise ValueError(INVALID)
        total, paths, folders = 0, set(), set()
        for item in files:
            length = item[b"length"]
            if type(length) is not int or length < 0 or b"l" in item.get(b"attr", b""):
                raise ValueError(INVALID)
            if b"files" in info:
                parts = item.get(b"path.utf-8", item[b"path"])
                if not isinstance(parts, list) or not parts:
                    raise ValueError(INVALID)
                raw = item[b"path"]
                if not isinstance(raw,list) or not raw:
                    raise ValueError(INVALID)
                for component in raw:
                    _component(component)
                key = tuple(map(_component, parts))
                if len(key)>128 or key in folders or any(key[:n] in paths for n in range(1,len(key))):
                    raise ValueError(INVALID)
                folders.update(key[:n] for n in range(1,len(key)))
                if key in paths:
                    raise ValueError(INVALID)
                paths.add(key)
            total += length
        if not 0 < total < 2**63 or len(pieces) != 20 * ((total + size - 1) // size):
            raise ValueError(INVALID)
        return info, hashlib.sha256(data).digest()
    except (OSError, IndexError, KeyError, TypeError, ValueError, AttributeError) as error:
        if str(error)==V2:
            raise ValueError(V2) from None
        raise ValueError(INVALID) from None


def inspect_file(path):
    return _read_metadata(path)[1]


def verify_local(path, destination, progress=None, expected=None):
    """Offline v1 piece verification. Destination is the actual file or bundle root."""
    info, identity = _read_metadata(path)
    if expected and identity.hex()!=expected:
        raise ValueError("种子已改变，请重新选择。")
    destination=Path(destination)
    if destination.is_symlink() or destination.is_junction():
        raise ValueError("请选择真实文件或目录。")
    root = destination.resolve(strict=True)
    size, hashes = info[b"piece length"], info[b"pieces"]
    index = used = processed = 0
    total=sum(item[b"length"] for item in info.get(b"files",[info]))
    digest = hashlib.sha1()
    for item in info.get(b"files", [info]):
        source = root
        if b"files" in info:
            for part in item.get(b"path.utf-8", item[b"path"]):
                source = source / part.decode("utf-8")
                if source.is_symlink() or source.is_junction():
                    raise ValueError("种子目录中包含链接，已停止校验。")
            if not source.resolve(strict=True).is_relative_to(root):
                raise ValueError("文件不在指定目录中。")
        if not source.is_file() or source.stat().st_size != item[b"length"]:
            raise ValueError("文件长度与种子不符。")
        stamp=source.stat()
        with source.open("rb") as stream:
            while chunk := stream.read(min(1024 * 1024, size - used)):
                digest.update(chunk)
                used += len(chunk)
                processed += len(chunk)
                if progress:
                    progress(processed,total)
                if used == size:
                    if digest.digest() != hashes[index:index+20]:
                        raise ValueError(f"第 {index // 20 + 1} 块校验失败。")
                    index += 20
                    digest, used = hashlib.sha1(), 0
        after=source.stat()
        if (stamp.st_size,stamp.st_mtime_ns,stamp.st_ino)!=(after.st_size,after.st_mtime_ns,after.st_ino):
            raise ValueError("校验期间文件已变动。")
    if used:
        if digest.digest() != hashes[index:index+20]:
            raise ValueError(f"第 {index // 20 + 1} 块校验失败。")
        index += 20
    if index != len(hashes):
        raise ValueError("文件分块数与种子不符。")
    return index // 20


def looks_like_bt(text):
    text=text.strip()
    return bool(text.lower().startswith(("magnet:","thunder://")) or text.strip('"').lower().endswith(".torrent")
                or re.fullmatch("[0-9a-fA-F]{40}",text))


def candidate(text):
    if text.lower().startswith("thunder://"):
        try:
            if len(text)>12000:
                raise ValueError
            encoded=text[10:]
            raw=base64.b64decode(encoded+"="*(-len(encoded)%4),validate=True).decode("utf-8")
            if not raw.startswith("AA") or not raw.endswith("ZZ"):
                raise ValueError
            text=raw[2:-2]
            if not text.lower().startswith("magnet:") and not re.fullmatch("[0-9a-fA-F]{40}",text):
                raise ValueError
        except (ValueError,UnicodeError):
            raise ValueError("仅支持封装磁力链接或 40 位 BTIH 的迅雷链接。") from None
    if re.fullmatch("[0-9a-fA-F]{40}",text):
        text="magnet:?xt=urn:btih:"+text.lower()
    if text.lower().startswith("magnet:"):
        if (not text.lower().startswith("magnet:?") or len(text) > 8192
                or re.search(r'[\s<>"#\x00-\x1f]', text) or text.lower().count("magnet:") != 1):
            raise ValueError(BAD_MAGNET)
        hashes = [v for k, v in parse_qsl(text[8:]) if k.lower() == "xt"]
        if len(hashes)==1 and hashes[0].lower().startswith("urn:btmh:"):
            raise ValueError(V2)
        if len(hashes) != 1 or not hashes[0].lower().startswith("urn:btih:"):
            raise ValueError(BAD_MAGNET)
        value = hashes[0][9:]
        if re.fullmatch("[a-zA-Z2-7]{32}", value):
            value = base64.b32decode(value.upper()).hex()
        if not re.fullmatch("[0-9a-fA-F]{40}", value) or not int(value, 16):
            raise ValueError(BAD_MAGNET)
        return ("magnet", text, value.lower())
    if not text.strip('"').lower().endswith(".torrent"):
        return None
    path = Path(text.strip('"'))
    if path.suffix.lower() == ".torrent" and path.is_absolute():
        info,identity=_read_metadata(path)
        if info.get(b"private",0)!=0:
            raise ValueError(PRIVATE)
        return ("file", str(path), identity)
    return None


def matched(expected, result):
    shares = result.get("shares") if isinstance(result, dict) else None
    if not expected or not isinstance(shares, list) or len(shares) != 1 or result.get("direct"):
        return None
    item = shares[0]
    kind, url, identity = expected
    if (not isinstance(item, dict) or item.get("provider") != "torrent"
            or item.get("url") != url or item.get("extra") != {"kind": kind}):
        return None
    if kind == "magnet" and item.get("id") != identity:
        return None
    if kind == "file":
        try:
            if inspect_file(Path(url)) != identity:
                return None
        except ValueError:
            return None
    return item


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="离线校验完整 BT v1 文件或目录")
    parser.add_argument("torrent", type=Path)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--identity")
    args = parser.parse_args()
    last=-1
    def report(done,total):
        global last
        pct=min(99,done*100//total)
        if args.identity and pct!=last:
            print(json.dumps({"pct":pct}),flush=True)
            last=pct
    try:
        verified = verify_local(args.torrent.absolute(), args.destination, report, args.identity)
    except (ValueError, OSError) as error:
        message=str(error) if isinstance(error,ValueError) else "无法读取完整文件，请检查路径和权限。"
        if args.identity:
            print(json.dumps({"error":message}),flush=True)
            raise SystemExit(1)
        parser.error(message)
    if args.identity:
        print(json.dumps({"verified":verified}),flush=True)
        raise SystemExit(0)
    print(f"已校验 {verified} 个分块，全部一致。")
