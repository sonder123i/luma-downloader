"""Node VM-level gate test for extension/background.js kind='files' branch."""
from __future__ import annotations

import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXT = ROOT / "extension"


class ExtensionFilesJsGateTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "Node.js required")
    def test_background_files_branch_gates(self):
        script = r'''
const assert = require("node:assert/strict");
const fs = require("node:fs");
let handle, sent = [];
const importScripts = () => {};
const chrome = {
  runtime: {
    id: "self", getURL: p => p,
    onMessage: {addListener: fn => handle = fn},
    sendNativeMessage: async (host, data) => { sent.push({host, data}); return {status: "pending"}; },
  },
};
eval(fs.readFileSync("extension/pages.js", "utf8") + "\n" + fs.readFileSync("extension/background.js", "utf8"));
const sender = {id: "self", url: "popup.html"};
const base = {deliveryId: "c".repeat(32), kind: "files", links: ["https://cdn.example.com/a.zip", "https://cdn.example.com/b.pdf"]};

// Reject wrong sender, extra fields, local URLs, credentials, sensitive params, >20 links
handle(base, {id: "other", url: "popup.html"}, assert.fail);
handle(base, {id: "self", url: "other.html"}, assert.fail);
for (const bad of [
  {...base, action: "enqueue"}, {...base, headers: {}}, {...base, kind: "other"},
  {...base, links: ["http://127.0.0.1/a.zip"]}, {...base, links: ["https://localhost/a.zip"]},
  {...base, links: ["https://u:p@example.com/a.zip"]}, {...base, links: ["https://example.com/a.zip?token=x"]},
  {...base, links: Array(21).fill(base.links[0])},
]) {
  let result;
  handle(bad, sender, r => result = r);
  assert.equal(result && result.status, "rejected");
}
assert.equal(sent.length, 0);

let p;
assert.equal(handle(base, sender, r => p = r), true);
assert.equal(sent.length, 1);
assert.deepEqual(sent[0].data, base);
'''
        subprocess.run(["node", "-e", script], cwd=str(ROOT), check=True, timeout=30)

    @unittest.skipUnless(shutil.which("node"), "Node.js required")
    def test_context_menus_and_badge_feedback(self):
        script = r'''
const assert = require("node:assert/strict");
const fs = require("node:fs");
let onInstalled, onClicked, sent = [], created = [], removed = 0;
let badge = {text: "", title: "", color: ""};
const importScripts = () => {};
const chrome = {
  runtime: {
    id: "self", getURL: p => p,
    onMessage: {addListener: () => {}},
    onInstalled: {addListener: fn => onInstalled = fn},
    sendNativeMessage: async (host, data) => { sent.push({host, data}); return {status: "pending"}; },
  },
  contextMenus: {
    removeAll: cb => { removed += 1; created = []; cb(); },
    create: spec => created.push(spec),
    onClicked: {addListener: fn => onClicked = fn},
  },
  action: {
    setBadgeText: ({text}) => badge.text = text,
    setTitle: ({title}) => badge.title = title,
    setBadgeBackgroundColor: ({color}) => badge.color = color,
  },
};
eval(fs.readFileSync("extension/pages.js", "utf8") + "\n" + fs.readFileSync("extension/background.js", "utf8"));
onInstalled();
assert.equal(removed, 1);
assert.deepEqual(created.map(c => c.id), ["luma-send-link", "luma-send-image", "luma-send-page"]);

(async () => {
  // Reject unsafe IPv6 / IPv4-mapped / link-local / CGNAT / secret query URLs without contacting native host.
  for (const unsafe of [
    "http://[fd00::1]/a.zip",
    "http://[::ffff:127.0.0.1]/a.zip",
    "http://169.254.169.254/latest/meta-data/",
    "http://100.64.0.1/internal.zip",
    "https://cdn.example.com/a.zip?token=secret",
  ]) {
    onClicked({menuItemId: "luma-send-link", linkUrl: unsafe}, {});
    assert.equal(sent.length, 0, unsafe);
    assert.equal(badge.text, "!", unsafe);
  }

  // Public work page sends standard page payload.
  onClicked({menuItemId: "luma-send-page", pageUrl: "https://www.bilibili.com/video/BV1xx411c7mD"}, {});
  await new Promise(r => setImmediate(r));
  assert.equal(sent.length, 1);
  assert.equal(sent[0].data.kind, undefined);
  assert.deepEqual(sent[0].data.links, ["https://www.bilibili.com/video/BV1xx411c7mD"]);
  assert.equal(badge.text, "OK");

  // Public image sends files payload.
  onClicked({menuItemId: "luma-send-image", srcUrl: "https://cdn.example.com/pic.png"}, {});
  await new Promise(r => setImmediate(r));
  assert.equal(sent.length, 2);
  assert.equal(sent[1].data.kind, "files");
  assert.deepEqual(sent[1].data.links, ["https://cdn.example.com/pic.png"]);
  assert.equal(badge.text, "OK");

  // Verify busy / offline / rejection feedback badges.
  let nextResp = {status: "busy"}, shouldReject = false;
  chrome.runtime.sendNativeMessage = async () => { if (shouldReject) throw new Error("boom"); return nextResp; };
  onClicked({menuItemId: "luma-send-link", linkUrl: "https://cdn.example.com/a.zip"}, {});
  await new Promise(r => setImmediate(r));
  assert.equal(badge.text, "!");
  nextResp = {status: "offline"};
  onClicked({menuItemId: "luma-send-link", linkUrl: "https://cdn.example.com/a.zip"}, {});
  await new Promise(r => setImmediate(r));
  assert.equal(badge.text, "×");
  shouldReject = true;
  onClicked({menuItemId: "luma-send-link", linkUrl: "https://cdn.example.com/a.zip"}, {});
  await new Promise(r => setImmediate(r));
  assert.equal(badge.text, "×");
})().catch(err => { console.error(err); process.exit(1); });
'''
        subprocess.run(["node", "-e", script], cwd=str(ROOT), check=True, timeout=30)


if __name__ == "__main__":
    unittest.main()
