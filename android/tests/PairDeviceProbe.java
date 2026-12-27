package app.link.mobile;
import java.io.*;
import java.net.*;
import java.util.*;
/** Run only under app_process with the installed APK on CLASSPATH and isolated generated fixtures. */
public final class PairDeviceProbe {
    static void receive(File input,File output,String mime) throws Exception {
        try(ServerSocket server=new ServerSocket(0,1,InetAddress.getByName("127.0.0.1"))) {
            Thread t=new Thread(()->{
                while(!server.isClosed())try(Socket client=server.accept()) {
                    client.setSoTimeout(4000);
                    BufferedReader r=new BufferedReader(new InputStreamReader(client.getInputStream()));
                    String line;
                    while((line=r.readLine())!=null && !line.isEmpty()){}
                    OutputStream out=client.getOutputStream();
                    out.write(("HTTP/1.1 200 OK\r\nConnection: close\r\nContent-Type: "+mime+
                        "\r\nContent-Length: "+input.length()+"\r\n\r\n").getBytes("US-ASCII"));
                    try(FileInputStream in=new FileInputStream(input)){
                        byte[] b=new byte[8192]; int n;
                        while((n=in.read(b))>0)out.write(b,0,n);
                    }
                }catch(IOException done){if(server.isClosed())return;}
            });
            t.setDaemon(true);t.start();
            URL local=new URL("http://127.0.0.1:"+server.getLocalPort()+"/"+input.getName());
            RangeFile.download(output,local.toString(),()->{
                HttpURLConnection c=(HttpURLConnection)local.openConnection(Proxy.NO_PROXY);
                c.setConnectTimeout(2500);c.setReadTimeout(2500);return c;
            },(n,total)->{});
            if(!Arrays.equals(RangeFile.prefix(input,input.length(),null).digest(),
                    RangeFile.prefix(output,output.length(),null).digest()))throw new IOException("track mismatch");
        }
    }
    public static void main(String[] args)throws Exception{
        File dir=new File(args[0]),video=new File(dir,"primary"),audio=new File(dir,"audio");
        receive(new File(dir,"video.mp4"),video,"video/mp4");
        receive(new File(dir,"sound.m4a"),audio,"audio/mp4");
        File result=new File(dir,"joined.mp4");
        JoinTracks.join(video,audio,result);
        System.out.println("PASS dual loopback tracks and MP4 merge "+result.length());
    }
}
