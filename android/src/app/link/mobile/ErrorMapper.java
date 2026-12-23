package app.link.mobile;

import java.io.*;
import java.net.*;
import javax.net.ssl.SSLException;

/** Maps transfer failures to stable, privacy-safe Chinese user messages. */
final class ErrorMapper {
    static String classify(Throwable e,boolean wifiOnly,boolean isDoc,boolean closing,boolean paused,boolean timedOut) {
        if(closing)return ServiceExit.notice(timedOut);
        if(paused)return "已暂停";
        if(e instanceof RangeFile.OfflineException) {
            return wifiOnly?"未连接 Wi-Fi，请连接后继续。":"网络未恢复，请联网后继续下载。";
        }
        if(RangeFile.isLowSpace(e)) {
            return "手机存储空间不足，请清理后重试。";
        }
        if(isDoc) {
            return "读取或保存失败，请检查授权、网络和空间后重新选择文件。";
        }
        if(e instanceof RangeFile.HttpStatusException) {
            int code=((RangeFile.HttpStatusException)e).status;
            if(code==401 || code==403)return "访问被拒绝（HTTP "+code+"），链接可能已过期。";
            if(code==404 || code==410)return "文件不存在或已失效（HTTP "+code+"）。";
            if(code==429)return "请求过于频繁（HTTP 429），请稍后重试。";
            if(code>=500 && code<=599)return "服务器暂时不可用（HTTP "+code+"），请稍后重试。";
            return "来源返回异常（HTTP "+code+"），请刷新链接。";
        }
        if(e instanceof RangeFile.Invalid) {
            return "来源不可用，请刷新链接。";
        }
        for(Throwable cur=e;cur!=null;cur=cur.getCause()) {
            if(cur instanceof SSLException)
                return "HTTPS 安全连接验证失败，请检查网络或系统时间。";
            if(cur instanceof UnknownHostException || cur instanceof ConnectException || cur instanceof SocketTimeoutException)
                return "网络连接超时或无法访问服务器，请检查网络后重试。";
        }
        return "下载或合并未完成，请检查网络、存储空间后重试。";
    }
}
