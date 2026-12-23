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

