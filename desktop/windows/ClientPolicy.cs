using System.Diagnostics.CodeAnalysis;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;

namespace DevFlow;

internal sealed record Page(string Path, string Chinese, string English, string Glyph)
{
    internal string Name(bool english) => english ? English : Chinese;
}

internal static class ClientPolicy
{
    internal static readonly Page[] Pages =
    [
        new("/", "个人工作台", "My workspace", "\uE80F"),
        new("/mine", "我的任务", "My tasks", "\uE8FD"),
        new("/office", "虚拟办公室", "Virtual office", "\uE902"),
        new("/feature-02", "今日计划", "Today", "\uE787"),
        new("/feature-03", "任务通知", "Notifications", "\uE715"),
        new("/reports?tab=activity", "报告中心", "Reports", "\uE9D2"),
        new("/feature-05", "执行进度", "Execution", "\uE8AB"),
        new("/feature-06", "批量建单", "Batch drafts", "\uE8A5"),
        new("/feature-01", "连接插件", "Connect plugin", "\uE74C"),
        new("/automation?relay=1", "自动接力", "Auto handoff", "\uE768")
    ];

    // Validate the address before Uri normalizes paths, default ports or nonstandard IPs.
    internal static bool TryServer(string? input, [NotNullWhen(true)] out Uri? server)
    {
        server = null;
        var value = input?.Trim();
        if (string.IsNullOrEmpty(value) || value.Length > 512 ||
            !Regex.IsMatch(value, @"\Ahttps?://[a-z0-9.-]+(:[0-9]{1,5})?/?\z",
                RegexOptions.IgnoreCase | RegexOptions.CultureInvariant) ||
            !Uri.TryCreate(value, UriKind.Absolute, out var uri) ||
            uri.Host.Length is 0 or > 253 || uri.Port <= 0 ||
            uri.HostNameType is not (UriHostNameType.Dns or UriHostNameType.IPv4)) return false;
        var host = value[(value.IndexOf("://", StringComparison.Ordinal) + 3)..].Split(':', '/')[0];
        if (!string.Equals(host, uri.Host, StringComparison.OrdinalIgnoreCase) ||
            host.Split('.').Any(label => label.Length is 0 or > 63 ||
                label.StartsWith('-') || label.EndsWith('-'))) return false;
        if (uri.Scheme != Uri.UriSchemeHttps && uri.Host is not ("127.0.0.1" or "localhost")) return false;
        server = uri;
        return true;
    }

    internal static bool Matches(Uri server, string? address) =>
        !string.IsNullOrWhiteSpace(address) && !address.Contains('\\') &&
        Uri.TryCreate(address, UriKind.Absolute, out var url) && url.UserInfo.Length == 0 &&
        server.Scheme == url.Scheme && server.IdnHost == url.IdnHost && server.Port == url.Port;

    // Empty frames and the bundled srcdoc demo must not become top-level destinations.
    internal static bool AllowsFrame(Uri server, string? address) =>
        address is "about:blank" or "about:srcdoc" || Matches(server, address);

    internal static bool AllowsDownload(Uri server, string? address) =>
        Matches(server, address) ||
        (address?.StartsWith("blob:", StringComparison.Ordinal) == true &&
         Matches(server, address[5..]));

    internal static string DesktopAgent(bool english) =>
        " DevFlowDesktop/1 DevFlowLocale/" + (english ? "en-US" : "zh-CN");

    internal static int Shortcut(int digit) => digit switch
    {
        0 => 9,
        >= 1 and <= 9 => digit - 1,
        _ => -1
    };

    // Rebuild a same-origin, read-only destination. Never save a raw callback or confirmation URL.
    internal static string ReconnectRoute(Uri server, string? address)
    {
        if (!Matches(server, address)) return "/";
        var uri = new Uri(address!);
        var path = uri.AbsolutePath;
        if (path == "/automation")
            return uri.Query is "?relay=1" or "?view=review" or "?view=execute" or "?view=created"
                ? path + uri.Query : path;
        string[] keys;
        switch (path)
        {
            case "/office": keys = ["task"]; break;
            case "/feature-05": keys = ["task", "template_version", "task_version"]; break;
            case "/feature-06": keys = ["project", "task", "tab"]; break;
            case "/feature-03": keys = ["project", "start", "end"]; break;
            case "/reports" or "/feature-04":
                keys = ["tab", "project", "view", "cadence", "report_type", "date", "team_id", "user_id", "snapshot_id"];
                break;
            case "/" or "/mine" or "/feature-01" or "/feature-02" or "/tasks" or "/timeline" or "/documents"
                or "/assistant" or "/organization" or "/deployments" or "/customers" or "/branches" or "/settings":
                return path;
            default:
                if (!Regex.IsMatch(path, @"\A/tasks/[A-Za-z0-9_-]{1,128}\z")) return "/";
                keys = ["delivery"];
                break;
        }
        if (uri.Query.Length is <= 1 or > 2049) return path;
        var seen = new HashSet<string>();
        foreach (string pair in uri.Query[1..].Split('&'))
        {
            var item = pair.Split('=');
            if (item.Length != 2 || !keys.Contains(item[0]) || !seen.Add(item[0]) ||
                !Regex.IsMatch(item[1], @"\A[A-Za-z0-9_-]{1,128}\z")) return path;
        }
        return path + uri.Query;
    }

    internal static int Index(Uri server, string? address)
    {
        if (!Matches(server, address)) return -1;
        var uri = new Uri(address!);
        var path = uri.AbsolutePath;
        if (path is "/reports" or "/feature-04") path = "/reports?tab=activity";
        if (path == "/automation")
        {
            var args = uri.Query.TrimStart('?').Split('&');
            if (args.Count(arg => arg.StartsWith("relay=", StringComparison.Ordinal)) == 1 &&
                args.Contains("relay=1") && !args.Any(arg => arg.Split('=')[0] is "install" or "intent" or "device"))
                path += "?relay=1";
        }
        return Array.FindIndex(Pages, item => item.Path == path);
    }

    internal static string ProfileKey(Uri origin) => Convert.ToHexString(
        SHA256.HashData(Encoding.UTF8.GetBytes(origin.GetLeftPart(UriPartial.Authority))))[..32];

    internal static bool IsLocale(string? value) => value is "zh-CN" or "en-US";

    internal static bool? DraftState(string? value) => value switch
    {
        "draft:edited" => true,
        "draft:clean" => false,
        _ => null
    };
}
