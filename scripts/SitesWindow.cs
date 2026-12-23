// Windows WebView2. Only an explicit selection of a playing HTML video can leave this window.
using System;
using System.Drawing;
using System.IO;
using System.Text;
using System.Windows.Forms;
using System.Web.Script.Serialization;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;
using Map = System.Collections.Generic.Dictionary<string,string>;

sealed class SitesWindow : Form {
    static readonly Map Names = new Map { {"douyin","抖音"}, {"xiaohongshu","小红书"}, {"kuaishou","快手"} };
    readonly JavaScriptSerializer json = new JavaScriptSerializer { MaxJsonLength = 32768 };
    readonly WebView2 web = new WebView2 { Dock = DockStyle.Fill };
    readonly Label status = new Label { Dock = DockStyle.Fill, TextAlign = ContentAlignment.MiddleLeft };
    readonly Button use = new Button { Dock = DockStyle.Right, Width = 160, Enabled = false,
        FlatStyle = FlatStyle.Flat, BackColor = Color.FromArgb(28,28,28), ForeColor = Color.White };
    readonly string site, action, url;
    int result = 1;
    bool busy;

    [STAThread]
    static int Main(string[] args) {
        try {
            var request = args.Length == 1 && args[0] == "--self-test"
                ? new Map {{"site","douyin"}, {"action","test"}, {"url",""}}
                : new JavaScriptSerializer { MaxJsonLength = 32768 }.Deserialize<Map>(Console.ReadLine());
            if (!Names.ContainsKey(request["site"])) return 2;
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            using (var view = new SitesWindow(request)) {
                Application.Run(view);
                return view.result;
            }
        } catch { return 3; }
    }

    SitesWindow(Map request) {
        site = request["site"];
        action = request["action"];
        url = request["url"];
        Text = "Luma   ·   " + Names[site] + "   ·   独立网页";
        BackColor = Color.White;
        Font = new Font("Microsoft YaHei UI", 10);
        Size = new Size(1120, 790);
        MinimumSize = new Size(810, 540);
        StartPosition = FormStartPosition.CenterScreen;
        if (action == "test" || action == "clear") { ShowInTaskbar = false; Opacity = 0; }
        var bar = new Panel { Dock = DockStyle.Top, Height = 84, Padding = new Padding(22,17,22,17) };
        use.Text = action == "pick" ? "使用当前视频" : "完成，返回 Luma";
        status.Text = "正在打开" + Names[site] + "…";
        bar.Controls.Add(status);
        bar.Controls.Add(use);
        Controls.Add(web);
        Controls.Add(bar);
        Shown += Init;
        use.Click += Submit;
    }

    bool Allowed(string address) {
        Uri u;
        if (!Uri.TryCreate(address, UriKind.Absolute, out u) || u.Scheme != "https"
            || u.UserInfo.Length != 0 || !u.IsDefaultPort) return false;
        string root = site + ".com";
        if (u.Host == root || u.Host.EndsWith("." + root, StringComparison.Ordinal)) return true;
        if (site == "douyin") return u.Host == "www.iesdouyin.com" || u.Host == "iesdouyin.com";
        if (site == "kuaishou") return u.Host == "m.gifshow.com" || u.Host == "v.m.chenzhongtech.com";
        return u.Host == "xhslink.com" || u.Host == "www.xhslink.com"
            || u.Host == "xhslink.cn" || u.Host == "www.xhslink.cn";
    }

    const string SelectVideo = @"(() => {
        const playing = Array.from(document.querySelectorAll('video')).filter(v => {
            const r = v.getBoundingClientRect(), s = getComputedStyle(v);
            return !v.paused && !v.ended && !v.mediaKeys && v.readyState >= 2 &&
                Number.isFinite(v.duration) && v.duration > 0 && s.visibility === 'visible' && +s.opacity > 0 &&
                Math.min(innerWidth,r.right)-Math.max(0,r.left) > 80 &&
                Math.min(innerHeight,r.bottom)-Math.max(0,r.top) > 80;
        });
        if (playing.length !== 1) return null;
        const v = playing[0];
        if (!v.currentSrc.startsWith('https://') || v.currentSrc.length > 8192) return null;
        return {url:v.currentSrc, title:document.title.slice(0,160), seconds:v.duration};
    })()";

    async void Init(object sender, EventArgs e) {
        try {
            bool test = action == "test";
            web.CreationProperties = new CoreWebView2CreationProperties {
                IsInPrivateModeEnabled = test,
                UserDataFolder = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                    "LinkDownloadDesktop", test ? "Sites.SelfTest" : "Sites." + site)
            };
            await web.EnsureCoreWebView2Async();
            var core = web.CoreWebView2;
            core.Settings.AreDevToolsEnabled = false;
            core.Settings.IsPasswordAutosaveEnabled = false;
            core.Settings.IsGeneralAutofillEnabled = false;
            core.Settings.AreHostObjectsAllowed = false;
            core.Settings.IsWebMessageEnabled = false;
            core.DownloadStarting += (s,a) => a.Cancel = true;
            core.PermissionRequested += (s,a) => a.State = CoreWebView2PermissionState.Deny;
            core.NewWindowRequested += (s,a) => a.Handled = true;
            if (test) {
                await core.ExecuteScriptAsync(@"document.body.innerHTML='<video width=300 height=180></video>';
                    const v = document.querySelector('video');
                    Object.defineProperties(v, {paused:{value:false},readyState:{value:4},
                        duration:{value:10},currentSrc:{value:'https://example.invalid/a.mp4', configurable:true}});");
                string ok = await core.ExecuteScriptAsync(SelectVideo);
                await core.ExecuteScriptAsync("Object.defineProperty(document.querySelector('video'),'currentSrc',{value:'blob:unavailable'});");
                string bad = await core.ExecuteScriptAsync(SelectVideo);
                result = ok.Contains("a.mp4") && bad == "null" && core.Profile.IsInPrivateModeEnabled &&
                    !Allowed("https://douyin.com.example.org/") && Allowed("https://www.douyin.com/") ? 0 : 4;
                Close(); return;
            }
            if (action == "clear") {
                await core.Profile.ClearBrowsingDataAsync();
                result = 0; Close(); return;
            }
            if ((action != "pick" && action != "login") || !Allowed(url)) { result = 2; Close(); return; }
            core.NavigationStarting += (s,a) => { a.Cancel = !Allowed(a.Uri); if (!a.Cancel) use.Enabled = false; };
            core.NavigationCompleted += (s,a) => {
                use.Enabled = !busy && a.IsSuccess && Allowed(core.Source);
                status.Text = !use.Enabled ? "网页加载失败，请关闭后重试。" :
                    new Uri(core.Source).Host + "\n" + (action == "pick" ?
                    "请核对作品并播放。仅选择有权保存的视频，支持普通 MP4。" :
                    "请在官网自行登录。登录状态保存在此设备的独立窗口中。");
            };
            core.Navigate(url);
        } catch { result = 3; Close(); }
    }

    async void Submit(object sender, EventArgs e) {
        if (busy) return;
        if (action == "login") { result = 0; Close(); return; }
        busy = true;
        use.Enabled = false;
        try {
            var core = web.CoreWebView2;
            string page = core.Source;
            if (!Allowed(page)) return;
            var data = json.Deserialize<System.Collections.Generic.Dictionary<string,object>>(
                await core.ExecuteScriptAsync(SelectVideo));
            if (data == null || page != core.Source) {
                status.Text = "请只播放当前作品再试。\n分段流、受保护视频和未提供直接地址的页面暂不支持。";
                return;
            }
            // Do not pass tracking or share credentials to the app.
            var uri = new Uri(page);
            string clean = uri.GetLeftPart(UriPartial.Path);
            string modal = System.Web.HttpUtility.ParseQueryString(uri.Query)["modal_id"];
            if (site == "douyin" && uri.AbsolutePath.TrimEnd('/') == "/discover" && modal != null)
                clean += "?modal_id=" + Uri.EscapeDataString(modal);
            data["page"] = clean;
            using (var writer = new StreamWriter(Console.OpenStandardOutput(), new UTF8Encoding(false)))
                writer.Write(json.Serialize(data));
            result = 0; Close();
        } catch { if (!IsDisposed) status.Text = "未能读取当前作品，请重试。"; }
        finally { busy = false; if (!IsDisposed) use.Enabled = true; }
    }
}
