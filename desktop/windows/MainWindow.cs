using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;
using System.Runtime.InteropServices;

namespace DevFlow;

internal sealed class MainWindow : Form
{
    private static readonly Color Accent = Color.FromArgb(19, 91, 73);
    private static readonly Color Ink = Color.FromArgb(32, 49, 45);
    private static readonly Color Muted = Color.FromArgb(88, 105, 100);
    private static readonly Color Background = Color.FromArgb(246, 248, 247);
    private static readonly Color Selection = Color.FromArgb(222, 237, 230);
    private readonly Uri server;
    private readonly Panel sidebar = new() { Dock = DockStyle.Left, Width = 224, BackColor = Background };
    private readonly Panel nav = new() { Dock = DockStyle.Fill, AutoScroll = true };
    private readonly Panel content = new() { Dock = DockStyle.Fill, BackColor = Color.White };
    private readonly Button[] items = new Button[ClientPolicy.Pages.Length];
    private readonly List<Label> groups = [];
    private readonly ToolTip tips = new();
    private readonly Button back = Flat("\uE72B");
    private readonly Button forward = Flat("\uE72A");
    private readonly Button reload = Flat("\uE72C");
    private readonly Button change = Flat("");
    private readonly TableLayoutPanel problem = new() { Dock = DockStyle.Fill, ColumnCount = 1, RowCount = 3 };
    private readonly Label status = new() { AutoSize = true, Anchor = AnchorStyles.None, TextAlign = ContentAlignment.MiddleCenter };
    private readonly Button retry = Flat("");
    private readonly Button notice = Flat("");
    private WebView2? browser;
    private int selected = 0;
    private string route = "/";
    private bool starting;
    private bool unsaved;
    internal bool English { get; private set; }
    internal Uri? NextServer { get; private set; }

    internal MainWindow(Uri origin, bool english)
    {
        SuspendLayout();
        server = origin;
        English = english;
        AutoScaleDimensions = new(96f, 96f);
        AutoScaleMode = AutoScaleMode.Dpi;
        Font = new Font("Segoe UI", 10);
        ForeColor = Ink;
        BackColor = Color.White;
        StartPosition = FormStartPosition.CenterScreen;
        ClientSize = new(1280, 850);
        Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
        BuildNavigation();
        problem.RowStyles.Add(new RowStyle(SizeType.Percent, 50));
        problem.RowStyles.Add(new RowStyle(SizeType.AutoSize));
        problem.RowStyles.Add(new RowStyle(SizeType.Percent, 50));
        status.Anchor = AnchorStyles.Bottom;
        status.Margin = new Padding(10, 10, 10, 16);
        status.MaximumSize = new Size(570, 0);
        retry.Anchor = AnchorStyles.None;
        retry.Size = new Size(168, 39);
        retry.ForeColor = Accent;
        retry.BackColor = Selection;
        problem.Controls.Add(status, 0, 0);
        problem.Controls.Add(retry, 0, 1);
        content.Controls.Add(problem);
        Controls.Add(content);
        notice.Dock = DockStyle.Top;
        notice.Height = 60;
        notice.Visible = false;
        notice.Click += (_, _) => notice.Visible = false;
        Controls.Add(notice);
        Controls.Add(sidebar);
        retry.Click += async (_, _) => await StartBrowser();
        back.Click += (_, _) => { if (browser?.CanGoBack == true) browser.GoBack(); };
        forward.Click += (_, _) => { if (browser?.CanGoForward == true) browser.GoForward(); };
        reload.Click += async (_, _) =>
        {
            if (problem.Visible) await StartBrowser();
            else browser?.Reload();
        };
        change.Click += (_, _) =>
        {
            using var dialog = new ConnectionDialog(server, English);
            if (dialog.ShowDialog(this) != DialogResult.OK || dialog.Server is null) return;
            if (dialog.Server == server)
            {
                if (problem.Visible && retry.Visible) retry.PerformClick();
                return;
            }
            if (!ConfirmDiscard()) return;
            unsaved = false;
            route = "/";
            NextServer = dialog.Server;
            English = dialog.English;
            Close();
        };
        Localize();
        Load += (_, _) => FitDisplay();
        DpiChanged += (_, _) => BeginInvoke(() => { if (!IsDisposed) FitDisplay(); });
        Shown += async (_, _) => await StartBrowser();
        ResumeLayout(true);
    }

    private bool ConfirmDiscard() => !unsaved || MessageBox.Show(this,
        English ? "Discard unsaved changes?" : "要放弃未保存的修改吗？",
        "DevFlow", MessageBoxButtons.YesNo, MessageBoxIcon.Warning,
        MessageBoxDefaultButton.Button2) == DialogResult.Yes;

    protected override void OnFormClosing(FormClosingEventArgs e)
    {
        if (e.CloseReason == CloseReason.UserClosing && !ConfirmDiscard()) e.Cancel = true;
        base.OnFormClosing(e);
    }

    private void FitDisplay()
    {
        var area = Screen.FromControl(this).WorkingArea;
        MinimumSize = new Size(Math.Min(area.Width, LogicalToDeviceUnits(860)),
            Math.Min(area.Height, LogicalToDeviceUnits(540)));
        if (WindowState != FormWindowState.Normal) return;
        int width = Math.Min(Width, area.Width);
        int height = Math.Min(Height, area.Height);
        SetBounds(Math.Clamp(Left, area.Left, area.Right - width),
            Math.Clamp(Top, area.Top, area.Bottom - height), width, height);
    }

    private static Button Flat(string text)
    {
        var button = new Button
        {
            Text = text, FlatStyle = FlatStyle.Flat, ForeColor = Ink, BackColor = Background,
            UseMnemonic = false, Cursor = Cursors.Hand, UseVisualStyleBackColor = false
        };
        button.FlatAppearance.BorderSize = 0;
        button.FlatAppearance.MouseOverBackColor = Color.FromArgb(232, 239, 235);
        button.FlatAppearance.MouseDownBackColor = Selection;
        return button;
    }

    private void BuildNavigation()
    {
        var heading = new Panel { Height = 65, Dock = DockStyle.Top };
        heading.Controls.Add(new Label
        {
            Text = "DevFlow", Location = new(15, 17), AutoSize = true,
            ForeColor = Ink, Font = new Font("Segoe UI", 14, FontStyle.Bold)
        });
        int left = 119;
        foreach (var b in new[] { back, forward, reload })
        {
            b.Font = new Font("Segoe MDL2 Assets", 10);
            b.SetBounds(left, 18, 30, 30);
            heading.Controls.Add(b);
            left += 32;
        }
        back.Enabled = forward.Enabled = false;
        int top = 0;
        for (int i = 0; i < items.Length; i++)
        {
            if (i is 0 or 3 or 8)
            {
                var group = new Label { ForeColor = Muted, AutoSize = true, Location = new(18, top + 9),
                    Font = new Font("Segoe UI", 9) };
                groups.Add(group);
                nav.Controls.Add(group);
                top += 33;
            }
            int index = i;
            var b = items[i] = Flat("");
            b.SetBounds(8, top, nav.Width - 16, 39);
            b.Anchor = AnchorStyles.Top | AnchorStyles.Left | AnchorStyles.Right;
            b.Padding = new Padding(34, 0, 0, 0);
            b.TextAlign = ContentAlignment.MiddleLeft;
            b.Click += (_, _) => OpenPage(index);
            b.Paint += (_, args) =>
            {
                using var iconFont = new Font("Segoe MDL2 Assets", 11);
                TextRenderer.DrawText(args.Graphics, ClientPolicy.Pages[index].Glyph,
                    iconFont, new Rectangle(0, 0, b.Padding.Left, b.Height), b.ForeColor,
                    TextFormatFlags.HorizontalCenter | TextFormatFlags.VerticalCenter);
            };
            nav.Controls.Add(b);
            top += 41;
        }
        var footer = new Panel { Height = 72, Dock = DockStyle.Bottom };
        var host = new Label { Location = new(18, 6), Size = new(182, 23), AutoEllipsis = true,
            Text = server.Authority, ForeColor = Muted, Font = new Font("Segoe UI", 9) };
        tips.SetToolTip(host, server.GetLeftPart(UriPartial.Authority));
        change.SetBounds(9, 29, 188, 35);
        change.TextAlign = ContentAlignment.MiddleLeft;
        change.Padding = new Padding(7, 0, 0, 0);
        footer.Controls.AddRange([host, change]);
        sidebar.Controls.AddRange([nav, heading, footer]);
    }

    private void Localize()
    {
        groups[0].Text = English ? "My work" : "我的工作";
        groups[1].Text = English ? "Daily tools" : "日常工具";
        groups[2].Text = English ? "Plugins" : "插件";
        change.Text = English ? "Change server" : "更换服务";
        retry.Text = English ? "Reconnect" : "重新连接";
        foreach (var (button, name) in new[]
        {
            (back, English ? "Back" : "后退"),
            (forward, English ? "Forward" : "前进"),
            (reload, English ? "Refresh" : "刷新")
        })
        {
            button.AccessibleName = name;
            tips.SetToolTip(button, name);
        }
        for (int i = 0; i < items.Length; i++)
        {
            var name = ClientPolicy.Pages[i].Name(English);
            items[i].Text = name;
            tips.SetToolTip(items[i], $"{name}   Ctrl+{(i + 1) % 10}");
        }
        SelectPage(selected);
    }

    private void SelectPage(int index)
    {
        selected = index;
        Text = index < 0 ? "DevFlow" : ClientPolicy.Pages[index].Name(English) + "  ·  DevFlow";
        for (int i = 0; i < items.Length; i++)
        {
            items[i].BackColor = i == index ? Selection : Background;
            items[i].ForeColor = i == index ? Accent : Ink;
        }
    }

    private void OpenPage(int index)
    {
        route = ClientPolicy.Pages[index].Path;
        SelectPage(index);
        // The initial navigation below uses the most recently requested route.
        if (starting) return;
        notice.Visible = false;
        if (problem.Visible || browser?.CoreWebView2 is not { } core) { retry.PerformClick(); return; }
        core.Navigate(new Uri(server, route).AbsoluteUri);
    }

    private bool NavigateShortcut(Keys keyData)
    {
        if ((keyData & Keys.Modifiers) != Keys.Control) return false;
        int key = (int)(keyData & Keys.KeyCode);
        int index = ClientPolicy.Shortcut(key - (int)Keys.D0);
        if (index < 0) index = ClientPolicy.Shortcut(key - (int)Keys.NumPad0);
        if (index < 0) return false;
        OpenPage(index);
        return true;
    }

    protected override bool ProcessCmdKey(ref Message msg, Keys keyData) =>
        NavigateShortcut(keyData) || base.ProcessCmdKey(ref msg, keyData);

    private void NavigationBlocked(bool connecting)
    {
        if (connecting)
        {
            ShowMessage(English
                ? "This address redirected outside the team server. Check the HTTPS address with your administrator and select Change server."
                : "服务跳转到了其他地址，已阻止。请向管理员核对 HTTPS 地址，点击左下角的“更换服务”。", true);
            return;
        }
        notice.Text = English
            ? "External link blocked. To open a trusted HTTPS link, copy it to your browser. Click to dismiss."
            : "外部链接已拦截。如需查看可信的 HTTPS 链接，请手动复制到浏览器。点击关闭。";
        notice.Visible = true;
    }

    private void ShowMessage(string message, bool canRetry)
    {
        problem.Visible = true;
        problem.BringToFront();
        status.Text = message;
        retry.Visible = canRetry;
        back.Enabled = forward.Enabled = false;
    }

    private async Task StartBrowser()
    {
        if (starting || !ConfirmDiscard()) return;
        unsaved = false;
        starting = true;
        notice.Visible = false;
        ShowMessage(English ? "Connecting…" : "正在连接…", false);
        browser?.Dispose();
        browser = null;
        try
        {
            string profile = Path.Combine(Program.Root, "WebView", ClientPolicy.ProfileKey(server));
            var env = await CoreWebView2Environment.CreateAsync(null, profile);
            if (IsDisposed || Disposing) return;
            var view = new WebView2 { Dock = DockStyle.Fill, AllowExternalDrop = false };
            view.KeyDown += (_, e) =>
            {
                if (NavigateShortcut(e.KeyData)) e.SuppressKeyPress = true;
            };
            browser = view;
            content.Controls.Add(view);
            problem.BringToFront();
            await view.EnsureCoreWebView2Async(env);
            if (IsDisposed || view.IsDisposed) return;
            var core = view.CoreWebView2;
            core.Settings.UserAgent += ClientPolicy.DesktopAgent(English);
            core.Settings.AreHostObjectsAllowed = false;
            core.Settings.IsPasswordAutosaveEnabled = false;
            core.Settings.IsGeneralAutofillEnabled = false;
            core.Settings.IsBuiltInErrorPageEnabled = false;
            ulong navigation = 0;
            core.NavigationStarting += (_, e) =>
            {
                navigation = e.NavigationId;
                if (ClientPolicy.Matches(server, e.Uri))
                {
                    if (!view.IsDisposed) route = ClientPolicy.ReconnectRoute(server, e.Uri);
                    return;
                }
                e.Cancel = true;
                if (!view.IsDisposed) NavigationBlocked(problem.Visible);
            };
            core.FrameNavigationStarting += (_, e) => e.Cancel = !ClientPolicy.AllowsFrame(server, e.Uri);
            core.LaunchingExternalUriScheme += (_, e) =>
            {
                e.Cancel = true;
                if (e.IsUserInitiated && !view.IsDisposed) NavigationBlocked(false);
            };
            core.DownloadStarting += (_, e) =>
            {
                if (ClientPolicy.AllowsDownload(server, e.DownloadOperation.Uri)) return;
                e.Cancel = true;
                if (!view.IsDisposed) NavigationBlocked(false);
            };
            core.NewWindowRequested += (_, e) =>
            {
                e.Handled = true;
                var target = e.Uri;
                if (!e.IsUserInitiated || view.IsDisposed) return;
                if (ClientPolicy.Matches(server, target))
                    BeginInvoke(() => { if (!view.IsDisposed) core.Navigate(target); });
                else NavigationBlocked(false);
            };
            core.SourceChanged += (_, e) =>
            {
                if (view.IsDisposed || !ClientPolicy.Matches(server, core.Source)) return;
                if (e.IsNewDocument) unsaved = false;
                int index = ClientPolicy.Index(server, core.Source);
                route = ClientPolicy.ReconnectRoute(server, core.Source);
                SelectPage(index);
            };
            core.HistoryChanged += (_, _) =>
            {
                if (view.IsDisposed) return;
                back.Enabled = core.CanGoBack;
                forward.Enabled = core.CanGoForward;
            };
            core.WebMessageReceived += (_, e) =>
            {
                if (view.IsDisposed || !ClientPolicy.Matches(server, e.Source)) return;
                string value;
                try { value = e.TryGetWebMessageAsString(); }
                catch (Exception ex) when (ex is ArgumentException or COMException) { return; }
                if (ClientPolicy.DraftState(value) is bool edited)
                {
                    unsaved = edited;
                    return;
                }
                if (!ClientPolicy.IsLocale(value) || English == (value == "en-US")) return;
                English = value == "en-US";
                Localize();
                Program.Save(server, English);
            };
            core.NavigationCompleted += (_, e) =>
            {
                if (view.IsDisposed || e.NavigationId != navigation) return;
                if (e.WebErrorStatus == CoreWebView2WebErrorStatus.OperationCanceled)
                {
                    // WebView2 can cancel a navigation through the editor's beforeunload prompt.
                    if (!problem.Visible && ClientPolicy.Matches(server, core.Source))
                    {
                        var current = ClientPolicy.Index(server, core.Source);
                        route = ClientPolicy.ReconnectRoute(server, core.Source);
                        SelectPage(current);
                    }
                    if (problem.Visible && !retry.Visible)
                        ShowMessage(English ? "Connection cancelled. Reconnect to try again." : "连接已取消，请重新连接。", true);
                    return;
                }
                if (e.IsSuccess && e.HttpStatusCode < 400)
                {
                    problem.Visible = false;
                    view.Focus();
                }
                else ShowMessage(English
                    ? "Cannot open " + server.Authority + ". Check the server address and network connection."
                    : "无法打开 " + server.Authority + "。请检查服务地址和网络连接。", true);
            };
            core.ProcessFailed += (_, e) =>
            {
                if (!view.IsDisposed && e.ProcessFailedKind is CoreWebView2ProcessFailedKind.BrowserProcessExited
                        or CoreWebView2ProcessFailedKind.RenderProcessExited)
                    ShowMessage(English ? "WebView closed. Reconnect to continue." : "网页进程已退出，重新连接后可继续。", true);
            };
            core.Navigate(new Uri(server, route).AbsoluteUri);
        }
        catch (WebView2RuntimeNotFoundException)
        {
            if (!IsDisposed) ShowMessage(English
                ? "Microsoft Edge WebView2 Runtime is missing. Install the Evergreen Runtime from Microsoft, then reconnect.\nhttps://developer.microsoft.com/microsoft-edge/webview2/"
                : "缺少 Microsoft Edge WebView2 运行时。请从微软官网下载 Evergreen 运行时，安装后重新连接。\nhttps://developer.microsoft.com/microsoft-edge/webview2/", true);
        }
        catch (NotImplementedException)
        {
            if (!IsDisposed) ShowMessage(English
                ? "Update Microsoft Edge WebView2 Runtime, then reconnect."
                : "请先更新 Microsoft Edge WebView2 运行时，再重新连接。", true);
        }
        catch (Exception ex) when (ex is COMException or IOException or InvalidOperationException
                                    or UnauthorizedAccessException or ArgumentException or DllNotFoundException)
        {
            if (!IsDisposed) ShowMessage(English
                ? "Cannot start WebView2. Check the runtime and local folder permissions."
                : "无法启动 WebView2，请检查运行时与本机应用目录权限。", true);
        }
        finally { starting = false; }
    }

    protected override void Dispose(bool disposing)
    {
        if (disposing) tips.Dispose();
        base.Dispose(disposing);
    }
}
