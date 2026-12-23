package app.link.mobile;

import java.net.URI;
import java.util.*;

/**
 * Pure-Java link classification & summary planning extracted from MainActivity so both
 * legacy Views and future Jetpack Compose UI share exact routing, counts and filenames.
 */
final class LinkPlanner {
    enum Kind {
        ISSUE, BILI, DROPBOX_FILE, DROPBOX_INVALID, DIRECT_123, SHARE_HANDOFF, DIRECT_MEDIA, UNSUPPORTED
    }

    static final class Item {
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
        Result(List<Item> items,int totalRows,int validCount,int unsupportedForSummary,int unsupportedSeen,boolean tooMany) {
            this.items=items; this.totalRows=totalRows; this.validCount=validCount;
            this.unsupportedForSummary=unsupportedForSummary; this.unsupportedSeen=unsupportedSeen;
            this.tooMany=tooMany;
        }
        String summaryText() {
            if(tooMany)return "每次最多 50 条结果，请分批粘贴。";
            if(items.isEmpty())return "请先粘贴链接。";
            return "已识别 "+validCount+" 条链接，"+(totalRows-validCount)+" 条待检查"
                +(unsupportedForSummary>0?"，"+unsupportedForSummary+" 条不支持批量":"");
        }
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
                if(Sources.bili(uri)) {
                    items.add(new Item(row.line,Kind.BILI,host,row.url,"",row.source,row.password,"","",false));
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
        return new Result(items,rows.size(),valid,unsupported,unsupportedSeen,false);
    }
}
