namespace DevFlow;

internal sealed class ConnectionDialog : Form
{
    internal Uri? Server { get; private set; }
    internal bool English { get; private set; }
    private readonly Label title = new() { Text = "DevFlow", AutoSize = true, Location = new(28, 20) };
    private readonly Label label = new() { AutoSize = true, Location = new(28, 81) };
    private readonly TextBox input = new() { Location = new(30, 109), Width = 454, MaxLength = 512 };
    private readonly Label help = new() { Location = new(28, 147), Size = new(463, 76) };
    private readonly Button language = new() { Location = new(399, 22), Size = new(86, 34) };
    private readonly Button connect = new() { Location = new(374, 237), Size = new(110, 38) };
    private readonly Button cancel = new() { Location = new(250, 237), Size = new(110, 38), DialogResult = DialogResult.Cancel };

    internal ConnectionDialog(Uri? current, bool english)
    {
        SuspendLayout();
        English = english;
        AutoScaleDimensions = new(96f, 96f);
        AutoScaleMode = AutoScaleMode.Dpi;
        Font = new Font("Segoe UI", 10);
        Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
        ClientSize = new(515, 301);
        BackColor = Color.White;
        StartPosition = current is null ? FormStartPosition.CenterScreen : FormStartPosition.CenterParent;
        FormBorderStyle = FormBorderStyle.FixedDialog;
        MaximizeBox = MinimizeBox = false;
        title.Font = new Font("Segoe UI", 18, FontStyle.Bold);
        connect.FlatStyle = FlatStyle.Flat;
        connect.BackColor = Color.FromArgb(23, 101, 83);
        connect.ForeColor = Color.White;
        foreach (var b in new[] { language, cancel })
        {
            b.FlatStyle = FlatStyle.Flat;
            b.FlatAppearance.BorderColor = Color.FromArgb(216, 223, 220);
        }
        input.Text = current?.GetLeftPart(UriPartial.Authority) ?? "";
        input.PlaceholderText = "https://devflow.example.com";
        input.TabIndex = 0;
        connect.TabIndex = 1;
        cancel.TabIndex = 2;
        language.TabIndex = 3;
        language.Visible = current is null;
        AcceptButton = connect;
        CancelButton = cancel;
        Controls.AddRange([title, label, input, help, language, connect, cancel]);
        language.Click += (_, _) => { English = !English; UpdateLabels(); };
        input.TextChanged += (_, _) => UpdateLabels();
        connect.Click += (_, _) =>
        {
            if (ClientPolicy.TryServer(input.Text, out var url))
            {
                Server = url;
                DialogResult = DialogResult.OK;
                return;
            }
            help.ForeColor = Color.FromArgb(155, 55, 33);
            help.Text = English
                ? "Enter an HTTP or HTTPS server address with no path, query, or sign-in details."
                : "请填写 HTTP 或 HTTPS 服务根地址，去掉页面路径、查询参数和登录信息。";
            input.Focus();
        };
        UpdateLabels();
        ResumeLayout(true);
    }

    private void UpdateLabels()
    {
        Text = English ? "Connect to DevFlow" : "连接 DevFlow";
        label.Text = input.AccessibleName = English ? "Team server address" : "团队服务地址";
        language.Text = English ? "中文" : "English";
        connect.Text = English ? "Connect" : "连接";
        cancel.Text = English ? "Cancel" : "取消";
        help.ForeColor = Color.FromArgb(76, 91, 89);
        bool cleartext = input.Text.TrimStart().StartsWith("http://", StringComparison.OrdinalIgnoreCase);
        if (cleartext) help.ForeColor = Color.FromArgb(155, 55, 33);
        help.Text = cleartext
            ? (English ? "HTTP is not encrypted. Use it only on a trusted network; prefer HTTPS for work accounts."
                       : "HTTP 不加密。仅在可信网络使用，工作账号建议用 HTTPS。")
            : (English ? "Enter your team's HTTP or HTTPS address, e.g. http://192.168.1.105:8000."
                       : "填写团队提供的 HTTP 或 HTTPS 地址，例如 http://192.168.1.105:8000。");
    }
}
