importScripts("pages.js");

chrome.runtime.onMessage.addListener((message, sender, reply) => {
  if (sender.id !== chrome.runtime.id || sender.url !== chrome.runtime.getURL("popup.html")) return;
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
