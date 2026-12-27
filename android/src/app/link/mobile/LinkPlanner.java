package app.link.mobile;

import java.net.URI;
import java.util.*;

/**
 * Pure-Java link classification & summary planning extracted from MainActivity so both
 * legacy Views and future Jetpack Compose UI share exact routing, counts and filenames.
 */
final class LinkPlanner {
    enum Kind {
        ISSUE, BILI, CN_MEDIA, DROPBOX_FILE, DROPBOX_INVALID, DIRECT_123, SHARE_HANDOFF, DIRECT_MEDIA, UNSUPPORTED,
        BILI_LIST, BILI_OPUS
    }

    static final class Item {
        // UI-only identity. Several links can share one physical line, and reparsing
        // the same text must not let a stale callback change the new card.
        private static final java.util.concurrent.atomic.AtomicInteger ids=new java.util.concurrent.atomic.AtomicInteger();
        final int cardId=ids.incrementAndGet();
        final int line;
        final Kind kind;
        final String host,url,resolvedUrl,source,password,code,filename;
        final boolean batchable;
        Item(int line,Kind kind,String host,String url,String resolvedUrl,String source,
             String password,String code,String filename,boolean batchable) {
            this.line=line; this.kind=kind; this.host=host; this.url=url; this.resolvedUrl=resolvedUrl;
            this.source=source; this.password=password; this.code=code; this.filename=filename;
            this.batchable=batchable;
        }
    }

    static final class Result {
        final List<Item> items;
        final int totalRows,validCount,unsupportedForSummary,unsupportedSeen;
        final boolean tooMany;
        /** Per input URL/text occurrence in original order, including duplicates merged by ShareParser. */
        final List<String> outcomes;
        Result(List<Item> items,int totalRows,int validCount,int unsupportedForSummary,int unsupportedSeen,boolean tooMany) {
            this(items,totalRows,validCount,unsupportedForSummary,unsupportedSeen,tooMany,Collections.<String>emptyList());
        }
        Result(List<Item> items,int totalRows,int validCount,int unsupportedForSummary,int unsupportedSeen,boolean tooMany,
               List<String> outcomes) {
            this.items=items; this.totalRows=totalRows; this.validCount=validCount;
            this.unsupportedForSummary=unsupportedForSummary; this.unsupportedSeen=unsupportedSeen;
            this.tooMany=tooMany; this.outcomes=Collections.unmodifiableList(new ArrayList<>(outcomes));
        }
        String summaryText() {
            if(tooMany)return "每次最多 50 条结果，请分批粘贴。";
            if(items.isEmpty())return "请先粘贴链接。";
            return "已识别 "+validCount+" 条链接，"+(totalRows-validCount)+" 条待检查"
                +(unsupportedForSummary>0?"，"+unsupportedForSummary+" 条不支持批量":"");
        }
        /** Bounded preview of per-item outcomes, safe for modal text without unbounded growth. */
        String outcomesText(int maxLines) {
            StringBuilder sb=new StringBuilder();
            int limit=Math.min(outcomes.size(),Math.max(1,maxLines));
            for(int i=0;i<limit;i++) {
                if(i>0)sb.append('\n');
                sb.append(outcomes.get(i));
            }
            if(outcomes.size()>limit)sb.append("\n…另有 ").append(outcomes.size()-limit).append(" 项已按同类规则处理");
            return sb.toString();
        }
    }

    private static final java.util.regex.Pattern URL_OCC = java.util.regex.Pattern.compile(
        "(?i)https?://[^\\s\\p{Z}<>\"'“”‘’（）【】《》「」，。；：！？、…]+");

    /**
     * Builds one human-readable explanation per input URL occurrence (or non-blank text line without a URL),
     * preserving input order even when ShareParser deduplicated repeated URLs into one Row.
     */
    private static List<String> buildOutcomes(String input,List<Item> items) {
        Map<String,Item> byUrl=new HashMap<>();
        for(Item it:items)if(!it.url.isEmpty() && !byUrl.containsKey(it.url))byUrl.put(it.url,it);
        List<String> out=new ArrayList<>();
        if(input==null)return out;
        Set<String> seen=new HashSet<>();
        String[] lines=input.split("\\r?\\n");
        for(int i=0;i<lines.length;i++) {
            String line=lines[i];
            java.util.regex.Matcher m=URL_OCC.matcher(line);
            boolean any=false;
            while(m.find()) {
                any=true;
                String raw=m.group();
                String canonical=null,code="";
                try {
                    List<ShareParser.Row> single=ShareParser.parse(raw);
                    if(single.size()==1) {canonical=single.get(0).url; code=single.get(0).code;}
                } catch(IllegalArgumentException ignored) {}
                int lineNo=i+1;
                if(canonical!=null && !canonical.isEmpty()) {
                    if(!seen.add(canonical)) {
                        out.add("第 "+lineNo+" 行：与前面链接重复，已合并去重，不会重复入队");
                        continue;
                    }
                    Item it=byUrl.get(canonical);
                    if(it!=null) {
                        switch(it.kind) {
                            case DIRECT_MEDIA: case DIRECT_123:
                                out.add("第 "+lineNo+" 行：有效直链，"+it.filename+"，确认后加入队列");
                                break;
                            case BILI:
                                out.add("第 "+lineNo+" 行：B 站链接，请在卡片内确认选集和画质");
                                break;
                            case CN_MEDIA:
                                out.add("第 "+lineNo+" 行：短视频/图文链接，请在卡片内确认作品");
                                break;
                            case BILI_OPUS:
                                out.add("第 "+lineNo+" 行：B 站图文/动态链接，请在卡片内确认图片");
                                break;
                            case BILI_LIST:
                                out.add("第 "+lineNo+" 行：B 站合集/列表链接，请在卡片内确认选集");
                                break;
                            case DROPBOX_FILE:
                                out.add("第 "+lineNo+" 行：Dropbox 文件，确认后下载");
                                break;
                            case ISSUE:
                                out.add("第 "+lineNo+" 行：提取码或链接信息需核对，不会直接入队");
                                break;
                            default:
                                out.add("第 "+lineNo+" 行：不支持批量直链下载，已跳过");
                        }
                    } else {
                        out.add("第 "+lineNo+" 行：链接需核对，已跳过");
                    }
                } else if("invalid_url".equals(code)) {
                    seen.add("INVALID_URL:"+canonical);
                    out.add("第 "+lineNo+" 行：链接格式无效，已忽略");
                } else {
                    out.add("第 "+lineNo+" 行：链接不支持直链下载，已跳过");
                }
            }
            if(!any && !line.trim().isEmpty()) {
                out.add("第 "+(i+1)+" 行：未识别到链接，已忽略（不会下载）");
            }
        }
        return out;
    }

    static Result plan(String input) {
        List<ShareParser.Row> rows=ShareParser.parse(input);
        if(rows.size()>50) {
            return new Result(Collections.<Item>emptyList(),rows.size(),0,0,0,true);
        }
        List<Item> items=new ArrayList<>();
        int valid=0,unsupported=0,unsupportedSeen=0;
        for(ShareParser.Row row:rows) {
            if(!row.code.isEmpty()) {
                unsupportedSeen++;
                items.add(new Item(row.line,Kind.ISSUE,"",row.url,"",row.source,row.password,row.code,"",false));
                continue;
            }
            valid++;
            String host="";
            try {
                URI uri=URI.create(row.url);
                host=uri.getHost()==null?"":uri.getHost();
                if(Sources.biliOpus(uri)) {
                    items.add(new Item(row.line,Kind.BILI_OPUS,host,row.url,"",row.source,row.password,"","",false));
                    continue;
                }
                if(Sources.biliListTarget(uri)) {
                    items.add(new Item(row.line,Kind.BILI_LIST,host,row.url,"",row.source,row.password,"","",false));
                    continue;
                }
                if(Sources.bili(uri)) {
                    items.add(new Item(row.line,Kind.BILI,host,row.url,"",row.source,row.password,"","",false));
                    continue;
                }
                if(Sources.douyinSeries(uri)) {
                    items.add(new Item(row.line,Kind.CN_MEDIA,host,row.url,"","douyin",row.password,"","",false));
                    continue;
                }
                String cnSite=Sources.cnMedia(uri);
                if(cnSite==null)cnSite=Sources.cnAuthor(uri);
                if(cnSite!=null) {
                    items.add(new Item(row.line,Kind.CN_MEDIA,host,row.url,"",cnSite,row.password,"","",false));
                    continue;
                }
            } catch(IllegalArgumentException ignored){}
            if("dropbox".equals(row.source)) {
                String shared=Sources.dropbox(row.url);
                if(shared==null) {
                    unsupported++;
                    unsupportedSeen++;
                    items.add(new Item(row.line,Kind.DROPBOX_INVALID,host,row.url,"",row.source,row.password,"","",false));
                } else {
                    items.add(new Item(row.line,Kind.DROPBOX_FILE,host,row.url,shared,row.source,row.password,"",DocumentCopy.urlFileName(shared),false));
                }
            } else if(Sources.direct123(row.url)) {
                items.add(new Item(row.line,Kind.DIRECT_123,host,row.url,row.url,row.source,row.password,"",DocumentCopy.urlFileName(row.url),true));
            } else if(Sources.share(row.url)) {
                unsupported++;
                unsupportedSeen++;
                items.add(new Item(row.line,Kind.SHARE_HANDOFF,host,row.url,"",row.source,row.password,"","",false));
            } else if(row.downloadable()) {
                items.add(new Item(row.line,Kind.DIRECT_MEDIA,host,row.url,row.url,row.source,row.password,"",DocumentCopy.urlFileName(row.url),true));
            } else {
                unsupported++;
                unsupportedSeen++;
                items.add(new Item(row.line,Kind.UNSUPPORTED,host,row.url,"",row.source,row.password,"","",false));
            }
        }
        return new Result(items,rows.size(),valid,unsupported,unsupportedSeen,false,buildOutcomes(input,items));
    }
}
