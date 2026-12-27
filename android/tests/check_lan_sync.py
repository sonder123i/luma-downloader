"""Real cross-platform Python LanSyncServer <-> Pure-JVM LanSync.java loopback check (v0.5 L06)."""
from __future__ import annotations

import hashlib
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from link_downloader.lan_sync.protocol import compute_signature  # noqa: E402
from link_downloader.lan_sync.server import LanSyncServer  # noqa: E402

SRC = ROOT / "android" / "src" / "app" / "link" / "mobile" / "LanSync.java"
FIXTURE = ROOT / "tests" / "fixtures" / "contracts" / "lan-sync-v1.json"

HARNESS = r"""
import app.link.mobile.LanSync;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

public class LanSyncChecks {
    private static int checks = 0;
    private static void eq(Object exp, Object act, String label) {
        checks++;
        if (exp == null ? act != null : !exp.equals(act)) {
            throw new AssertionError(label + ": expected=" + exp + " actual=" + act);
        }
    }
    private static void ok(boolean cond, String label) {
        checks++;
        if (!cond) throw new AssertionError(label);
    }

    public static void main(String[] args) throws Exception {
        String rawFx = Files.readString(Path.of(args[0]), StandardCharsets.UTF_8);
        String pySig = args[1];
        String host = args[2];
        int port = Integer.parseInt(args[3]);
        String pairCode = args[4];
        int tlsPort = Integer.parseInt(args[5]);
        String tlsCode = args[6];
        String tlsFp = args[7];

        // 0. Public HTTPS download URL safety and resolve failure classification (L07 -> local download)
        eq("https://upos-sz-mirrorcos.bilivideo.com/u.m4s?deadline=123",
           LanSync.safePublicHttpsDownloadUrl(" https://upos-sz-mirrorcos.bilivideo.com/u.m4s?deadline=123 "),
           "valid public https url accepted with trim");
        eq(null, LanSync.safePublicHttpsDownloadUrl("http://example.com/a.mp4"), "plain http rejected for local download");
        eq(null, LanSync.safePublicHttpsDownloadUrl("https://192.168.1.50/a.mp4"), "private ip rejected");
        eq(null, LanSync.safePublicHttpsDownloadUrl("https://127.0.0.1/a"), "loopback rejected");
        eq(null, LanSync.safePublicHttpsDownloadUrl("https://user:pw@example.com/a"), "userinfo rejected");
        eq(null, LanSync.safePublicHttpsDownloadUrl("https://example.com/a?token=abc"), "secret token query rejected");
        eq(null, LanSync.safePublicHttpsDownloadUrl(null), "null url rejected");
        eq(null, LanSync.safePublicHttpsDownloadUrl("https://2130706433/a"), "decimal integer loopback IP rejected");
        eq(null, LanSync.safePublicHttpsDownloadUrl("https://127.1/a"), "short 127.1 loopback IP rejected");
        eq(null, LanSync.safePublicHttpsDownloadUrl("https://0x7f000001/a"), "hex loopback IP rejected");
        eq(null, LanSync.safePublicHttpsDownloadUrl("https://0177.0.0.1/a"), "octal-style loopback IP rejected");
        var key = LanSync.directKey("HTTPS://EXAMPLE.ORG:443/v.mp4?f=1#section");
        eq(key, LanSync.directKey("https://example.org/v.mp4?f=1"), "host, default port and fragment normalized");
        ok(!key.equals(LanSync.directKey("https://example.org/v.mp4?f=2")), "different formats independent");
        ok(!key.equals(LanSync.directKey("https://example.org/V.mp4?f=1")), "path case significant");
        ok(!key.equals(LanSync.directKey("https://example.org:444/v.mp4?f=1")), "port significant");
        String timeoutMsg = LanSync.classifyResolveFailure(new java.net.SocketTimeoutException("Read timed out https://secret.example/x"));
        eq(65000, LanSync.readTimeoutMs("/v1/resolve"), "allow desktop inspect deadline");
        eq(15000, LanSync.readTimeoutMs("/v1/handoff"), "ordinary request deadline");
        ok(timeoutMsg.contains("65 秒") && timeoutMsg.contains("草稿已保留"), "timeout message clear: " + timeoutMsg);
        ok(!timeoutMsg.contains("secret.example"), "timeout message never leaks original url/message");
        ok(LanSync.classifyResolveFailure(new java.net.ConnectException("refused")).contains("无法连接"), "connect refused message");
        ok(LanSync.classifyResolveFailure(new javax.net.ssl.SSLHandshakeException("pin")).contains("TLS"), "ssl failure message");
        ok(LanSync.classifyResolveFailure(new RuntimeException("boom")).contains("可重试"), "generic failure retryable message");

        // 1. Shared LAN IP cases
        Matcher mIp = Pattern.compile("\\{\"ip\":\\s*\"([^\"]+)\",\\s*\"allowed\":\\s*(true|false)\\}").matcher(rawFx);
        int ipCount = 0;
        while (mIp.find()) {
            ipCount++;
            eq(Boolean.parseBoolean(mIp.group(2)), LanSync.isLanIp(mIp.group(1)), "lanIp:" + mIp.group(1));
        }
        ok(ipCount >= 15, "ipCount=" + ipCount);

        // 2. Shared URL cases
        Matcher mUrl = Pattern.compile("\\{\"url\":\\s*\"([^\"]+)\",\\s*\"allowed\":\\s*(true|false)\\}").matcher(rawFx);
        int urlCount = 0;
        while (mUrl.find()) {
            urlCount++;
            eq(Boolean.parseBoolean(mUrl.group(2)), LanSync.sanitizeHandoffUrl(mUrl.group(1)) != null, "url:" + mUrl.group(1));
        }
        ok(urlCount >= 8, "urlCount=" + urlCount);

        // 3. Shared filename cases
        Matcher mFn = Pattern.compile("\\{\"raw\":\\s*\"([^\"]+)\",\\s*\"expectedSafe\":\\s*\"([^\"]+)\"\\}").matcher(rawFx);
        int fnCount = 0;
        while (mFn.find()) {
            fnCount++;
            String rawName = mFn.group(1).replace("\\\\", "\\");
            eq(mFn.group(2), LanSync.sanitizeFilename(rawName), "fn:" + rawName);
        }
        ok(fnCount >= 6, "fnCount=" + fnCount);

        // 4. Cross-language exact HMAC-SHA256 parity against Python (v2 includes deviceId + metaDigest)
        String jSig = LanSync.computeSignature(
                "00112233445566778899aabbccddeeff00112233445566778899aabbccddeeff",
                "POST", "/v1/handoff", "android_12345678", "1767225600",
                "abcdef0123456789abcdef0123456789",
                "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
                ""
        );
        eq(pySig, jSig, "exact Python<->Java HMAC-SHA256");

        // 4b. Official RFC 7748 Section 6.1 X25519 vector in pure Java
        byte[] aPriv = hexToBytes("77076d0a7318a57d3c16c17251b26645df4c2f87ebc0992ab177fba51db92c2a");
        byte[] bPub = hexToBytes("de9edb7d7b7dc1b4d35b61c2ece435373f8343c85b78674dadfc7e146f882b4f");
        byte[] shared = LanSync.x25519(aPriv, bPub);
        eq("4a5d9d5ba4ce2de1728e3bf480350f25e07e21c947d19e3376f09b3c1e161742", bytesToHex(shared), "RFC 7748 X25519");

        // 5. Real HTTP loopback against Python LanSyncServer
        LanSync.Client client = new LanSync.Client(host, port, "android_12345678", "Test Android", "");
        LanSync.Client closed = new LanSync.Client(host, port, "android_stopped1", "Closed", "");
        closed.cancelActive();
        closed.cancelActive();
        try {
            closed.pairSecure(pairCode);
            throw new AssertionError("closed client began pairing");
        } catch (java.io.InterruptedIOException stopped) {
            ok(closed.getSessionKeyHex().isEmpty(), "no session on cancelled client");
        }
        try {
            closed.request("POST", "/v1/pair/confirm", new byte[0], null, false, null, null, "", null);
            throw new AssertionError("closed client started next phase");
        } catch (java.io.InterruptedIOException stopped) {
            ok(true, "no next request after disconnect");
        }
        // Public IP rejected by client constructor
        boolean rejectedPublic = false;
        try { new LanSync.Client("8.8.8.8", port, "android_12345678", "Bad", ""); }
        catch (IllegalArgumentException ex) { rejectedPublic = true; }
        ok(rejectedPublic, "client refuses public IP");

        // Wrong code fails serverProof check before confirm (never sends code on wire)
        eq(403, client.pairSecure("000000").status, "wrong pair code rejected by serverProof");
        // Valid one-time code -> 200 via X25519 + HKDF (NEVER returns sessionKey in JSON!)
        LanSync.HttpResult pr = client.pairSecure(pairCode);
        eq(200, pr.status, "valid X25519 pair code: " + pr.body);
        ok(!pr.body.contains("sessionKey"), "sessionKey NEVER sent on wire");
        ok(client.getSessionKeyHex().length() == 64, "sessionKey derived locally");
        // Reused code -> 403
        eq(403, client.pairSecure(pairCode).status, "reused code rejected");

        // Signed handoff -> 202 pending
        String fixedNonce = "0123456789abcdef0123456789abcdef";
        String fixedTs = String.valueOf(System.currentTimeMillis() / 1000L);
        LanSync.HttpResult hr = client.sendHandoffJson(
                "{\"links\":[\"https://www.bilibili.com/video/BV1xx411c7mD\"],\"mode\":\"video\"}",
                fixedNonce, fixedTs);
        eq(202, hr.status, "signed handoff accepted");
        // Replay same nonce -> 401
        eq(401, client.sendHandoffJson(
                "{\"links\":[\"https://www.bilibili.com/video/BV1xx411c7mD\"],\"mode\":\"video\"}",
                fixedNonce, fixedTs).status, "replayed nonce rejected");
        // Secret query URL rejected by server -> 400
        eq(400, client.sendHandoffJson(
                "{\"links\":[\"https://example.com/a.zip?token=leak\"],\"mode\":\"files\"}",
                null, null).status, "secret URL rejected");

        // Scrubbed config bundle -> 202
        eq(202, client.sendConfigJson(
                "{\"name\":\"PresetA\",\"cookie\":\"SENTINEL\",\"saveDir\":\"C:\\\\private\"}").status,
                "config bundle accepted");

        // Chunked resumable upload + GET offset check
        byte[] part1 = "LUMA-JAVA-".getBytes(StandardCharsets.UTF_8);
        byte[] part2 = "TO-PYTHON!".getBytes(StandardCharsets.UTF_8);
        byte[] full = new byte[part1.length + part2.length];
        System.arraycopy(part1, 0, full, 0, part1.length);
        System.arraycopy(part2, 0, full, part1.length, part2.length);
        String sha = LanSync.sha256Hex(full);
        LanSync.HttpResult u1 = client.putChunk("tr_jvm_001", "../跨端.cbz", 0, full.length, sha, part1);
        eq(200, u1.status, "chunk 1");
        LanSync.HttpResult qs = client.transferStatus("tr_jvm_001");
        eq(200, qs.status, "query status");
        ok(qs.body.contains("\"receivedBytes\": " + part1.length) || qs.body.contains("\"receivedBytes\":" + part1.length),
                "offset reported: " + qs.body);
        LanSync.HttpResult u2 = client.putChunk("tr_jvm_001", "../跨端.cbz", part1.length, full.length, sha, part2);
        eq(200, u2.status, "chunk 2");
        ok(u2.body.contains("\"completed\""), "transfer completed: " + u2.body);

        // Cancel removes .part
        eq(200, client.putChunk("tr_jvm_cancel", "tmp.cbz", 0, 100, sha, part1).status, "cancel chunk 1");
        eq(200, client.cancelTransfer("tr_jvm_cancel").status, "cancel transfer");

        // 6. PairingUri parsing + Real HTTPS/TLS certificate fingerprint pinning (v0.7)
        LanSync.PairingUri pUri = LanSync.parsePairingUri(
                "luma-lan://pair?v=2&host=192.168.1.20&port=54321&code=654321&id=desk_12345678&name=Luma%20PC&fp=" + tlsFp);
        eq("192.168.1.20", pUri.host, "uri host");
        eq(54321, pUri.port, "uri port");
        eq("654321", pUri.code, "uri code");
        eq("Luma PC", pUri.deviceName, "uri name");
        eq(tlsFp, pUri.tlsPinSha256, "uri fp");
        boolean rejectedBadUri = false;
        try { LanSync.parsePairingUri("luma-lan://pair?host=8.8.8.8&port=443&code=123456"); }
        catch (IllegalArgumentException ex) { rejectedBadUri = true; }
        ok(rejectedBadUri, "parsePairingUri rejects public IP");
        boolean rejectedBadFp = false;
        try { LanSync.parsePairingUri("luma-lan://pair?host=127.0.0.1&port=443&code=123456&fp=deadbeef"); }
        catch (IllegalArgumentException ex) { rejectedBadFp = true; }
        ok(rejectedBadFp, "parsePairingUri rejects short fp");

        // Wrong fingerprint MUST fail TLS handshake before sending HTTP bytes
        String badFp = (tlsFp.charAt(0) == '0' ? "1" : "0") + tlsFp.substring(1);
        LanSync.Client badTlsClient = new LanSync.Client(host, tlsPort, "android_tls_bad", "Bad Pin", "", badFp);
        boolean rejectedPin = false;
        try {
            badTlsClient.request("GET", "/v1/health", new byte[0], null, false, null, null, "", null);
        } catch (javax.net.ssl.SSLException ex) {
            rejectedPin = true;
        }
        ok(rejectedPin, "Java X509TrustManager rejects mismatched TLS pin");

        // Matching fingerprint succeeds over real HTTPS/TLS with X25519 + handoff + chunk upload
        LanSync.Client tlsClient = new LanSync.Client(host, tlsPort, "android_tls_ok01", "TLS Android", "", tlsFp);
        ok(tlsClient.isTlsEnabled(), "tlsClient enabled");
        LanSync.HttpResult tlsHealth = tlsClient.request("GET", "/v1/health", new byte[0], null, false, null, null, "", null);
        eq(200, tlsHealth.status, "TLS health 200");
        ok(tlsHealth.body.contains("\"tls\": true") || tlsHealth.body.contains("\"tls\":true"), "TLS health reports tls=true");
        LanSync.HttpResult tlsPair = tlsClient.pairSecure(tlsCode);
        eq(200, tlsPair.status, "TLS X25519 pair: " + tlsPair.body);
        eq(202, tlsClient.sendHandoffJson(
                "{\"links\":[\"https://www.bilibili.com/video/BV1xx411c7mD\"],\"mode\":\"video\"}",
                null, null).status, "TLS handoff accepted");
        LanSync.HttpResult tlsUp = tlsClient.putChunk("tr_tls_001", "tls_ok.cbz", 0, full.length, sha, full);
        eq(200, tlsUp.status, "TLS upload completed");
        ok(tlsUp.body.contains("\"completed\""), "TLS upload status completed: " + tlsUp.body);

        System.out.println("PASS LanSyncChecks " + checks + " checks (real Java<->Python X25519 + pinned TLS loopback)");
    }

    private static byte[] hexToBytes(String h) {
        byte[] out = new byte[h.length() / 2];
        for (int i = 0; i < out.length; i++) out[i] = (byte) Integer.parseInt(h.substring(i * 2, i * 2 + 2), 16);
        return out;
    }

    private static String bytesToHex(byte[] b) {
        StringBuilder sb = new StringBuilder(b.length * 2);
        for (byte x : b) sb.append(String.format("%02x", x & 0xFF));
        return sb.toString();
    }
}
"""


def main() -> int:
    javac = shutil.which("javac")
    java = shutil.which("java")
    if not javac or not java:
        print("BLOCKED: javac/java not found")
        return 2
    py_sig = compute_signature(
        "00112233445566778899aabbccddeeff00112233445566778899aabbccddeeff",
        "POST", "/v1/handoff", "1767225600",
        "abcdef0123456789abcdef0123456789",
        "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
        device_id="android_12345678", meta_digest="",
    )
    with tempfile.TemporaryDirectory(prefix="luma-lan-sync-") as tmp:
        td = Path(tmp)
        recv_dir = td / "recv"
        srv = LanSyncServer(bind_host="127.0.0.1", port=0, receive_dir=recv_dir)
        tls_recv_dir = td / "tls_recv"
        tls_srv = LanSyncServer(bind_host="127.0.0.1", port=0, receive_dir=tls_recv_dir, use_tls=True)
        port = srv.start()
        tls_port = tls_srv.start()
        try:
            code = srv.pairing.generate_code()["code"]
            tls_code = tls_srv.pairing.generate_code()["code"]
            tls_fp = tls_srv.tls_fingerprint
            harness_file = td / "LanSyncChecks.java"
            harness_file.write_text(HARNESS, encoding="utf-8")
            # Keep validation of hostnames offline. Actual HTTP and TLS requests are loopback only.
            hosts = td / "hosts"
            hosts.write_text("127.0.0.1 localhost\n192.0.2.10 upos-sz-mirrorcos.bilivideo.com\n", encoding="ascii")
            out_dir = td / "classes"
            out_dir.mkdir()
            subprocess.run(
                [javac, "-J-Xmx256m", "-encoding", "UTF-8", "-d", str(out_dir), str(SRC), str(harness_file)],
                check=True, timeout=60,
            )
            res = subprocess.run(
                [java, "-Xmx256m", f"-Djdk.net.hosts.file={hosts}", "-cp", str(out_dir), "LanSyncChecks",
                 str(FIXTURE), py_sig, "127.0.0.1", str(port), code,
                 str(tls_port), tls_code, tls_fp],
                check=True, timeout=60, text=True, capture_output=True,
            )
            print(res.stdout.strip())
            # Server-side assertions: exact file bytes, scrubbed config, no cancelled .part residue.
            saved = recv_dir / "跨端.cbz"
            assert saved.is_file(), "uploaded file missing"
            expected = b"LUMA-JAVA-TO-PYTHON!"
            assert saved.read_bytes() == expected, "uploaded content mismatch"
            assert hashlib.sha256(saved.read_bytes()).hexdigest() == hashlib.sha256(expected).hexdigest()
            assert not (recv_dir / ".luma-lan-tr_jvm_cancel.part").exists(), "cancelled .part leaked"
            cfg_inbox = srv.list_config_inbox()
            assert len(cfg_inbox) == 1 and cfg_inbox[0]["bundle"] == {"name": "PresetA"}, cfg_inbox
            tls_saved = tls_recv_dir / "tls_ok.cbz"
            assert tls_saved.is_file() and tls_saved.read_bytes() == expected, "TLS uploaded file mismatch"
            assert len(tls_srv.list_handoff_inbox()) == 1, "TLS handoff missing"
            print("PASS ServerSideAssertions (HTTP+TLS file SHA-256, scrubbed config, temp cleanup)")
        finally:
            tls_srv.stop()
            srv.stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
