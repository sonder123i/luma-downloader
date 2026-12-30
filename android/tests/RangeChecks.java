package app.link.mobile;

import java.io.*;
import java.net.*;
import java.nio.file.*;
import java.time.*;
import java.time.format.*;
import java.util.*;
import com.sun.net.httpserver.HttpServer;

/** JVM integration, using real loopback HTTP sockets and real temporary files. */
public class RangeChecks {
    static final byte[] data=new byte[2500000];
    static final String tag="\"fixture-v1\"";
    static volatile int mode;
    static final List<String> requests=Collections.synchronizedList(new ArrayList<>());
    static void check(boolean pass) {
        if(!pass)throw new AssertionError(requests.toString());
    }
    static void check(boolean pass, String label) {
        if(!pass)throw new AssertionError(label + " :: " + requests);
    }
    /** Ignore the bytes=0-0 segmented-download capability probe when asserting single-connection requests. */
    static List<String> transferRequests() {
        List<String> out=new ArrayList<>();
        synchronized(requests) {
            for(String r:requests)if(!r.equals("bytes=0-0 null"))out.add(r);
        }
        return out;
    }
    public static void main(String[] args)throws Exception {
        new Random(3).nextBytes(data);
        long fixedNow=Instant.parse("2026-12-27T00:59:56Z").toEpochMilli();
        check(RangeFile.retryAfterSeconds(null,fixedNow)==0);
        check(RangeFile.retryAfterSeconds("",fixedNow)==0);
        check(RangeFile.retryAfterSeconds("soon",fixedNow)==0);
        check(RangeFile.retryAfterSeconds("-5",fixedNow)==0);
        check(RangeFile.retryAfterSeconds("0",fixedNow)==0);
        check(RangeFile.retryAfterSeconds(" 120 ",fixedNow)==120);
        check(RangeFile.retryAfterSeconds("999",fixedNow)==300);
        check(RangeFile.retryAfterSeconds("Sun, 27 Dec 2026 01:00:00 GMT",fixedNow)==4);
        check(RangeFile.retryAfterSeconds("Sun, 27 Dec 2026 00:59:00 GMT",fixedNow)==0);
        check(RangeFile.retryAfterSeconds("Mon, 28 Dec 2026 01:00:00 GMT",fixedNow)==300);
        check(RangeFile.retryAfterSeconds("Sun, 27 Dec 2026 01:00:00 GMT",fixedNow+500L)==4);
        System.out.println("PASS Retry-After integer/HTTP-date/invalid parsing");
        File root=Files.createTempDirectory("link-a03").toFile();
        HttpServer server=HttpServer.create(new InetSocketAddress("127.0.0.1",0),0);
        server.createContext("/file",e->{
            String r=e.getRequestHeaders().getFirst("Range");
            requests.add(r==null?"full":r+" "+e.getRequestHeaders().getFirst("If-Range"));
            if("bytes=0-0".equals(r)) {
                e.getResponseHeaders().add("Content-Type","video/mp4");
                if(mode!=4)e.getResponseHeaders().add("ETag",tag);
                e.getResponseHeaders().add("Content-Range","bytes 0-0/"+data.length);
                e.sendResponseHeaders(206,1);
                try(OutputStream out=e.getResponseBody()){out.write(data,0,1);}
                finally{e.close();}
                return;
            }
            int offset=r==null?0:Integer.parseInt(r.substring(6,r.length()-1));
            boolean partial=offset>0;
            e.getResponseHeaders().add("Content-Type","video/mp4");
            if(mode!=4)e.getResponseHeaders().add("ETag",partial && mode==1?"\"changed\"":tag);
            if(partial)e.getResponseHeaders().add("Content-Range",
                "bytes "+(mode==2?0:offset)+"-"+(data.length-1)+"/"+data.length);
            int status=partial?(mode==3?416:206):200;
            e.sendResponseHeaders(status,status==416?-1:data.length-offset);
            try(OutputStream out=e.getResponseBody()){
                if(status!=416)out.write(data,offset,data.length-offset);
            }catch(IOException expectedOnPause){}finally{e.close();}
        });
        final long largeSize=65L*1024*1024;
        server.createContext("/large",e->{
            e.getResponseHeaders().add("ETag",tag);
            e.sendResponseHeaders(200,largeSize);
            try(OutputStream out=e.getResponseBody()){
                for(long pos=0;pos<largeSize;pos+=65536)out.write(data,0,65536);
            }finally{e.close();}
        });
        server.createContext("/redir",e->{
            requests.add("redir");
            e.getResponseHeaders().add("Location","/file?key=sensitive");
            e.sendResponseHeaders(302,-1);
            e.close();
        });
        server.createContext("/badredir",e->{
            e.getResponseHeaders().add("Location","https://user@127.0.0.1/file");
            e.sendResponseHeaders(302,-1);
            e.close();
        });
        final int[] transientLeft={0};
        server.createContext("/transient",e->{
            requests.add("transient:"+transientLeft[0]+":"+e.getRequestHeaders().getFirst("Range"));
            if(transientLeft[0]-->0) {
                e.sendResponseHeaders(503,-1);
                e.close();
                return;
            }
            e.getResponseHeaders().add("Content-Type","video/mp4");
            e.getResponseHeaders().add("ETag",tag);
            e.sendResponseHeaders(200,data.length);
            try(OutputStream out=e.getResponseBody()){out.write(data);}
            finally{e.close();}
        });
        server.createContext("/denied",e->{
            requests.add("403");
            e.getResponseHeaders().add("Content-Type","text/html");
            byte[] body="forbidden".getBytes("UTF-8");
            e.sendResponseHeaders(403,body.length);
            try(OutputStream out=e.getResponseBody()){out.write(body);}
            finally{e.close();}
        });
        server.createContext("/missing",e->{
            requests.add("404");
            e.sendResponseHeaders(404,-1);
            e.close();
        });
        final int r416Total=500_000;
        final byte[] r416Changed=Arrays.copyOf(data,r416Total);
        r416Changed[0]^=1;
        server.createContext("/httpdate429",e->{
            requests.add("httpdate429:"+e.getRequestHeaders().getFirst("Range"));
            e.getResponseHeaders().add("Retry-After",
                DateTimeFormatter.RFC_1123_DATE_TIME.format(ZonedDateTime.now(ZoneOffset.UTC).plusSeconds(30)));
            e.sendResponseHeaders(429,-1);
            e.close();
        });
        final int[] bad429={0};
        server.createContext("/bad429",e->{
            requests.add("bad429:"+e.getRequestHeaders().getFirst("Range"));
            if(bad429[0]++==0) {
                e.getResponseHeaders().add("Retry-After","not-a-date");
                e.sendResponseHeaders(429,-1);
                e.close();
                return;
            }
            e.getResponseHeaders().add("ETag",tag);
            e.getResponseHeaders().add("Content-Type","video/mp4");
            e.sendResponseHeaders(200,data.length);
            try(OutputStream out=e.getResponseBody()){out.write(data);}finally{e.close();}
        });
        server.createContext("/r416stale",e->{
            String r=e.getRequestHeaders().getFirst("Range");
            requests.add(r==null?"full":r+" "+e.getRequestHeaders().getFirst("If-Range"));
            e.getResponseHeaders().add("ETag",tag);
            e.getResponseHeaders().add("Content-Type","video/mp4");
            if(r!=null) {
                e.getResponseHeaders().add("Content-Range","bytes */"+r416Total);
                e.sendResponseHeaders(416,-1);
                e.close();
                return;
            }
            e.sendResponseHeaders(200,r416Total);
            try(OutputStream out=e.getResponseBody()){out.write(data,0,r416Total);}finally{e.close();}
        });
        server.createContext("/r416complete",e->{
            String r=e.getRequestHeaders().getFirst("Range");
            requests.add(r==null?"full":r+" "+e.getRequestHeaders().getFirst("If-Range"));
            e.getResponseHeaders().add("ETag",tag);
            e.getResponseHeaders().add("Content-Type","video/mp4");
            if(r!=null) {
                e.getResponseHeaders().add("Content-Range","bytes */"+r416Total);
                e.sendResponseHeaders(416,-1);
                e.close();
                return;
            }
            e.sendResponseHeaders(200,r416Total);
            try(OutputStream out=e.getResponseBody()){out.write(data,0,r416Total);}finally{e.close();}
        });
        server.createContext("/r416changed",e->{
            String r=e.getRequestHeaders().getFirst("Range");
            requests.add(r==null?"full":r+" "+e.getRequestHeaders().getFirst("If-Range"));
            e.getResponseHeaders().add("ETag","\"changed\"");
            e.getResponseHeaders().add("Content-Type","video/mp4");
            if(r!=null) {
                e.getResponseHeaders().add("Content-Range","bytes */"+r416Total);
                e.sendResponseHeaders(416,-1);
                e.close();
                return;
            }
            e.sendResponseHeaders(200,r416Total);
            try(OutputStream out=e.getResponseBody()){out.write(r416Changed);}finally{e.close();}
        });
        server.start();
        try {
            String address="http://127.0.0.1:"+server.getAddress().getPort()+"/file?key=sensitive";
            RangeFile.Open open=()->(HttpURLConnection)new URL(address).openConnection();
            for(mode=0;mode<8;mode++) {
                requests.clear();
                File file=new File(root,"sample"+mode);
                String source=RangeFile.hash(address);
                try {
                    RangeFile.transfer(file,source,open,(n,t)->{if(n>=300000)throw new InterruptedIOException();});
                    throw new AssertionError("Pause ignored");
                }catch(InterruptedIOException expected){}
                long offset=file.length();
                check(offset>0 && offset<data.length);
                File meta=new File(file+".checkpoint");
                if(mode==4)check(!meta.exists());
                else check(!new String(Files.readAllBytes(meta.toPath()),"ISO-8859-1").contains("sensitive"));
                if(mode==5)try(RandomAccessFile f=new RandomAccessFile(file,"rw")){f.write(data[0]^1);}
                if(mode==6)source=RangeFile.hash("changed");
                if(mode==7)try(FileOutputStream f=new FileOutputStream(file,true)){f.write(5);}
                RangeFile.transfer(file,source,open,(n,t)->{});
                check(Arrays.equals(data,Files.readAllBytes(file.toPath())));
                boolean fresh=mode==4 || mode==5 || mode==6;
                check(requests.get(1).equals(fresh?"full":"bytes="+offset+"- "+tag));
                if(mode>=1 && mode<=3)check(requests.size()==3 && requests.get(2).equals("full"));
                System.out.println("PASS mode "+mode+" "+requests);
            }
            // HTTP-date Retry-After is parsed and surfaced (30s > inline 15s cap -> no sleep).
            String baseUrl="http://127.0.0.1:"+server.getAddress().getPort();
            requests.clear();
            String rateUrl=baseUrl+"/httpdate429";
            try {
                RangeFile.transfer(new File(root,"httpdate429"),RangeFile.hash(rateUrl),
                    ()->(HttpURLConnection)new URL(rateUrl).openConnection(),(n,t)->{});
                throw new AssertionError("expected HTTP 429 with HTTP-date");
            }catch(RangeFile.HttpStatusException rate) {
                check(rate.status==429 && rate.retryAfterSec>=25 && rate.retryAfterSec<=30);
                check(requests.size()==1,"HTTP-date Retry-After parsed once "+requests);
            }
            // Invalid Retry-After falls back to exponential 600ms and still completes.
            requests.clear();
            bad429[0]=0;
            String bad429Url=baseUrl+"/bad429";
            File bad429File=new File(root,"bad429");
            long badStart=System.nanoTime();
            RangeFile.download(bad429File,bad429Url,()->(HttpURLConnection)new URL(bad429Url).openConnection(),(n,t)->{});
            long badElapsedMs=(System.nanoTime()-badStart)/1_000_000L;
            check(badElapsedMs>=500 && Arrays.equals(data,Files.readAllBytes(bad429File.toPath())),
                "invalid Retry-After exponential fallback elapsed="+badElapsedMs+" "+requests);
            System.out.println("PASS 429 HTTP-date and invalid Retry-After parsing/fallback");
            // 416 with local length > server total: discard stale bytes/checkpoint and download new representation.
            requests.clear();
            String staleUrl=baseUrl+"/r416stale";
            File stale416=new File(root,"r416stale");
            Files.write(stale416.toPath(),new byte[900_000]);
            String staleKey=RangeFile.hash(staleUrl);
            RangeFile.save(stale416,new File(stale416+".checkpoint"),staleKey,staleKey,tag,
                1_000_000L,900_000L,RangeFile.prefix(stale416,900_000L,null));
            RangeFile.transfer(stale416,staleKey,()->(HttpURLConnection)new URL(staleUrl).openConnection(),(n,t)->{});
            byte[] expectedStale=Arrays.copyOf(data,r416Total);
            check(Arrays.equals(expectedStale,Files.readAllBytes(stale416.toPath())),"416 oversize local rewrites clean full file");
            check(requests.size()==2 && requests.get(0).startsWith("bytes=900000- ")
                && requests.get(1).equals("full"),"416 oversize local resets to zero "+requests);
            // 416 with local length == server total, metadata total match and strong ETag match: verify complete locally.
            requests.clear();
            String completeUrl=baseUrl+"/r416complete";
            File complete416=new File(root,"r416complete");
            Files.write(complete416.toPath(),expectedStale);
            String completeKey=RangeFile.hash(completeUrl);
            RangeFile.save(complete416,new File(complete416+".checkpoint"),completeKey,completeKey,tag,
                r416Total,r416Total,RangeFile.prefix(complete416,r416Total,null));
            RangeFile.transfer(complete416,completeKey,()->(HttpURLConnection)new URL(completeUrl).openConnection(),(n,t)->{});
            check(requests.size()<=1,"416 complete trusts verified full checkpoint without extra refetch "+requests);
            check(Arrays.equals(expectedStale,Files.readAllBytes(complete416.toPath())),"416 complete keeps local bytes");
            RangeFile.transfer(complete416,completeKey,()->{throw new AssertionError("completed 416 file fetched again");},(n,t)->{});
            // R1-01 regression: partial checkpoint must never bless unverified tail bytes.
            requests.clear();
            File partialTail=new File(root,"r416partialtail");
            byte[] badTail=Arrays.copyOf(expectedStale,r416Total);
            badTail[r416Total-10]=(byte)(badTail[r416Total-10]^0x5A);
            Files.write(partialTail.toPath(),badTail);
            RangeFile.save(partialTail,new File(partialTail+".checkpoint"),completeKey,completeKey,tag,
                r416Total,300_000L,RangeFile.prefix(partialTail,300_000L,null));
            RangeFile.transfer(partialTail,completeUrl,()->(HttpURLConnection)new URL(completeUrl).openConnection(),(n,t)->{});
            check(Arrays.equals(expectedStale,Files.readAllBytes(partialTail.toPath())),
                "416 partial checkpoint redownloads instead of trusting unverified tail");
            check(requests.contains("full"),"416 partial checkpoint resets to full fetch "+requests);
            // 416 with equal length but changed strong ETag: discard stale checkpoint and fetch new bytes.
            requests.clear();
            String changedUrl=baseUrl+"/r416changed";
            File changed416=new File(root,"r416changed");
            Files.write(changed416.toPath(),expectedStale);
            String changedKey=RangeFile.hash(changedUrl);
            RangeFile.save(changed416,new File(changed416+".checkpoint"),changedKey,changedKey,tag,
                r416Total,300_000L,RangeFile.prefix(changed416,300_000L,null));
            RangeFile.transfer(changed416,changedKey,()->(HttpURLConnection)new URL(changedUrl).openConnection(),(n,t)->{});
            check(Arrays.equals(r416Changed,Files.readAllBytes(changed416.toPath())),"416 changed ETag downloads new bytes");
            check(requests.size()==2 && requests.get(0).startsWith("bytes=300000- ")
                && requests.get(1).equals("full"),"416 changed ETag restarts from zero "+requests);
            System.out.println("PASS 416 complete verification, oversize stale reset and ETag-change redownload");
            // Snapshot while the first request is still running, before finally can flush.
            requests.clear();
            File live=new File(root,"live"),crash=new File(root,"crash");
            String source=RangeFile.hash(address);
            RangeFile.transfer(live,source,open,(n,t)->{
                if(n>1750000 && !crash.exists())try {
                    Files.copy(live.toPath(),crash.toPath());
                    Files.copy(new File(live+".checkpoint").toPath(),new File(crash+".checkpoint").toPath());
                }catch(IOException e){throw new AssertionError(e);}
            });
            try {
                RangeFile.transfer(crash,source,open,(n,t)->{if(t==-2)throw new InterruptedIOException();});
                throw new AssertionError("hash verification ignored cancellation");
            }catch(InterruptedIOException expected){check(requests.size()==1);}
            RangeFile.transfer(crash,source,open,(n,t)->{});
            check(requests.size()==2 && requests.get(1).startsWith("bytes="));
            long resumed=Long.parseLong(requests.get(1).split("[=-]")[1]);
            check(resumed>=1048576 && resumed<1750000);
            check(Arrays.equals(data,Files.readAllBytes(crash.toPath())));
            RangeFile.transfer(crash,source,open,(n,t)->{});
            check(requests.size()==2);
            System.out.println("PASS crash snapshot, cancel verification and reuse "+requests);
            File large=new File(root,"large");
            String url=address.replace("/file?","/large?");
            long[] previous={0},largest={0};
            RangeFile.transfer(large,RangeFile.hash(url),()->(HttpURLConnection)new URL(url).openConnection(),(n,t)->{
                File meta=new File(large+".checkpoint");
                if(!meta.exists())return;
                try(DataInputStream in=new DataInputStream(new FileInputStream(meta))) {
                    in.readUTF();in.readUTF();in.readUTF();in.readLong();
                    long current=in.readLong();
                    largest[0]=Math.max(largest[0],current-previous[0]);
                    previous[0]=current;
                }catch(IOException e){throw new AssertionError(e);}
            });
            check(large.length()==largeSize && previous[0]>=largeSize-16*1024*1024);
            check(largest[0]>=16*1024*1024 && largest[0]<=16*1024*1024+65536);
            System.out.println("PASS 65 MiB checkpoint spacing, largest gap "+largest[0]);
            // A pause must not be retried like a transient failure: one request, then stop.
            requests.clear();
            File pause=new File(root,"pause");
            try {
                RangeFile.download(pause,RangeFile.hash(address),open,(n,t)->{
                    if(n>=300000)throw new InterruptedIOException();
                });
                throw new AssertionError("pause ignored by download");
            }catch(InterruptedIOException expected){}
            check(transferRequests().size()==1 && transferRequests().get(0).equals("full"));
            check(pause.length()>0 && pause.length()<data.length);
            // The saved prefix still resumes normally afterwards.
            RangeFile.download(pause,RangeFile.hash(address),open,(n,t)->{});
            check(Arrays.equals(data,Files.readAllBytes(pause.toPath())));
            check(transferRequests().size()==2 && transferRequests().get(1).startsWith("bytes="));
            System.out.println("PASS pause is not retried "+transferRequests());

            // A09: redirect preserves Range and If-Range across 302 hops + checkpointProgress fast read.
            mode=0;
            requests.clear();
            File redir=new File(root,"redir");
            String redirUrl="http://127.0.0.1:"+server.getAddress().getPort()+"/redir";
            RangeFile.Open redirOpen=()->(HttpURLConnection)new URL(redirUrl).openConnection();
            try {
                RangeFile.download(redir,redirUrl,redirOpen,(n,t)->{if(n>=300000)throw new InterruptedIOException();});
                throw new AssertionError("redir pause expected");
            }catch(InterruptedIOException expected){}
            long[] cp=RangeFile.checkpointProgress(redir);
            check(cp!=null && cp[0]>0 && cp[0]<=redir.length() && cp[1]==data.length);
            requests.clear();
            RangeFile.download(redir,redirUrl,redirOpen,(n,t)->{});
            check(Arrays.equals(data,Files.readAllBytes(redir.toPath())));
            check(requests.size()==2 && requests.get(0).equals("redir") && requests.get(1).startsWith("bytes="));
            check(RangeFile.checkpointProgress(new File(root,"no-such-file"))==null);
            System.out.println("PASS redirect keeps Range and checkpointProgress "+requests);

            // A09: redirect with userinfo and HTTPS->HTTP downgrade are refused without fallback.
            String badRedirUrl="http://127.0.0.1:"+server.getAddress().getPort()+"/badredir";
            try {
                RangeFile.download(new File(root,"badredir"),badRedirUrl,
                    ()->(HttpURLConnection)new URL(badRedirUrl).openConnection(),(n,t)->{});
                throw new AssertionError("userinfo redirect accepted");
            }catch(RangeFile.Invalid expected){}
            try {
                RangeFile.download(new File(root,"downgrade"),"https://cdn.example.org/v.mp4",()->new HttpURLConnection(new URL("https://cdn.example.org/v.mp4")){
                    public void disconnect(){}
                    public void connect(){}
                    public boolean usingProxy(){return false;}
                    public int getResponseCode(){return 302;}
                    public String getHeaderField(String k){return "Location".equalsIgnoreCase(k)?"http://insecure.example.org/v.mp4":null;}
                },(n,t)->{});
                throw new AssertionError("https->http downgrade accepted");
            }catch(RangeFile.Invalid expected){}
            System.out.println("PASS redirect downgrade and userinfo rejected");

            // A09: 503 retries and emits -3 retry signal; 403/404/LowSpaceException fail without retry.
            requests.clear();
            transientLeft[0]=2;
            String trUrl="http://127.0.0.1:"+server.getAddress().getPort()+"/transient";
            File trFile=new File(root,"transient");
            boolean[] sawRetrySignal={false};
            RangeFile.download(trFile,trUrl,()->(HttpURLConnection)new URL(trUrl).openConnection(),(n,t)->{
                if(t==-3)sawRetrySignal[0]=true;
            });
            // Both 503s must retry the probe. Only the successful 200 permits full fallback.
            check(sawRetrySignal[0] && requests.equals(Arrays.asList("transient:2:bytes=0-0",
                "transient:1:bytes=0-0","transient:0:bytes=0-0","transient:-1:null"))
                && Arrays.equals(data,Files.readAllBytes(trFile.toPath())));

            for(String ep:new String[]{"/denied","/missing"}) {
                requests.clear();
                int want=ep.equals("/denied")?403:404;
                String failUrl="http://127.0.0.1:"+server.getAddress().getPort()+ep;
                try {
                    RangeFile.download(new File(root,"fail"+want),failUrl,
                        ()->(HttpURLConnection)new URL(failUrl).openConnection(),(n,t)->{});
                    throw new AssertionError("expected HTTP status "+want);
                }catch(RangeFile.HttpStatusException status){
                    check(status.status==want && !status.retryable() && requests.size()==1);
                }
            }
            requests.clear();
            try {
                RangeFile.download(new File(root,"lowspace"),address,open,(n,t)->{},new RangeFile.Hook(){
                    public void checkSpace(long remainingBytes)throws IOException {
                        throw new RangeFile.LowSpaceException(remainingBytes,1024);
                    }
                });
                throw new AssertionError("expected LowSpaceException");
            }catch(RangeFile.LowSpaceException low){
                check(transferRequests().size()==1 && RangeFile.isLowSpace(low));
            }
            // Stable representation identity: refreshed signed query on same track resumes, ETag change still resets.
            final String baseOnly="http://127.0.0.1:"+server.getAddress().getPort();
            server.createContext("/signed",e->{
                String r=e.getRequestHeaders().getFirst("Range");
                requests.add("signed:"+r+" "+e.getRequestHeaders().getFirst("If-Range"));
                if("bytes=0-0".equals(r)) {
                    e.getResponseHeaders().add("Content-Type","video/mp4");
                    e.getResponseHeaders().add("ETag",tag);
                    e.getResponseHeaders().add("Content-Range","bytes 0-0/"+data.length);
                    e.sendResponseHeaders(206,1);
                    try(OutputStream out=e.getResponseBody()){out.write(data,0,1);}
                    finally{e.close();}
                    return;
                }
                int offset=r==null?0:Integer.parseInt(r.substring(6,r.length()-1));
                boolean partial=offset>0;
                e.getResponseHeaders().add("Content-Type","video/mp4");
                e.getResponseHeaders().add("ETag",tag);
                if(partial)e.getResponseHeaders().add("Content-Range","bytes "+offset+"-"+(data.length-1)+"/"+data.length);
                e.sendResponseHeaders(partial?206:200,data.length-offset);
                try(OutputStream out=e.getResponseBody()){out.write(data,offset,data.length-offset);}
                catch(IOException ignored){}finally{e.close();}
            });
            File signed=new File(root,"signed.part");
            RangeFile.Open oldUrl=()->(HttpURLConnection)new URL(baseOnly+"/signed?sig=OLD").openConnection();
            RangeFile.Open newUrl=()->(HttpURLConnection)new URL(baseOnly+"/signed?sig=NEW").openConnection();
            try {
                RangeFile.download(signed,baseOnly+"/signed?sig=OLD",oldUrl,(n,t)->{
                    if(n>=400000)throw new InterruptedIOException();
                },new RangeFile.Hook(){public String representationIdentity(){return "bili:BV1:test";}});
                throw new AssertionError("pause expected");
            } catch(InterruptedIOException expected){}
            requests.clear();
            final String etagRef=tag;
            RangeFile.download(signed,baseOnly+"/signed?sig=NEW",newUrl,(n,t)->{},
                new RangeFile.Hook(){public String representationIdentity(){return "bili:BV1:test";}});
            check(Arrays.equals(data,Files.readAllBytes(signed.toPath())));
            check(requests.stream().anyMatch(r->r.startsWith("signed:bytes=") && r.endsWith(etagRef)));
            System.out.println("PASS stable representation identity resumes across signed URL change "+requests);

            // A SocketTimeoutException in the outer download loop is transient (not user cancel) and must retry.
            final int[] outerTimeout={0}, pauseCalls={0};
            RangeFile.Open flakyOpen=()->{
                if(outerTimeout[0]++==0)throw new SocketTimeoutException("connect timeout");
                return (HttpURLConnection)new URL(address).openConnection();
            };
            File outerTimeoutFile=new File(root,"outer-timeout");
            RangeFile.download(outerTimeoutFile,address,flakyOpen,(n,t)->{});
            check(outerTimeout[0]>=2 && Arrays.equals(data,Files.readAllBytes(outerTimeoutFile.toPath())));
            try {
                RangeFile.download(new File(root,"must-stop-on-pause"),address,()->{
                    pauseCalls[0]++;
                    throw new InterruptedIOException("deliberate pause");
                },(n,t)->{});
                throw new AssertionError("deliberate pause must propagate");
            } catch(InterruptedIOException expected) {
                check(pauseCalls[0]==1 && !(expected instanceof SocketTimeoutException));
            }
            int[] calls={0};
            File timeoutPartial=new File(root,"always-timeout");
            Files.write(timeoutPartial.toPath(),new byte[]{1});
            // A valid partial bypasses the separate range-capability probe.
            RangeFile.save(timeoutPartial,new File(timeoutPartial+".checkpoint"),RangeFile.hash(address),
                    RangeFile.hash(address),"\"fixture\"",2,1,RangeFile.prefix(timeoutPartial,1,null));
            try {
                RangeFile.download(timeoutPartial,address,()->{
                    if(++calls[0]>4)throw new AssertionError("unbounded retries");
                    throw new SocketTimeoutException();
                },(n,t)->{},new RangeFile.Hook(){public boolean beforeRetry(){return true;}});
                throw new AssertionError("persistent timeout accepted");
            } catch(SocketTimeoutException expected){check(calls[0]==4);}
            // Probe SocketTimeoutException degrades to single-connection transfer and completes byte-identically.
            final int[] probeCalls={0};
            RangeFile.Open probeTimeoutOpen=()->{
                probeCalls[0]++;
                if(probeCalls[0]==1)return new HttpURLConnection(new URL(address)) {
                    public void connect(){}
                    public void disconnect(){}
                    public boolean usingProxy(){return false;}
                    public int getResponseCode()throws IOException{throw new SocketTimeoutException("probe timeout");}
                };
                return (HttpURLConnection)new URL(address).openConnection();
            };
            File probeTimeoutFile=new File(root,"probe-timeout");
            RangeFile.download(probeTimeoutFile,address,probeTimeoutOpen,(n,t)->{});
            check(probeCalls[0]>=2 && Arrays.equals(data,Files.readAllBytes(probeTimeoutFile.toPath())));
            System.out.println("PASS SocketTimeout retries and probe timeout single-stream fallback");
            // strongTag unified: quoted visible tags pass; inner quotes, spaces, control chars fail.
            check(RangeFile.strongTag("\"abc-123\""));
            check(!RangeFile.strongTag("\"a b\""));
            check(!RangeFile.strongTag("\"a\"b\""));
            check(!RangeFile.strongTag("unquoted"));
            // Per-connection untrack must never remove other concurrently tracked sockets.
            final Set<HttpURLConnection> tracked = java.util.concurrent.ConcurrentHashMap.newKeySet();
            RangeFile.Hook trackHook = new RangeFile.Hook() {
                public void track(HttpURLConnection c) { if (c != null) tracked.add(c); }
                public void untrack(HttpURLConnection c) { if (c != null) tracked.remove(c); }
            };
            HttpURLConnection c1 = (HttpURLConnection) new URL(address).openConnection();
            HttpURLConnection c2 = (HttpURLConnection) new URL(address).openConnection();
            trackHook.track(c1); trackHook.track(c2);
            trackHook.untrack(c1);
            check(tracked.equals(Set.of(c2)));


            System.out.println("PASS transient 503 retry vs non-retry 403/404/LowSpace");
            // A01: failed fallback (416->403, empty 200, first-read disconnect, cancel) must preserve
            // the verified partial file and checkpoint until valid new bytes actually arrive.
            File a01File = new File(root, "a01-preserve");
            File a01Meta = new File(a01File + ".checkpoint");
            String a01Url = "http://127.0.0.1/a01.bin";
            String a01Key = RangeFile.hash(a01Url);
            byte[] a01Prefix = "abc".getBytes("US-ASCII");
            Files.write(a01File.toPath(), a01Prefix);
            RangeFile.save(a01File, a01Meta, a01Key, a01Key, "\"a\"", 6L, 3L, RangeFile.prefix(a01File, 3L, null));
            byte[] a01MetaBytes = Files.readAllBytes(a01Meta.toPath());

            URL a01ParsedUrl = new URL(a01Url);
            java.util.function.BiFunction<Integer, InputStream, HttpURLConnection> fakeConn = (code, bodyStream) ->
                new HttpURLConnection(a01ParsedUrl) {
                    public void connect() {}
                    public void disconnect() {}
                    public boolean usingProxy() { return false; }
                    public int getResponseCode() { return code; }
                    public long getContentLengthLong() { return code == 200 ? 6L : 0L; }
                    public String getContentEncoding() { return "identity"; }
                    public String getContentType() { return "application/octet-stream"; }
                    public String getHeaderField(String name) {
                        if ("ETag".equalsIgnoreCase(name)) return code == 200 ? "\"b\"" : "\"a\"";
                        if ("Content-Range".equalsIgnoreCase(name) && code == 416) return "bytes */6";
                        return null;
                    }
                    public InputStream getInputStream() { return bodyStream; }
                };

            // 1) 416 followed by 403 keeps 3-byte partial and checkpoint.
            final int[] seq416 = {0};
            try {
                RangeFile.transfer(a01File, a01Key, () -> ++seq416[0] == 1
                    ? fakeConn.apply(416, new ByteArrayInputStream(new byte[0]))
                    : fakeConn.apply(403, new ByteArrayInputStream(new byte[0])), (n, t) -> {});
                throw new AssertionError("416->403 must fail");
            } catch (RangeFile.HttpStatusException expected) {
                check(expected.status == 403, "416->403 status");
            }
            check(Arrays.equals(a01Prefix, Files.readAllBytes(a01File.toPath())), "416->403 preserves partial bytes");
            check(Arrays.equals(a01MetaBytes, Files.readAllBytes(a01Meta.toPath())), "416->403 preserves checkpoint");

            // 2) 200 declaring 6 bytes with empty body keeps 3-byte partial and checkpoint.
            try {
                RangeFile.transfer(a01File, a01Key, () -> fakeConn.apply(200, new ByteArrayInputStream(new byte[0])), (n, t) -> {});
                throw new AssertionError("empty 200 must fail");
            } catch (EOFException expected) {}
            check(Arrays.equals(a01Prefix, Files.readAllBytes(a01File.toPath())), "empty 200 preserves partial bytes");
            check(Arrays.equals(a01MetaBytes, Files.readAllBytes(a01Meta.toPath())), "empty 200 preserves checkpoint");

            // 3) 200 disconnecting on first read keeps 3-byte partial and checkpoint.
            InputStream failingStream = new InputStream() {
                public int read() throws IOException { throw new IOException("first read reset"); }
                public int read(byte[] b, int off, int len) throws IOException { throw new IOException("first read reset"); }
            };
            try {
                RangeFile.transfer(a01File, a01Key, () -> fakeConn.apply(200, failingStream), (n, t) -> {});
                throw new AssertionError("first-read IO error must fail");
            } catch (IOException expected) {}
            check(Arrays.equals(a01Prefix, Files.readAllBytes(a01File.toPath())), "first-read disconnect preserves partial bytes");
            check(Arrays.equals(a01MetaBytes, Files.readAllBytes(a01Meta.toPath())), "first-read disconnect preserves checkpoint");

            // 4) 200 cancelled before first byte is committed keeps 3-byte partial and checkpoint.
            final boolean[] cancelOnRead = {false};
            InputStream cancelTrigger = new InputStream() {
                public int read() { return -1; }
                public int read(byte[] b, int off, int len) { cancelOnRead[0] = true; b[off] = 'U'; return 1; }
            };
            try {
                RangeFile.transfer(a01File, a01Key, () -> fakeConn.apply(200, cancelTrigger), (n, t) -> {},
                    new RangeFile.Hook() { public boolean cancelled() { return cancelOnRead[0]; } });
                throw new AssertionError("cancelled 200 must throw InterruptedIOException");
            } catch (InterruptedIOException expected) {}
            check(Arrays.equals(a01Prefix, Files.readAllBytes(a01File.toPath())), "cancelled 200 preserves partial bytes");
            check(Arrays.equals(a01MetaBytes, Files.readAllBytes(a01Meta.toPath())), "cancelled 200 preserves checkpoint");

            // 5) 416 followed by valid full 200 replaces with exact new version and never splices.
            final int[] seqReplace = {0};
            byte[] a01NewBody = "UVWXYZ".getBytes("US-ASCII");
            RangeFile.transfer(a01File, a01Key, () -> ++seqReplace[0] == 1
                ? fakeConn.apply(416, new ByteArrayInputStream(new byte[0]))
                : fakeConn.apply(200, new ByteArrayInputStream(a01NewBody)), (n, t) -> {});
            check(Arrays.equals(a01NewBody, Files.readAllBytes(a01File.toPath())), "416->200 replaces cleanly without splice");
            System.out.println("PASS A01 delayed truncation preserves checkpoint on failed fallback and replaces cleanly");
        } finally {
            server.stop(0);
            for(File file:root.listFiles())Files.delete(file.toPath());
            Files.delete(root.toPath());
        }
    }
}
