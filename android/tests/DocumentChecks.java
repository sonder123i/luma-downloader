package app.link.mobile;
import java.io.*;
import java.util.*;

public final class DocumentChecks {
    static byte[] sample=new byte[150001];
    static void check(boolean pass){if(!pass)throw new AssertionError();}
    public static void main(String[] args)throws IOException {
        new Random(4).nextBytes(sample);
        for(long size:new long[]{sample.length,-1,0}) {
            byte[] expected=size==0?new byte[0]:sample;
            ByteArrayOutputStream out=new ByteArrayOutputStream();
            DocumentCopy.copy(new ByteArrayInputStream(expected),out,size,(got,total)->check(total==size));
            check(Arrays.equals(expected,out.toByteArray()));
        }
        for(long size:new long[]{sample.length+1,sample.length-1,-1}) {
            ByteArrayOutputStream out=new ByteArrayOutputStream();
            try {
                DocumentCopy.copy(new ByteArrayInputStream(sample),out,size,(got,total)->{
                    if(size==-1 && got>65536)throw new InterruptedIOException();
                });
                throw new AssertionError();
            }catch(IOException expected){if(size==-1)check(out.size()==65536);}
        }
        check(DocumentCopy.safeName("..").equals("document"));
        check(!DocumentCopy.safeName("../test.mp4").contains("/"));
        check(DocumentCopy.safeName("样本".repeat(100)+".mp4").endsWith(".mp4"));
        // A09: extension-preserving truncation keeps prefix, cleans leading dots, safe with surrogate pairs.
        String longTitle="2026_Important_Prefix_"+"x".repeat(80)+".mp4";
        String trunc=DocumentCopy.safeName(longTitle);
        check(trunc.startsWith("2026_Important_Prefix_") && trunc.endsWith(".mp4")
            && trunc.codePointCount(0,trunc.length())<=60);
        String dotName="."+"a".repeat(70)+".mp4";
        String cleanedDot=DocumentCopy.safeName(dotName);
        check(!cleanedDot.startsWith(".") && cleanedDot.endsWith(".mp4")
            && cleanedDot.codePointCount(0,cleanedDot.length())<=60);
        String emojiName="\uD83D\uDE00".repeat(40)+".mp4";
        String cleanedEmoji=DocumentCopy.safeName(emojiName);
        check(cleanedEmoji.endsWith(".mp4") && cleanedEmoji.codePointCount(0,cleanedEmoji.length())<=60);
        for(int i=0;i<cleanedEmoji.length();i++) {
            char ch=cleanedEmoji.charAt(i);
            if(Character.isHighSurrogate(ch)) {
                check(i+1<cleanedEmoji.length() && Character.isLowSurrogate(cleanedEmoji.charAt(i+1)));
                i++;
            } else check(!Character.isLowSurrogate(ch));
        }
        check(DocumentCopy.urlFileName(null).equals("media.bin"));
        check(DocumentCopy.urlFileName("https://example.org/").equals("media.bin"));
        check(DocumentCopy.urlFileName("https://example.org/.mp4").equals("media.mp4"));
        check(DocumentCopy.urlFileName("https://example.org/dir/%E4%B8%AD%E6%96%87%20clip.mkv?token=secret").equals("中文 clip.mkv"));
        check(DocumentCopy.biliPartFileName("超长标题"+"测试".repeat(40),"BV1234567890",2,64)
            .matches("超长标题.*-BV1234567890-P2-64\\.mp4"));
        check(DocumentCopy.biliPartFileName(null,"BV1234567890",1,80).equals("BV1234567890-P1-80.mp4"));
        System.out.println("PASS 19 document checks");
    }
}
