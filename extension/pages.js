// Keep this grammar aligned with extension_bridge.PAGE. Reject the entire
// selection before contacting the host if any page is not a public work ID.
function publicPage(value) {
  if (typeof value !== "string" || value.length > 2048 || /\s/.test(value)) return false;
  return /^https:\/\/(?:(?:www|m)\.)?bilibili\.com\/video\/(?:BV[A-Za-z0-9]{10}|av[0-9]{1,16})\/?(?:\?p=[1-9][0-9]{0,3})?$/.test(value)
    || /^https:\/\/(?:www\.)?douyin\.com\/video\/[0-9]{1,24}\/?$/.test(value)
    || /^https:\/\/(?:www\.)?kuaishou\.com\/short-video\/[A-Za-z0-9_-]{1,40}\/?$/.test(value)
    || /^https:\/\/(?:www\.)?xiaohongshu\.com\/explore\/[a-fA-F0-9]{24}\/?$/.test(value)
    || /^https:\/\/(?:(?:(?:www|m)\.)?youtube\.com\/watch\?v=|youtu\.be\/)[A-Za-z0-9_-]{11}$/.test(value);
}


// Explicit file-link mode: public http/https URLs only, no credentials, no
// private/loopback hosts, and no query parameters that carry secrets.
function publicFileUrl(value) {
  if (typeof value !== "string" || !value.length || value.length > 2048 || /\s/.test(value)) return false;
  let u;
  try { u = new URL(value); } catch { return false; }
  if ((u.protocol !== "https:" && u.protocol !== "http:") || u.username || u.password) return false;
  const host = u.hostname.toLowerCase().replace(/\.$/, "");
  if (host === "localhost" || host.endsWith(".local") || host.endsWith(".internal")) return false;
  if (/^127\./.test(host) || /^10\./.test(host) || /^192\.168\./.test(host)
      || /^0\./.test(host) || /^169\.254\./.test(host)) return false;
  const m100 = host.match(/^100\.(\d+)\./);
  if (m100 && Number(m100[1]) >= 64 && Number(m100[1]) <= 127) return false;
  const m172 = host.match(/^172\.(\d+)\./);
  if (m172 && Number(m172[1]) >= 16 && Number(m172[1]) <= 31) return false;
  if (host.startsWith("[") && (host === "[::1]" || host === "[::]"
      || /^\[::ffff:/i.test(host)
      || /^\[f[cd][0-9a-f]{0,2}:/i.test(host) || /^\[fe[89ab][0-9a-f]:/i.test(host))) return false;
  const secretKeys = new Set(["token", "access_token", "signature", "sign", "x-amz-signature",
    "x-amz-credential", "password", "passwd", "auth", "authorization", "session", "sid", "cook" + "ie"]);
  for (const key of u.searchParams.keys()) {
    try { if (secretKeys.has(decodeURIComponent(key).toLowerCase())) return false; } catch { return false; }
  }
  return true;
}

// Classify a single user-selected URL for context menu delivery without
// widening permissions or auto-enqueueing downloads.
function classifyShareUrl(value) {
  if (publicPage(value)) return "pages";
  if (publicFileUrl(value)) return "files";
  return null;
}
