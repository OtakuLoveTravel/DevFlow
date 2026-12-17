import Foundation

@main
struct RouteTests {
    static func main() {
        let base=URL(string:"https://team.example.org")!
        let cases=[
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
        ]
        for (input, expected) in cases {
            let url=URL(string:input, relativeTo:base)!.absoluteURL
            precondition(Reconnect.route(url, origin:base)==expected, input)
        }
        let lan=URL(string:"http://devflow.lan")!
        let httpCases=[
            ("http://DEVFLOW.LAN:80/tasks/local", "/tasks/local"),
            ("http://devflow.lan/tasks/local", "/tasks/local"),
            ("https://devflow.lan/tasks/local", "/"),
            ("http://devflow.lan:8000/tasks/local", "/"),
            ("http://other.lan/tasks/local", "/"),
            ("http://user@devflow.lan/tasks/local", "/")
        ]
        for (input, expected) in httpCases {
            precondition(Reconnect.route(URL(string:input)!,origin:lan)==expected,input)
        }
        print("\(cases.count + httpCases.count) reconnect checks passed")
    }
}
