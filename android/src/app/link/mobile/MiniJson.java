package app.link.mobile;

import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/**
 * Minimal pure-JVM JSON parser/serializer (no Android or org.json dependency).
 * Used so SmartLibraryContract and SmartLibraryIndex run identically in plain
 * JUnit-style main checks and in the Android app.
 */
final class MiniJson {
    private MiniJson() {}

    static Object parse(String text) {
        if (text == null) throw new IllegalArgumentException("null json");
        Pos p = new Pos();
        p.s = text;
        Object v = readValue(p);
        skipWs(p);
        if (p.i != text.length()) throw new IllegalArgumentException("trailing json at " + p.i);
        return v;
    }

    private static final class Pos {
        String s;
        int i;
    }

    private static void skipWs(Pos p) {
        while (p.i < p.s.length() && Character.isWhitespace(p.s.charAt(p.i))) p.i++;
    }

    private static Object readValue(Pos p) {
        skipWs(p);
        if (p.i >= p.s.length()) throw new IllegalArgumentException("unexpected eof");
        char c = p.s.charAt(p.i);
        if (c == '{') {
            p.i++;
            Map<String, Object> m = new LinkedHashMap<>();
            skipWs(p);
            if (p.i < p.s.length() && p.s.charAt(p.i) == '}') { p.i++; return m; }
            while (true) {
                skipWs(p);
                String k = readString(p);
                skipWs(p);
                if (p.i >= p.s.length() || p.s.charAt(p.i) != ':') throw new IllegalArgumentException("expected :");
                p.i++;
                Object v = readValue(p);
                if (m.containsKey(k)) throw new IllegalArgumentException("duplicate key " + k);
                m.put(k, v);
                skipWs(p);
                char sep = p.s.charAt(p.i++);
                if (sep == '}') return m;
                if (sep != ',') throw new IllegalArgumentException("expected , in object");
            }
        }
        if (c == '[') {
            p.i++;
            List<Object> list = new ArrayList<>();
            skipWs(p);
            if (p.i < p.s.length() && p.s.charAt(p.i) == ']') { p.i++; return list; }
            while (true) {
                list.add(readValue(p));
                skipWs(p);
                char sep = p.s.charAt(p.i++);
                if (sep == ']') return list;
                if (sep != ',') throw new IllegalArgumentException("expected , in array");
            }
        }
        if (c == '"') return readString(p);
        if (p.s.startsWith("true", p.i)) { p.i += 4; return Boolean.TRUE; }
        if (p.s.startsWith("false", p.i)) { p.i += 5; return Boolean.FALSE; }
        if (p.s.startsWith("null", p.i)) { p.i += 4; return null; }
        int start = p.i;
        if (c == '-') p.i++;
        while (p.i < p.s.length() && Character.isDigit(p.s.charAt(p.i))) p.i++;
        boolean isFloat = false;
        if (p.i < p.s.length() && p.s.charAt(p.i) == '.') {
            isFloat = true;
            p.i++;
            while (p.i < p.s.length() && Character.isDigit(p.s.charAt(p.i))) p.i++;
        }
        if (p.i < p.s.length() && (p.s.charAt(p.i) == 'e' || p.s.charAt(p.i) == 'E')) {
            isFloat = true;
            p.i++;
            if (p.i < p.s.length() && (p.s.charAt(p.i) == '+' || p.s.charAt(p.i) == '-')) p.i++;
            while (p.i < p.s.length() && Character.isDigit(p.s.charAt(p.i))) p.i++;
        }
        String num = p.s.substring(start, p.i);
        if (num.isEmpty() || num.equals("-")) throw new IllegalArgumentException("bad number at " + start);
        if (isFloat) return Double.valueOf(num);
        return Long.valueOf(num);
    }

    private static String readString(Pos p) {
        if (p.s.charAt(p.i) != '"') throw new IllegalArgumentException("expected string at " + p.i);
        p.i++;
        StringBuilder sb = new StringBuilder();
        while (p.i < p.s.length()) {
            char c = p.s.charAt(p.i++);
            if (c == '"') return sb.toString();
            if (c == '\\') {
                char e = p.s.charAt(p.i++);
                switch (e) {
                    case '"': sb.append('"'); break;
                    case '\\': sb.append('\\'); break;
                    case '/': sb.append('/'); break;
                    case 'b': sb.append('\b'); break;
                    case 'f': sb.append('\f'); break;
                    case 'n': sb.append('\n'); break;
                    case 'r': sb.append('\r'); break;
                    case 't': sb.append('\t'); break;
                    case 'u':
                        sb.append((char) Integer.parseInt(p.s.substring(p.i, p.i + 4), 16));
                        p.i += 4;
                        break;
                    default: throw new IllegalArgumentException("bad escape \\" + e);
                }
            } else {
                sb.append(c);
            }
        }
        throw new IllegalArgumentException("unterminated string");
    }

    static String write(Object value) {
        StringBuilder sb = new StringBuilder();
        writeInto(sb, value);
        return sb.toString();
    }

    @SuppressWarnings("unchecked")
    private static void writeInto(StringBuilder sb, Object v) {
        if (v == null) { sb.append("null"); return; }
        if (v instanceof String) { writeString(sb, (String) v); return; }
        if (v instanceof Boolean || v instanceof Long || v instanceof Integer || v instanceof Short || v instanceof Byte) {
            sb.append(v.toString()); return;
        }
        if (v instanceof Double || v instanceof Float) {
            double d = ((Number) v).doubleValue();
            if (d == Math.floor(d) && !Double.isInfinite(d)) sb.append((long) d);
            else sb.append(d);
            return;
        }
        if (v instanceof Map) {
            sb.append('{');
            boolean first = true;
            for (Map.Entry<String, Object> e : ((Map<String, Object>) v).entrySet()) {
                if (!first) sb.append(',');
                first = false;
                writeString(sb, e.getKey());
                sb.append(':');
                writeInto(sb, e.getValue());
            }
            sb.append('}');
            return;
        }
        if (v instanceof Iterable) {
            sb.append('[');
            boolean first = true;
            for (Object item : (Iterable<?>) v) {
                if (!first) sb.append(',');
                first = false;
                writeInto(sb, item);
            }
            sb.append(']');
            return;
        }
        writeString(sb, String.valueOf(v));
    }

    private static void writeString(StringBuilder sb, String s) {
        sb.append('"');
        for (int i = 0; i < s.length(); i++) {
            char c = s.charAt(i);
            switch (c) {
                case '"': sb.append("\\\""); break;
                case '\\': sb.append("\\\\"); break;
                case '\n': sb.append("\\n"); break;
                case '\r': sb.append("\\r"); break;
                case '\t': sb.append("\\t"); break;
                case '\b': sb.append("\\b"); break;
                case '\f': sb.append("\\f"); break;
                default:
                    if (c < 0x20) {
                        String hex = Integer.toHexString(c);
                        sb.append("\\u");
                        for (int k = hex.length(); k < 4; k++) sb.append('0');
                        sb.append(hex);
                    } else {
                        sb.append(c);
                    }
            }
        }
        sb.append('"');
    }
}
