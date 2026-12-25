const pages = document.querySelector("#pages");
const send = document.querySelector("#send");
const cancel = document.querySelector("#cancel");
const choices = document.querySelector("#choices");
const statusText = document.querySelector("#status");
const tabPages = document.querySelector("#tabPages");
const tabFiles = document.querySelector("#tabFiles");
const labelForPages = document.querySelector("#labelForPages");

let mode = "pages";
let deliveryId = null, links = [];

const labels = {
  pending: "已送达。请在工作台确认，尚未下载。",
  consumed: "这次投递已处理，请查看工作台。",
  cancelled: "工作台已忽略这次投递。",
  busy: "请先在工作台处理上一次投递。",
  rejectedPages: "仅支持哔哩哔哩、抖音、快手、小红书和 YouTube 的公开作品页。",
  rejectedFiles: "文件模式仅接受公开 http/https 直链（不支持内网地址、凭据或带敏感参数链接）。",
  offline: "微光未运行或未在「设置 → 浏览器接收」开启接收。请打开微光后重试。",
  unavailable: "无法确认送达。请检查本机桥和工作台，再重试。"
};

function newId() {
  return crypto.randomUUID().replaceAll("-", "");
}

function rebuildChoices() {
  choices.replaceChildren();
  const rawLines = pages.value.split("\n").map(line => line.trim()).filter(Boolean);
  const uniqueLines = [...new Set(rawLines)];
  const validFn = mode === "files" ? publicFileUrl : publicPage;
  if (uniqueLines.length > 20 || uniqueLines.length === 0 || !uniqueLines.every(validFn)) {
    send.disabled = true;
    statusText.textContent = uniqueLines.length > 20 ? "一次最多发送 20 条。" : (mode === "files" ? labels.rejectedFiles : labels.rejectedPages);
    choices.hidden = true;
    deliveryId = null;
    return;
  }
  for (const line of uniqueLines) {
    const box = document.createElement("input");
    box.type = "checkbox";
    box.checked = true;
    box.value = line;
    box.addEventListener("change", syncSelection);
    const label = document.createElement("label");
    label.append(box, document.createTextNode(" " + line));
    choices.append(label);
  }
  choices.hidden = uniqueLines.length < 2;
  syncSelection();
}

function syncSelection() {
  links = Array.from(choices.querySelectorAll(":checked"), box => box.value);
  deliveryId = newId();
  send.disabled = !links.length;
  cancel.textContent = "取消";
  statusText.textContent = mode === "files"
    ? `已选 ${links.length} 条文件链接，发送后仍需在工作台确认。`
    : "仅发送所列链接。下载需在工作台确认。";
}

function setMode(nextMode, keepText = false) {
  mode = nextMode;
  tabPages.setAttribute("aria-pressed", String(mode === "pages"));
  tabFiles.setAttribute("aria-pressed", String(mode === "files"));
  labelForPages.textContent = mode === "files"
    ? "粘贴普通文件 http/https 链接（可在浏览器右键发送或复制链接），每行一条"
    : "当前页或粘贴多条公开作品页，每行一条，最多 20 条";
  if (!keepText) pages.value = "";
  rebuildChoices();
  if (!keepText && mode === "pages") {
    statusText.textContent = "仅发送所列链接。下载需在工作台确认。";
  }
}

tabPages.onclick = () => setMode("pages", false);
tabFiles.onclick = () => setMode("files", false);

cancel.onclick = () => window.close();
pages.oninput = () => {
  const lines = pages.value.split("\n").map(line => line.trim()).filter(Boolean);
  if (mode === "pages" && lines.length > 0 && !lines.some(publicPage) && lines.every(publicFileUrl)) {
    setMode("files", true);
    return;
  }
  rebuildChoices();
};

chrome.action?.setBadgeText?.({text: ""});
chrome.action?.setTitle?.({title: "发送到微光工作台"});

send.onclick = async () => {
  choices.inert = true;
  send.disabled = pages.disabled = cancel.disabled = true;
  statusText.textContent = "正在联系微光…";
  const payload = mode === "files"
    ? {deliveryId, kind: "files", links}
    : {deliveryId, links};
  let status;
  try {
    const result = await chrome.runtime.sendMessage(payload);
    status = result && result.status;
  } catch {
    status = "offline";
  }
  if (status === "offline" || !status) {
    statusText.textContent = labels.offline;
  } else {
    statusText.textContent = Object.hasOwn(labels, status) ? labels[status] : labels.unavailable;
  }
  cancel.disabled = pages.disabled = false;
  choices.inert = false;
  send.disabled = ["pending", "consumed", "cancelled"].includes(status);
  cancel.textContent = "关闭";
};

chrome.tabs.query({active: true, currentWindow: true}).then(([tab]) => {
  if (pages.value || mode !== "pages") return;
  if (publicPage(tab?.url)) {
    pages.value = tab.url;
    rebuildChoices();
  } else {
    statusText.textContent = "当前标签页不是受支持的公开作品页。可切换到「文件下载链接」粘贴文件直链。";
  }
});
