// Luma's opt-in, one-share WebView2 window. No session cookie leaves WebView2.
using System;
using System.Collections.Generic;
using System.Drawing;
using System.IO;
using System.Net;
using System.Net.Http;
using System.Text;
using System.Text.RegularExpressions;
using System.Web;
using System.Web.Script.Serialization;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;
using Map = System.Collections.Generic.Dictionary<string,object>;

sealed class ChannelsWindow : Form {
    const string Home = "https://yuanbao.tencent.com/";
    const string Viewer = "https://channels.weixin.qq.com/";
    readonly WebView2 web = new WebView2 { Dock = DockStyle.Fill };
    readonly Button submit = new Button { Text = "同意并解析这条链接", Width = 178, Height = 40, Enabled = false };
    readonly Label state = new Label { AutoSize = false, Dock = DockStyle.Fill, TextAlign = ContentAlignment.MiddleLeft };
    readonly JavaScriptSerializer json = new JavaScriptSerializer { MaxJsonLength = 1048576, RecursionLimit = 40 };
    readonly Timer timeout = new Timer { Interval = 25000 };
    readonly string code;
    readonly bool test;
    string waiting;
    bool busy;
    int result = 1;

    [STAThread]
    static int Main(string[] args) {
        try {
            var test = args.Length == 1 && args[0] == "--self-test";
            string code = test ? "test" : Console.ReadLine();
            if (code == null || !Regex.IsMatch(code, @"\A[a-zA-Z0-9_-]{1,128}\z")) return 2;
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            using (var window = new ChannelsWindow(code, test)) {
                Application.Run(window);
                return window.result;
            }
        } catch { return 3; }
    }

    ChannelsWindow(string id, bool selfTest) {
        code = id;
        test = selfTest;
        Text = "Luma   ·   腾讯元宝登录   ·   仅本次有效";
        Font = new Font("Microsoft YaHei UI", 10);
        BackColor = Color.White;
        Size = new Size(980, 770);
        MinimumSize = new Size(790, 520);
        StartPosition = FormStartPosition.CenterScreen;
        if (test) { ShowInTaskbar = false; Opacity = 0; }
        var bar = new Panel { Dock = DockStyle.Top, Height = 104, Padding = new Padding(20, 8, 20, 8) };
        submit.Anchor = AnchorStyles.Top | AnchorStyles.Right;
        submit.FlatStyle = FlatStyle.Flat;
        submit.BackColor = Color.FromArgb(26,26,26);
        submit.ForeColor = Color.White;
        bar.Controls.Add(state);
        bar.Controls.Add(submit);
        submit.BringToFront();
        bar.Resize += (s,e) => { submit.Location = new Point(bar.Width-200,31); state.Padding = new Padding(0,0,200,0); };
        state.Text = "正在打开腾讯元宝的独立登录窗口…";
        Controls.Add(web);
        Controls.Add(bar);
        submit.Click += Submit;
        timeout.Tick += (s,e) => Reset("解析超时，请检查网络或重新登录。");
        Shown += Init;
    }

    static bool OnSite(string value, string home) {
        Uri u;
        return Uri.TryCreate(value, UriKind.Absolute, out u) && u.Scheme == "https"
            && u.IsDefaultPort && u.UserInfo.Length == 0 && u.Host == new Uri(home).Host;
    }

    void Reset(string message) {
        timeout.Stop();
        busy = false;
        waiting = null;
        submit.Enabled = web.Source != null && OnSite(web.Source.AbsoluteUri, Home);
        state.Text = message + "\n仅在确认后将这条视频号链接发给腾讯元宝，关闭即结束登录。\nweixin.qq.com/sph/" + code;
    }

    async void Init(object sender, EventArgs e) {
        try {
            web.CreationProperties = new CoreWebView2CreationProperties {
                IsInPrivateModeEnabled = true, UserDataFolder = Path.Combine(
                    Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                    "LinkDownloadDesktop", "Channels.WebView2")
            };
            await web.EnsureCoreWebView2Async();
            var core = web.CoreWebView2;
            if (!core.Profile.IsInPrivateModeEnabled) { result = 3; Close(); return; }
            core.Settings.AreDevToolsEnabled = false;
            core.Settings.IsPasswordAutosaveEnabled = false;
            core.Settings.IsGeneralAutofillEnabled = false;
            core.Settings.AreHostObjectsAllowed = false;
            core.DownloadStarting += (s,a) => a.Cancel = true;
            core.PermissionRequested += (s,a) => a.State = CoreWebView2PermissionState.Deny;
            core.NewWindowRequested += (s,a) => a.Handled = true;
            core.WebMessageReceived += Message;
            if (test) {
                var ready = await core.ExecuteScriptAsync("1+1");
                submit.Enabled = true;
                var center = new Point(submit.Left + submit.Width/2, submit.Top + submit.Height/2);
                result = ready == "2" && submit.Parent.GetChildAtPoint(center) == submit ? 0 : 3;
                Close();
                return;
            }
            core.NavigationStarting += (s,a) => {
                submit.Enabled = false;
                Uri u;
                if (!Uri.TryCreate(a.Uri, UriKind.Absolute, out u) || u.Scheme != "https" ||
                    !u.IsDefaultPort || u.UserInfo.Length > 0 ||
                    !(u.Host == "yuanbao.tencent.com" || u.Host.EndsWith(".qq.com", StringComparison.Ordinal)
                      || u.Host.EndsWith(".tencent.com", StringComparison.Ordinal))) a.Cancel = true;
            };
            core.NavigationCompleted += (s,a) => {
                if (!busy) Reset(a.IsSuccess && OnSite(core.Source, Home)
                    ? "请在下方登录腾讯元宝，再点击右侧按钮。"
                    : "请返回腾讯元宝首页后再解析。");
            };
            core.Navigate(Home);
        } catch { result = 3; Close(); }
    }

    async void Submit(object sender, EventArgs e) {
        if (busy || !OnSite(web.CoreWebView2.Source, Home)) return;
        busy = true;
        submit.Enabled = false;
        waiting = Guid.NewGuid().ToString("N");
        timeout.Start();
        state.Text = "正在请求当前分享的网页播放信息…";
        // Same-origin request in the user-controlled private window.
        string body = json.Serialize(new { type = "video_channel_url", scene = 1, url = "https://weixin.qq.com/sph/" + code });
        string script = @"(() => {
            if (location.origin !== 'https://yuanbao.tencent.com') return;
            const reply = value => chrome.webview.postMessage({ id: '" + waiting + @"', viewer: value });
            fetch('/api/weixin/get_parse_result', {method:'POST', redirect:'error', credentials:'same-origin',
                headers:{'Content-Type':'application/json'}, body:JSON.stringify(" + body + @")})
              .then(resp => resp.json()).then(data => reply(data?.data?.playable_url || ''))
              .catch(() => reply(''));
        })();";
        try { await web.CoreWebView2.ExecuteScriptAsync(script); }
        catch { if (!IsDisposed) Reset("请先登录腾讯元宝再重试。"); }
    }

    static Map Obj(Map obj, string name) {
        object v;
        return obj.TryGetValue(name, out v) && v is Map ? (Map)v : new Map();
    }
    static string Str(Map obj, string name) {
        object v;
        return obj.TryGetValue(name, out v) && v is string ? (string)v : "";
    }

    async void Message(object sender, CoreWebView2WebMessageReceivedEventArgs e) {
        if (waiting == null || !OnSite(e.Source, Home)) return;
        try {
            string message = e.WebMessageAsJson;
            if (message.Length > 16384) return;
            Map reply = json.Deserialize<Map>(message);
            if (reply == null || Str(reply, "id") != waiting) return;
            waiting = null;
            timeout.Stop();
            string value = Str(reply, "viewer");
            if (!OnSite(value, Viewer)) { Reset("元宝未返回可播放页面，请确认已登录且作品可访问。"); return; }
            var query = HttpUtility.ParseQueryString(new Uri(value).Query);
            string access = query["token"], item = query["eid"];
            if (String.IsNullOrEmpty(access) || String.IsNullOrEmpty(item)) {
                Reset("当前链接未提供有效的网页播放信息。"); return;
            }
            using (var client = new HttpClient(new HttpClientHandler { AllowAutoRedirect = false, UseCookies = false })) {
                client.Timeout = TimeSpan.FromSeconds(18);
                client.MaxResponseContentBufferSize = 1048576;
                client.DefaultRequestHeaders.Referrer = new Uri(Viewer + "finder-preview/pages/feed");
                client.DefaultRequestHeaders.Add("Origin", Viewer.TrimEnd('/'));
                client.DefaultRequestHeaders.UserAgent.ParseAdd("Luma/1.0");
                string body = json.Serialize(new { baseReq = new { generalToken = access }, exportId = item });
                using (var response = await client.PostAsync(Viewer + "finder-preview/api/feed/get_feed_info",
                       new StringContent(body, Encoding.UTF8, "application/json"))) {
                    response.EnsureSuccessStatusCode();
                    var data = Obj(json.Deserialize<Map>(await response.Content.ReadAsStringAsync()), "data");
                    if (IsDisposed) return;
                    var feed = Obj(data, "feedInfo");
                    var choices = new [] { Str(Obj(feed,"h264VideoInfo"),"videoUrl"),
                         Str(Obj(feed,"h265VideoInfo"),"videoUrl"), Str(feed,"videoUrl") };
                    if (Array.TrueForAll(choices, String.IsNullOrEmpty)) {
                        Reset("微信没有提供视频文件，请在微信中确认作品可用。"); return;
                    }
                    var output = json.Serialize(new { code = code, title = Str(feed,"description"),
                        author = Str(Obj(data,"authorInfo"),"nickname"), cover = Str(feed,"coverUrl"), urls = choices });
                    if (output.Length > 65536) throw new InvalidDataException();
                    using (var writer = new StreamWriter(Console.OpenStandardOutput(), new UTF8Encoding(false))) {
                        writer.Write(output);
                    }
                    result = 0;
                    Close();
                }
            }
        } catch { if (!IsDisposed) Reset("微信未返回可用视频，请检查网络与作品权限后重试。"); }
    }
}
