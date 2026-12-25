package app.link.mobile;

import java.net.DatagramPacket;
import java.net.InetAddress;
import java.net.MulticastSocket;
import java.net.SocketTimeoutException;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import org.json.JSONObject;

/**
 * Pure-JVM UDP multicast discovery helper for Luma lan_sync v2 (L07).
 * Strictly discover-only: packets carry only public metadata (alias, port, tls, fp).
 * Validates source IPs via LanSync.isLanIp() and rejects oversized/invalid packets.
 */
public final class LanSyncDiscovery {
    public static final String DEFAULT_MULTICAST_GROUP = "224.0.0.168";
    public static final int DEFAULT_DISCOVERY_PORT = 53318;
    public static final String DISCOVERY_PROTO = "luma-lan-v2";
    public static final int MAX_PACKET_BYTES = 1024;
    public static final int MAX_PEERS = 64;

    public static final class DiscoveredPeer {
        public final String ip;
        public final int port;
        public final String deviceId;
        public final String alias;
        public final String deviceType;
        public final boolean tls;
        public final String fingerprint;
        public final boolean announce;

        public DiscoveredPeer(String ip, int port, String deviceId, String alias,
                              String deviceType, boolean tls, String fingerprint, boolean announce) {
            this.ip = ip;
            this.port = port;
            this.deviceId = deviceId;
            this.alias = alias;
            this.deviceType = deviceType;
            this.tls = tls;
            this.fingerprint = fingerprint;
            this.announce = announce;
        }
    }

    private LanSyncDiscovery() {}

    public static byte[] buildAnnouncement(String deviceId, String alias, int port, boolean tls, String fp, boolean announce) {
        try {
            JSONObject obj = new JSONObject();
            obj.put("proto", DISCOVERY_PROTO);
            obj.put("deviceId", safeTrim(deviceId, 64));
            obj.put("alias", safeTrim(alias.isEmpty() ? "Luma Android" : alias, 64));
            obj.put("deviceType", "mobile");
            obj.put("port", port);
            obj.put("tls", tls);
            obj.put("fp", fp == null ? "" : fp.trim().toLowerCase(Locale.ROOT));
            obj.put("announce", announce);
            byte[] raw = obj.toString().getBytes(StandardCharsets.UTF_8);
            if (raw.length > MAX_PACKET_BYTES) {
                throw new IllegalArgumentException("discovery packet exceeds max size");
            }
            return raw;
        } catch (IllegalArgumentException e) {
            throw e;
        } catch (Exception e) {
            throw new IllegalStateException("failed to encode discovery packet", e);
        }
    }

    public static DiscoveredPeer parsePacket(byte[] raw, int length, String sourceIp, String selfDeviceId, String selfFp) {
        if (raw == null || length <= 0 || length > MAX_PACKET_BYTES) return null;
        if (!LanSync.isLanIp(sourceIp)) return null;
        try {
            String text = new String(raw, 0, length, StandardCharsets.UTF_8);
            JSONObject obj = new JSONObject(text);
            if (!DISCOVERY_PROTO.equals(obj.optString("proto", ""))) return null;
            String deviceId = obj.optString("deviceId", "").trim();
            if (deviceId.isEmpty() || deviceId.length() > 64) return null;
            int port = obj.optInt("port", -1);
            if (port < 1 || port > 65535) return null;
            boolean tls = obj.optBoolean("tls", true);
            String fp = obj.optString("fp", "").trim().toLowerCase(Locale.ROOT);
            if (tls && !isHex64(fp)) return null;
            if (!tls && !fp.isEmpty() && !isHex64(fp)) return null;
            if (selfDeviceId != null && !selfDeviceId.isEmpty() && selfDeviceId.equals(deviceId)) return null;
            if (selfFp != null && !selfFp.isEmpty() && !fp.isEmpty() && selfFp.equalsIgnoreCase(fp)) return null;
            String alias = safeTrim(obj.optString("alias", "Luma Device"), 64);
            if (alias.isEmpty()) alias = "Luma Device";
            String deviceType = obj.optString("deviceType", "other").trim().toLowerCase(Locale.ROOT);
            if (!"desktop".equals(deviceType) && !"mobile".equals(deviceType) && !"web".equals(deviceType)) {
                deviceType = "other";
            }
            return new DiscoveredPeer(sourceIp.trim(), port, deviceId, alias, deviceType, tls, fp, obj.optBoolean("announce", false));
        } catch (Exception e) {
            return null;
        }
    }

    /** Send one multicast announcement and collect replies until timeoutMs elapses. */
    public static List<DiscoveredPeer> discoverOnce(String deviceId, String alias, int timeoutMs,
                                                    String groupIp, int discoveryPort) {
        Map<String, DiscoveredPeer> peers = new LinkedHashMap<>();
        MulticastSocket socket = null;
        InetAddress group = null;
        boolean joined = false;
        try {
            socket = new MulticastSocket(discoveryPort);
            socket.setReuseAddress(true);
            socket.setSoTimeout(250);
            group = InetAddress.getByName(groupIp);
            socket.joinGroup(group);
            joined = true;
            byte[] packetData = buildAnnouncement(deviceId, alias, 1, false, "", true);
            DatagramPacket out = new DatagramPacket(packetData, packetData.length, group, discoveryPort);
            socket.send(out);
            long deadline = System.currentTimeMillis() + Math.max(250, timeoutMs);
            byte[] buf = new byte[MAX_PACKET_BYTES + 1];
            while (System.currentTimeMillis() < deadline && peers.size() < MAX_PEERS) {
                DatagramPacket in = new DatagramPacket(buf, buf.length);
                try {
                    socket.receive(in);
                } catch (SocketTimeoutException ignored) {
                    continue;
                }
                String srcIp = in.getAddress() != null ? in.getAddress().getHostAddress() : "";
                DiscoveredPeer peer = parsePacket(in.getData(), in.getLength(), srcIp, deviceId, "");
                if (peer != null && "desktop".equals(peer.deviceType)) {
                    peers.put(peer.deviceId, peer);
                }
            }
        } catch (Exception ignored) {
            // Non-fatal: caller falls back to manual pairing URI input.
        } finally {
            if (socket != null) {
                if (joined && group != null) {
                    try { socket.leaveGroup(group); } catch (Exception ignored) {}
                }
                try { socket.close(); } catch (Exception ignored) {}
            }
        }
        return new ArrayList<>(peers.values());
    }

    private static boolean isHex64(String s) {
        if (s == null || s.length() != 64) return false;
        for (int i = 0; i < 64; i++) {
            char c = s.charAt(i);
            boolean hex = (c >= '0' && c <= '9') || (c >= 'a' && c <= 'f');
            if (!hex) return false;
        }
        return true;
    }

    private static String safeTrim(String s, int maxLen) {
        if (s == null) return "";
        String t = s.trim();
        return t.length() > maxLen ? t.substring(0, maxLen) : t;
    }
}
