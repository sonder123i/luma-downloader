"""Public social-page media references. CDN addresses stay in the worker."""
import hashlib
import json
import re
from urllib.parse import urlsplit, urljoin, parse_qsl, urlencode, urlunsplit

MARKER = "#link-social="
TOKEN = re.compile(r"(audio|video)\.([0-9a-f]{64})")
CDNS = {
    "微博": ("weibocdn.com", "video.weibocdn.com", "weibocdn.cn", "video.sina.com.cn"),
    "微信公众号": ("mpvideo.qpic.cn", "mpaudio.qpic.cn", "res.wx.qq.com", "vweixinf.tc.qq.com"),
    "视频号": ("finder.video.qq.com", "finder.video.wechat.com", "mpvideo.qpic.cn"),
}
ROTATING = frozenset(("sign","signature","sig","ssig","token","expires","expire","expiry","auth_key",
                      "authkey","wssecret","wstime","timestamp","vkey","txsecret","txtime",
                      "x-signature","x-expires","access_token","auth_token"))


def page_key(page, site):
    if site not in CDNS or not isinstance(page, str) or len(page)>4096 or re.search(r"[\x00-\x20\\]",page):
        return None
    try:
        p = urlsplit(page)
        fields = parse_qsl(p.query, max_num_fields=64)
    except ValueError:
        return None
    if p.scheme != "https" or not p.hostname or p.netloc.lower() not in (p.hostname,p.hostname+":443"):
        return None
    allowed = {"微信公众号":{"__biz","mid","idx","sn"} if p.path=="/s" else set(),
               "微博":set(),"视频号":{"id","feedId","objectId"}}[site]
    query = {}
    for k,v in fields:
        if k in allowed:
            if k in query or not re.fullmatch(r"[0-9a-zA-Z_+=/-]{1,256}",v):
                return None
            query[k]=v
    if site=="微信公众号" and p.path=="/s" and not {"__biz","mid","idx"} <= query.keys():
        return None
    return urlunsplit(("https",p.hostname,p.path,urlencode(sorted(query.items())),""))


def valid(ref, page, kind, site):
    if not isinstance(ref,str) or MARKER not in ref:
        return False
    key, token = ref.split(MARKER,1)
    match = TOKEN.fullmatch(token)
    return bool(match and match[1]==kind and key==page_key(page,site))


def candidate(raw, base, kind, site, key, extensions):
    if not key or not isinstance(raw,str) or len(raw)>8192 or re.search(r"[\x00-\x20\\]", raw):
        return None
    try:
        p = urlsplit(urljoin(base,raw))
        host = p.hostname
        if (p.scheme!="https" or not host or p.netloc.lower() not in (host,host+":443")
                or p.fragment or not p.path.isascii() or not p.query.isascii()):
            return None
        if host!=urlsplit(key).hostname and not any(host==d or host.endswith("."+d) for d in CDNS[site]):
            return None
        if not re.fullmatch(r"[a-z0-9.-]+",host) or ".." in host:
            return None
        ext = p.path.rsplit("/",1)[-1].rpartition(".")[2].lower()
        leaf = p.path.rsplit("/",1)[-1]
        if "." in leaf:
            if ext not in extensions[kind]:
                return None
        elif not leaf or not (host != urlsplit(key).hostname or
                              (site=="微信公众号" and kind=="audio" and p.path=="/mp/voice")):
            return None
        pairs = parse_qsl(p.query, keep_blank_values=True, max_num_fields=80)
    except (ValueError,UnicodeError):
        return None
    stable = sorted((k,v) for k,v in pairs if k.lower() not in ROTATING)
    if "." not in leaf and not stable and (len(p.path)<12 or p.path=="/mp/voice"):
        return None
    if any(k.lower() in ("decryptkey","encryptkey","drm","decodekey","encfilekey") for k,v in pairs):
        return None
    identity = json.dumps([host,p.path,stable],ensure_ascii=True).encode()
    digest = hashlib.sha256(identity).hexdigest()
    return key+MARKER+kind+"."+digest, p.geturl()


def structured(text):
    """Read only explicit contentUrl declarations. Never interpret script code."""
    try:
        root = json.loads(text)
    except (ValueError,RecursionError):
        return []
    result, stack = [], [root]
    for _ in range(2048):
        if not stack:
            break
        item = stack.pop()
        if isinstance(item,list):
            stack.extend(reversed(item[:2048]))
        elif isinstance(item,dict):
            t = item.get("@type")
            if t in ("VideoObject","AudioObject") and isinstance(item.get("contentUrl"),str):
                name = item.get("name")
                result.append(("video" if t=="VideoObject" else "audio",item["contentUrl"],
                               name if isinstance(name,str) else ""))
            for k in ("@graph","mainEntity","video","audio","associatedMedia"):
                if k in item:
                    stack.append(item[k])
    return result
