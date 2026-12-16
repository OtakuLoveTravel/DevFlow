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
        new("/feature-03", "收件箱", "Inbox", "\uE715"),
        new("/feature-04", "开发活动与风险", "Activity & risks", "\uE9D2"),
        new("/feature-05", "执行与交接", "Execution & handoff", "\uE8AB"),
        new("/feature-06", "材料与知识", "Materials", "\uE8A5"),
        new("/feature-01", "连接插件", "Connect plugins", "\uE74C"),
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

    internal static int Index(Uri server, string? address)
    {
        if (!Matches(server, address)) return -1;
        var uri = new Uri(address!);
        var path = uri.AbsolutePath;
        return Array.FindIndex(Pages, item => item.Path == path ||
            (path == "/automation" && uri.Query == "?relay=1" && item.Path == path + uri.Query));
    }

    internal static string ProfileKey(Uri origin) => Convert.ToHexString(
        SHA256.HashData(Encoding.UTF8.GetBytes(origin.GetLeftPart(UriPartial.Authority))))[..32];

    internal static bool IsLocale(string? value) => value is "zh-CN" or "en-US";
}
