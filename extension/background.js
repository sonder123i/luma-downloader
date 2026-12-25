importScripts("pages.js");

const MENU_TITLES = {
  "luma-send-link": "发送到微光下载器",
  "luma-send-image": "用微光下载此图片",
  "luma-send-page": "发送当前页到微光预览",
};

function makeDeliveryId() {
  if (globalThis.crypto && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID().replaceAll("-", "");
  }
  const bytes = new Uint8Array(16);
  crypto.getRandomValues(bytes);
  return Array.from(bytes, b => b.toString(16).padStart(2, "0")).join("");
}

function setFeedbackBadge(text, title, color = "#000000") {
  if (!chrome.action) return;
  try {
    chrome.action.setBadgeBackgroundColor?.({color});
    chrome.action.setBadgeText?.({text});
    chrome.action.setTitle?.({title});
  } catch { /* ignore on partial environments */ }
}

function registerContextMenus() {
  if (!chrome.contextMenus) return;
  const ignoreLastError = () => { void chrome.runtime?.lastError; };
  const createAll = () => {
    chrome.contextMenus.create({id: "luma-send-link", title: MENU_TITLES["luma-send-link"], contexts: ["link"]}, ignoreLastError);
    chrome.contextMenus.create({id: "luma-send-image", title: MENU_TITLES["luma-send-image"], contexts: ["image"]}, ignoreLastError);
    chrome.contextMenus.create({id: "luma-send-page", title: MENU_TITLES["luma-send-page"], contexts: ["page"]}, ignoreLastError);
  };
  if (typeof chrome.contextMenus.removeAll === "function") {
    chrome.contextMenus.removeAll(createAll);
  } else {
    createAll();
  }
}

if (chrome.runtime?.onInstalled) {
  chrome.runtime.onInstalled.addListener(registerContextMenus);
}

// Right-click delivery sends ONLY the explicitly clicked URL after local
// whitelist validation. Downloads always wait for user confirmation in Luma.
if (chrome.contextMenus?.onClicked) {
  chrome.contextMenus.onClicked.addListener((info, tab) => {
    let url = "";
    if (info.menuItemId === "luma-send-link") url = info.linkUrl || "";
    else if (info.menuItemId === "luma-send-image") url = info.srcUrl || "";
    else if (info.menuItemId === "luma-send-page") url = info.pageUrl || tab?.url || "";
    else return;

    const kind = classifyShareUrl(url);
    if (!kind) {
      setFeedbackBadge("!", "链接不受支持或含敏感参数，未发送。", "#b00020");
      return;
    }
    const payload = kind === "files"
      ? {deliveryId: makeDeliveryId(), kind: "files", links: [url]}
      : {deliveryId: makeDeliveryId(), links: [url]};
    chrome.runtime.sendNativeMessage("com.luma.downloader", payload).then(res => {
      const st = res && res.status;
      if (st === "pending" || st === "consumed") {
        setFeedbackBadge("OK", "已送达微光工作台，请确认下载。", "#000000");
      } else if (st === "busy") {
        setFeedbackBadge("!", "请先在微光工作台处理上一条投递。", "#8a5a00");
      } else if (st === "offline") {
        setFeedbackBadge("×", "微光未运行或未开启浏览器接收。", "#b00020");
      } else {
        setFeedbackBadge("!", "无法确认送达，请检查微光工作台。", "#b00020");
      }
    }, () => {
      setFeedbackBadge("×", "微光未运行或本机桥不可用。", "#b00020");
    });
  });
}

// Only two exact message shapes are accepted from popup.html. No action verbs,
// headers, credentials or local paths can cross nativeMessaging.
chrome.runtime.onMessage.addListener((message, sender, reply) => {
  if (sender.id !== chrome.runtime.id || sender.url !== chrome.runtime.getURL("popup.html")) return;
  if (message && message.kind === "files") {
    const {deliveryId, kind, links} = message;
    if (Object.keys(message).length !== 3 || kind !== "files" || typeof deliveryId !== "string"
        || !/^[0-9a-f]{32}$/.test(deliveryId) || !Array.isArray(links)
        || !links.length || links.length > 20 || !links.every(publicFileUrl)) {
      reply({status: "rejected"});
      return;
    }
    chrome.runtime.sendNativeMessage("com.luma.downloader", {deliveryId, kind, links})
      .then(reply, () => reply({status: "unavailable"}));
    return true;
  }
  const {deliveryId, links} = message || {};
  if (!message || Object.keys(message).length !== 2 || typeof deliveryId !== "string"
      || !/^[0-9a-f]{32}$/.test(deliveryId) || !Array.isArray(links)
      || !links.length || links.length > 20 || !links.every(publicPage)) {
    reply({status: "rejected"});
    return;
  }
  chrome.runtime.sendNativeMessage("com.luma.downloader", {deliveryId, links})
    .then(reply, () => reply({status: "unavailable"}));
  return true;
});
