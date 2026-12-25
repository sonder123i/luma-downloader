package app.link.mobile;

import java.io.*;
import java.net.*;
import java.nio.file.*;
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
            requests.add("transient:"+transientLeft[0]);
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
            check(sawRetrySignal[0] && requests.size()==3 && Arrays.equals(data,Files.readAllBytes(trFile.toPath())));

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
            System.out.println("PASS transient 503 retry vs non-retry 403/404/LowSpace");
        } finally {
            server.stop(0);
            for(File file:root.listFiles())Files.delete(file.toPath());
            Files.delete(root.toPath());
        }
    }
}
