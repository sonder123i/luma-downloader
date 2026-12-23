package app.link.mobile;

import java.io.*;
import java.net.*;
import java.nio.charset.StandardCharsets;

public final class PanChecks {
    static int count;
    static void check(boolean ok){if(!ok)throw new AssertionError("case "+(count+1));count++;}
    static class Mock extends HttpURLConnection {
        String body;
        int status=200;
        Mock(String body)throws Exception {super(new URL("https://example.invalid/"));this.body=body;}
        public void disconnect(){}
        public void connect(){}
        public boolean usingProxy(){return false;}
        public int getResponseCode(){return status;}
        public InputStream getInputStream(){return new ByteArrayInputStream(body.getBytes(StandardCharsets.UTF_8));}
    }
    interface Operation {void run()throws Exception;}
    static void rejected(Operation op)throws Exception {
        try {op.run();throw new AssertionError("unexpected acceptance");}
        catch(IOException e){check(!String.valueOf(e.getMessage()).contains("dummy-secret"));}
    }
    public static void main(String[] args)throws Exception {
        Mock mock=new Mock("{\"code\":0,\"data\":{\"fileList\":[{\"fileId\":42,\"filename\":\"目录\",\"type\":1},{\"fileId\":43,\"filename\":\"demo.mp4\",\"type\":0,\"size\":99},{\"trashed\":1}],\"lastFileId\":43}}");
        URI[] dest=new URI[1];
        Pan123 api=new Pan123("Bearer dummy-secret-for-offline-test",u->{dest[0]=u;return mock;});
        Pan123.Page page=api.list(0,0);
        check(page.files.size()==2);
        check(page.files.get(0).directory && page.files.get(0).id==42);
        check(page.files.get(1).size==99 && page.next==43);
        check(dest[0].toString().equals("https://open-api.123pan.com/api/v2/file/list?parentFileId=0&limit=30&lastFileId=0"));
        check(!mock.getInstanceFollowRedirects() && !mock.getUseCaches());
        check("open_platform".equals(mock.getRequestProperty("Platform")));
        check("Bearer dummy-secret-for-offline-test".equals(mock.getRequestProperty("Authorization")));
        check(api.list(42,43).next==-1 && dest[0].getQuery().endsWith("lastFileId=43"));
        mock.body="{\"code\":0,\"data\":{\"downloadUrl\":\"https://example.org/a.mp4\"}}";
        check(api.link(43).equals("https://example.org/a.mp4"));
        check(dest[0].getPath().endsWith("/file/download_info") && dest[0].getQuery().equals("fileId=43"));
        mock.body=mock.body.replace("https:","http:");
        rejected(()->api.link(43));
        mock.body="{\"code\":401,\"message\":\"dummy-secret\"}";
        rejected(()->api.list(0,0));
        for(int status:new int[]{401,403}) {
            mock.status=status;
            try {api.list(0,0);throw new AssertionError();}
            catch(Pan123.Authorization expired){check(true);}
        }
        mock.status=302;
        rejected(()->api.link(43));
        mock.status=429;
        rejected(()->api.link(43));
        mock.status=200;
        mock.body="{\"code\":0,\"data\":{\"fileList\":[],\"lastFileId\":-1}}";
        check(api.list(0,0).files.isEmpty());
        api.close();
        rejected(()->api.list(0,0));
        rejected(()->new Pan123("invalid"));
        rejected(()->new Pan123("dummy-secret-for-offline-test\r\nx"));
        System.out.println("PASS "+count+" simulated Pan123 checks");
    }
}
