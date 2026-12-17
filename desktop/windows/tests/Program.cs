using DevFlow;
using System.Globalization;

int count = 0;
void Check(bool ok, string test)
{
    count++;
    if (!ok) throw new InvalidOperationException("Failed: " + test);
}

foreach (string culture in new[] { "zh-CN", "en-US" })
{
    CultureInfo.CurrentCulture = CultureInfo.GetCultureInfo(culture);
    foreach (var address in new[] { "https://team.example.org", " HTTPS://TEAM.Example.org:9443/ ",
        "http://localhost:8000", "http://127.0.0.1:18739", "https://intranet", "https://10.2.3.4:443", "http://192.168.0.2:8000", "http://intranet", "http://team.example.org/" })
        Check(ClientPolicy.TryServer(address, out _), address);

    foreach (var address in new string?[] { null, "", "https://", "https://host/path", "http://host/path",
        "https://host/?a=1", "https://host/#fragment", "https://user@host", "https://user:password@host",
        "https://host//", "https://host/..", "https://..", @"https://host\path", "https://.test",
        "https://one..two", "http://127.1", "http://host:65536",
        "http://127.0.0.1:0", "http://127.0.0.1:65536", "file:///C:/DevFlow", "devflow://office",
        "https://-bad.example", "https://bad-.example", "http://2130706433", "http://127.0.0.1/./" })
        Check(!ClientPolicy.TryServer(address, out _), "reject " + address);

    var lan = new Uri("http://devflow.lan");
    Check(ClientPolicy.Matches(lan, "http://DEVFLOW.LAN:80/mine"), "HTTP same origin");
    Check(!ClientPolicy.Matches(lan, "https://devflow.lan/mine"), "HTTP change of scheme rejected");
    Check(!ClientPolicy.Matches(lan, "http://devflow.lan:8000/mine"), "HTTP change of port rejected");
    Check(ClientPolicy.ProfileKey(lan) != ClientPolicy.ProfileKey(new Uri("https://devflow.lan")), "HTTP and HTTPS profiles are distinct");

    var server = new Uri("https://team.example.org:443");
    Check(ClientPolicy.Matches(server, "https://TEAM.example.org/mine?view=mine"), "same origin");
    Check(ClientPolicy.AllowsFrame(server, "https://team.example.org/office"), "same-origin frame");
    Check(ClientPolicy.AllowsDownload(server, "https://team.example.org/api/v1/files/12"), "server download");
    const string blob = "blob:https://team.example.org/4c3920c8-b443-43d5-bf16-dd0fc98c01ef";
    Check(ClientPolicy.AllowsDownload(server, blob), "local export");
    Check(!ClientPolicy.Matches(server, blob) && !ClientPolicy.AllowsFrame(server, blob), "export only");
    foreach (var local in new[] { "about:srcdoc", "about:blank" })
    {
        Check(ClientPolicy.AllowsFrame(server, local), "local demo frame");
        Check(!ClientPolicy.Matches(server, local) && !ClientPolicy.AllowsDownload(server, local), "frame only");
    }
    foreach (var blocked in new string?[] { null, "about:blank/other", "blob:null/local",
        "blob:https://another.example.org/a", "blob:https://team.example.org:8080/a",
        "http://team.example.org", "https://another.example.org", "file:///C:/", "devflow://office" })
    {
        Check(!ClientPolicy.AllowsFrame(server, blocked), "frame rejected");
        Check(!ClientPolicy.AllowsDownload(server, blocked), "download rejected");
    }
    Check(ClientPolicy.DesktopAgent(false) == " DevFlowDesktop/1 DevFlowLocale/zh-CN", "Chinese desktop");
    Check(ClientPolicy.DesktopAgent(true) == " DevFlowDesktop/1 DevFlowLocale/en-US", "English desktop");
    Check(ClientPolicy.Shortcut(-1) == -1 && ClientPolicy.Shortcut(10) == -1, "unsupported key");
    foreach (var destination in new string?[] { null, "/office", "https://team.example.org.evil.example",
        "http://team.example.org", "https://team.example.org:9443", "https://user@team.example.org",
        "data:text/plain,untrusted", "file:///C:/", "https://team.example.org@different.example" })
        Check(!ClientPolicy.Matches(server, destination), "off origin " + destination);

    Check(ClientPolicy.ProfileKey(server) == ClientPolicy.ProfileKey(new Uri("https://TEAM.example.org")), "canonical profile");
    Check(ClientPolicy.ProfileKey(server) != ClientPolicy.ProfileKey(new Uri("https://team.example.org:8443")), "separate profiles");
    string[] routes = ["/", "/mine", "/office", "/feature-02", "/feature-03", "/reports?tab=activity", "/feature-05",
        "/feature-06", "/feature-01", "/automation?relay=1"];
    Check(ClientPolicy.Pages.Length == routes.Length, "route count");
    for (int i = 0; i < routes.Length; i++)
    {
        Check(ClientPolicy.Shortcut((i + 1) % 10) == i, "Ctrl+digit " + i);
        Check(ClientPolicy.Pages[i].Path == routes[i], "shortcut " + i);
        Check(ClientPolicy.Index(server, new Uri(server, routes[i]).AbsoluteUri) == i, "select " + i);
        Check(ClientPolicy.Pages[i].Name(true) != ClientPolicy.Pages[i].Name(false), "translation " + i);
    }
    foreach (string report in new[] { "/feature-04", "/reports", "/reports?tab=activity", "/reports?tab=team" })
        Check(ClientPolicy.Index(server, new Uri(server, report).AbsoluteUri) == 5, "reports " + report);
    Check(ClientPolicy.Index(server, new Uri(server, "/automation?relay=1&review=example").AbsoluteUri) == 9, "handoff review");
    Check(ClientPolicy.Index(server, new Uri(server, "/automation?review=example&relay=1").AbsoluteUri) == 9, "reverse handoff review");
    Check(ClientPolicy.Index(server, new Uri(server, "/automation?relay=1&device=example").AbsoluteUri) == -1, "device prompt");
    Check(ClientPolicy.Index(server, new Uri(server, "/automation?relay=1&relay=1").AbsoluteUri) == -1, "duplicate relay");
    Check(ClientPolicy.Index(server, new Uri(server, "/automation?intent=example").AbsoluteUri) == -1, "review page");
    Check(ClientPolicy.Index(server, new Uri(server, "/office?task=example").AbsoluteUri) == 2, "task replay");
    Check(ClientPolicy.Index(server, "https://another.example.org/office") == -1, "unrelated page");
    foreach (var (input, expected) in new[]
    {
        ("/tasks/T_1-a", "/tasks/T_1-a"),
        ("/tasks/T_1-a?delivery=v1", "/tasks/T_1-a?delivery=v1"),
        ("/office?task=demo001", "/office?task=demo001"),
        ("/office?task=a&task=b", "/office"),
        ("/office?task=%2F", "/office"),
        ("/reports?tab=activity", "/reports?tab=activity"),
        ("/reports?tab=activity&project=pr-1&view=risks", "/reports?tab=activity&project=pr-1&view=risks"),
        ("/feature-05?task=abc", "/feature-05?task=abc"),
        ("/feature-06?project=p&task=t&tab=workflow", "/feature-06?project=p&task=t&tab=workflow"),
        ("/automation?relay=1", "/automation?relay=1"),
        ("/automation?intent=abc", "/automation"),
        ("/automation?install=codex", "/automation"),
        ("/automation?device=test", "/automation"),
        ("/automation?relay=1&review=demo", "/automation"),
        ("/automation?relay=1#nonce", "/automation?relay=1"),
        ("/tasks/id?delivery=D&intent=x", "/tasks/id"),
        ("/api/v1/devices", "/"),
        ("/tasks/a/b", "/"),
        ("https://another.example.org/tasks/a", "/"),
        ("https://user@team.example.org/tasks/a", "/"),
        ("https://team.example.org:9443/tasks/a", "/"),
        ("http://team.example.org/tasks/a", "/")
    })
        Check(ClientPolicy.ReconnectRoute(server, new Uri(server, input).AbsoluteUri) == expected, "reconnect " + input);
    Check(ClientPolicy.IsLocale("zh-CN") && ClientPolicy.IsLocale("en-US"), "supported languages");
    Check(!ClientPolicy.IsLocale("en") && !ClientPolicy.IsLocale("en-US\n") && !ClientPolicy.IsLocale(null), "unexpected message");
    Check(ClientPolicy.DraftState("draft:edited") is true, "unsaved draft");
    Check(ClientPolicy.DraftState("draft:clean") is false, "saved draft");
    foreach (var text in new[] {"zh-CN", "draft", "draft:clean\n", "draft:edited:x", null})
        Check(ClientPolicy.DraftState(text) is null, "unrelated message");
}
Console.WriteLine($"{count} checks passed");
