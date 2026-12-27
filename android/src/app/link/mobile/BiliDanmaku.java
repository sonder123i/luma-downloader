package app.link.mobile;

import java.io.StringReader;
import java.util.ArrayList;
import java.util.Collections;
import java.util.Comparator;
import java.util.List;
import java.util.Locale;
import java.util.regex.Pattern;
import javax.xml.parsers.DocumentBuilderFactory;
import javax.xml.parsers.ParserConfigurationException;

public final class BiliDanmaku {
    private BiliDanmaku() {}

    private static final Pattern SPACE = Pattern.compile("[\\s\\p{Z}\\p{Cc}]+");
    private static final Pattern DTD = Pattern.compile("<!\\s*(DOCTYPE|ENTITY)\\b", Pattern.CASE_INSENSITIVE);

    private static String plain(String value) {
        String s = SPACE.matcher(value).replaceAll(" ").trim()
                .replace('\\', '＼').replace('{', '｛').replace('}', '｝');
        return s.codePointCount(0, s.length()) > 200 ? s.substring(0, s.offsetByCodePoints(0, 200)) : s;
    }

    public record DanmakuItem(double seconds, int mode, int rgb, String text) {
        public DanmakuItem {
            text = plain(text);
            if (text.isEmpty() || !Double.isFinite(seconds) || seconds < 0 || seconds >= 35990
                    || mode < 1 || mode > 6) throw new IllegalArgumentException("弹幕行无效");
            rgb &= 0xffffff;
        }
    }

    /** Pass through the original validated UTF-8 text without serializing the DOM. */
    public static String originalXml(String xml) { return xml; }

    public static List<DanmakuItem> parseXml(String xml) {
        // Reject declarations before parsing even where Android lacks the Xerces feature.
        // A character stream prevents an XML encoding declaration reinterpreting the input.
        if (xml.length() > 8 * 1024 * 1024 || DTD.matcher(xml).find())
            throw new IllegalArgumentException("弹幕 XML 超限或包含禁止的声明");
        var factory = DocumentBuilderFactory.newInstance();
        factory.setExpandEntityReferences(false);
        try {
            try {
                factory.setFeature("http://apache.org/xml/features/disallow-doctype-decl", true);
            } catch (ParserConfigurationException unsupported) {
                // The declaration guard above and rejecting resolver remain mandatory.
            }
            var builder = factory.newDocumentBuilder();
            builder.setEntityResolver((publicId, systemId) -> {
                throw new org.xml.sax.SAXException("禁止外部实体");
            });
            builder.setErrorHandler(new org.xml.sax.helpers.DefaultHandler());
            String input = xml.startsWith("\ufeff") ? xml.substring(1) : xml;
            var root = builder.parse(new org.xml.sax.InputSource(new StringReader(input))).getDocumentElement();
            if (!"i".equals(root.getTagName())) throw new IllegalArgumentException("弹幕根节点无效");
            List<DanmakuItem> items = new ArrayList<>();
            for (var node = root.getFirstChild(); node != null; node = node.getNextSibling()) {
                if (!"d".equals(node.getNodeName()) || !node.hasAttributes()) continue;
                var attr = node.getAttributes().getNamedItem("p");
                if (attr == null) continue;
                String[] p = attr.getNodeValue().split(",", 5);
                if (p.length < 4 || node.getChildNodes().getLength() != 1) continue;
                var child = node.getFirstChild();
                if (child.getNodeType() != child.TEXT_NODE && child.getNodeType() != child.CDATA_SECTION_NODE)
                    continue;
                try {
                    if (Integer.parseInt(p[2]) <= 0) continue;
                    items.add(new DanmakuItem(Double.parseDouble(p[0]), Integer.parseInt(p[1]),
                            Integer.parseInt(p[3]), child.getNodeValue()));
                } catch (IllegalArgumentException malformed) {
                    // One invalid row must not suppress later valid rows.
                }
            }
            return Collections.unmodifiableList(items);
        } catch (ParserConfigurationException | org.xml.sax.SAXException | java.io.IOException error) {
            throw new IllegalArgumentException("无法解析弹幕 XML");
        }
    }

    private static String stamp(long cs) {
        return String.format(Locale.ROOT, "%d:%02d:%02d.%02d", cs / 360000,
                cs / 6000 % 60, cs / 100 % 60, cs % 100);
    }

    /** Stable chronological prefix ceil(count * area / 100), plus Windows-style bounded lanes.
     * Modes 1–3 scroll left, 6 scrolls right, 4 and 5 stay fixed for four seconds. */
    public static String toAss(List<DanmakuItem> items, int width, int height, int areaPercent,
                               String titleOrMeta) {
        if (width <= 0 || height <= 0 || width > 65535 || height > 65535)
            throw new IllegalArgumentException("分辨率无效");
        if (areaPercent != 10 && areaPercent != 25 && areaPercent != 50
                && areaPercent != 75 && areaPercent != 100) throw new IllegalArgumentException("弹幕范围无效");
        if (items.isEmpty()) throw new IllegalArgumentException("没有可转换的普通弹幕");
        int font = Math.max(12, Math.min(48, height / 30));
        int pitch = font * 3 / 2;
        int region = Math.max(1, height * areaPercent / 100);
        long[] lanes = new long[Math.max(1, region / pitch)];
        StringBuilder out = new StringBuilder("[Script Info]\nScriptType: v4.00+\nTitle: ")
                .append(plain(titleOrMeta == null ? "" : titleOrMeta))
                .append("\nPlayResX: ").append(width).append("\nPlayResY: ").append(height)
                .append("\nWrapStyle: 2\n[V4+ Styles]\n")
                .append("Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n")
                .append("Style: Default,sans-serif,").append(font)
                .append(",&H00FFFFFF,&H00FFFFFF,&H00000000,&H60000000,0,0,0,0,100,100,0,0,1,2,0,7,0,0,0,1\n")
                .append("[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n");
        List<DanmakuItem> sorted = new ArrayList<>(items);
        sorted.sort(Comparator.comparingDouble(DanmakuItem::seconds));
        int count = (int) ((sorted.size() * (long) areaPercent + 99) / 100);
        for (int i = 0; i < count; i++) {
            DanmakuItem row = sorted.get(i);
            boolean bottom = row.mode == 4;
            boolean fixed = bottom || row.mode == 5;
            int lane = bottom ? lanes.length - 1 : 0;
            for (int j = 1; j < lanes.length; j++) {
                int k = bottom ? lanes.length - 1 - j : j;
                if (lanes[k] < lanes[lane]) lane = k;
            }
            long start = BiliSubtitle.ticks(row.seconds, 2);
            long end = start + (fixed ? 400 : 800);
            lanes[lane] = end;
            int y = Math.min(region, lane * pitch + (bottom ? pitch - 4 : 4));
            out.append("Dialogue: 0,").append(stamp(start)).append(',').append(stamp(end))
                    .append(",Default,,0,0,0,,{");
            if (fixed) {
                out.append(bottom ? "\\an2" : "\\an8").append("\\pos(").append(width / 2)
                        .append(',').append(y).append(')');
            } else {
                int left = -(font + font / 6) * row.text.codePointCount(0, row.text.length());
                boolean reverse = row.mode == 6;
                out.append("\\move(").append(reverse ? left : width).append(',').append(y)
                        .append(',').append(reverse ? width : left).append(',').append(y).append(')');
            }
            out.append(String.format(Locale.ROOT, "\\c&H%02X%02X%02X&}", row.rgb & 255,
                    row.rgb >> 8 & 255, row.rgb >> 16 & 255)).append(row.text).append('\n');
        }
        return out.toString();
    }
}
