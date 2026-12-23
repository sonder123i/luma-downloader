const pages = document.querySelector("#pages");
const send = document.querySelector("#send");
const cancel = document.querySelector("#cancel");
const choices = document.querySelector("#choices");
const statusText = document.querySelector("#status");
const labels = {
  pending: "已送达。请在工作台导入预览或忽略，尚未下载。",
  consumed: "这次投递已处理，请查看工作台。",
  cancelled: "工作台已忽略这次投递。",
  busy: "请先在工作台处理上一次投递。",
  rejected: "仅支持哔哩哔哩、抖音、快手、小红书和 YouTube 的公开作品页，请检查链接及附加参数。",
  offline: "工作台未运行或未启用浏览器接收。",
  unavailable: "无法确认送达。请检查本机桥和工作台，再重试。"
};
let deliveryId, links;
choices.onchange = () => {
  links = Array.from(choices.querySelectorAll(":checked"), box => box.value);
  deliveryId = crypto.randomUUID().replaceAll("-", "");
  send.disabled = !links.length;
  cancel.textContent = "取消";
  statusText.textContent = "仅发送所列链接。下载需在工作台确认。";
};
pages.oninput = () => {
  choices.replaceChildren();
  const lines = pages.value.split("\n").map(line => line.trim()).filter(Boolean);
  if (lines.length > 20 || !lines.every(publicPage)) {
    send.disabled = true;
    statusText.textContent = lines.length > 20 ? "一次最多发送 20 条。" : labels.rejected;
    return;
  }
  for (const line of new Set(lines)) {
    const box = document.createElement("input");
    box.type = "checkbox";
    box.checked = true;
    box.value = line;
    const label = document.createElement("label");
    label.append(box, line);
    choices.append(label);
  }
  choices.hidden = lines.length < 2;
  choices.onchange();
};
cancel.onclick = () => window.close();
send.onclick = async () => {
  choices.inert = true;
  send.disabled = pages.disabled = cancel.disabled = true;
  statusText.textContent = "正在联系工作台…";
  let status;
  try {
    ({status} = await chrome.runtime.sendMessage({deliveryId, links}));
  } catch {
    status = "unavailable";
  }
  statusText.textContent = Object.hasOwn(labels, status) ? labels[status] : labels.unavailable;
  cancel.disabled = pages.disabled = false;
  choices.inert = false;
  send.disabled = ["pending", "consumed", "cancelled"].includes(status);
  cancel.textContent = "关闭";
};
chrome.tabs.query({active: true, currentWindow: true}).then(([tab]) => {
  if (pages.value) return;
  if (publicPage(tab?.url)) {
    pages.value = tab.url;
    pages.oninput();
  } else statusText.textContent = labels.rejected;
});
