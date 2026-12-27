"""Read-only checks for B4. Inputs are successful, in-memory samples only."""
from base64 import b64encode, urlsafe_b64encode
from hashlib import sha256
from io import BytesIO
from struct import unpack


def length(raw):
    """Pass stdout from a successful stat -c %s, never a fallback value."""
    if not raw or not raw.strip().isdigit():
        raise ValueError("missing size")
    return int(raw.strip())


def checkpoint(raw, url, size, total, etag, prefix_hex):
    """Direct HTTPS fixture with ASCII ETag, no redirect. No raw values logged."""
    if not raw or len(raw) >= 4096:
        return False
    stream = BytesIO(raw)

    def take(n):
        data = stream.read(n)
        if len(data) != n:
            raise EOFError
        return data

    def field():
        return take(unpack(">H", take(2))[0])

    try:
        source, tag = field(), field()
        declared, offset = unpack(">qq", take(16))
        target, digest = field(), field()
        expected = urlsafe_b64encode(sha256(url.encode()).digest()).rstrip(b"=")
        return (not stream.read() and source == expected == target
                and tag == etag.encode("ascii") and len(tag) >= 2 and tag[:1] == tag[-1:] == b'"'
                and declared == total and 0 < offset == size < total
                and len(prefix_hex) == 64 and digest == b64encode(bytes.fromhex(prefix_hex)))
    except (EOFError, ValueError):
        return False


def stable_wait(samples):
    """(monotonic seconds, default network absent, status, primary bytes)."""
    if len(samples) < 2:
        return False
    start, _, _, size = samples[0]
    return (type(size) is int and size > 0 and samples[-1][0] - start >= 5
            and all(0 < b[0] - a[0] <= 2 for a, b in zip(samples, samples[1:]))
            and all(absent is True and state == "waiting" and n == size
                    for _, absent, state, n in samples))


if __name__ == "__main__":
    from struct import pack

    def utf(data):
        return pack(">H", len(data)) + data

    key = utf(urlsafe_b64encode(sha256(b"url").digest()).rstrip(b"="))
    part = sha256(b"abc")
    meta = key + utf(b'"v"') + pack(">qq", 9, 3) + key + utf(b64encode(part.digest()))
    args = ("url", 3, 9, '"v"', part.hexdigest())
    assert checkpoint(meta, *args)
    assert not any(checkpoint(meta[:i], *args) for i in range(len(meta)))
    assert not checkpoint(meta, "url", 0, 9, '"v"', part.hexdigest())
    assert not checkpoint(meta, *args[:-1], "0" * 64)
    assert length(b"0") == 0
    try:
        length(b"")
    except ValueError:
        pass
    else:
        raise AssertionError("missing file counted as zero")
    series = [(i, True, "waiting", 12) for i in range(6)]
    assert stable_wait(series)
    assert not stable_wait(series[:5])
    assert not stable_wait([(0, True, "running", 5839519), (5, True, "running", 7502495)])
    for bad in [(2, False, "waiting", 12), (2, True, "waiting", 13), (2, True, "running", 12)]:
        assert not stable_wait(series[:2] + [bad] + series[3:])
    print("B4 evidence checks PASS")
