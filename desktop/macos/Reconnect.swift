import Foundation

enum ServerOrigin {
    static func matches(_ url: URL, _ base: URL) -> Bool {
        guard let scheme=base.scheme?.lowercased(),
              let port=["http":80,"https":443][scheme],
              let host=base.host?.lowercased(), !host.isEmpty else {return false}
        return url.scheme?.lowercased() == scheme && url.host?.lowercased() == host &&
            (url.port ?? port) == (base.port ?? port) && url.user == nil && url.password == nil
    }
}

// Rebuild a business route in memory. Never persist raw links, callbacks or confirmation parameters.
enum Reconnect {
    static func route(_ url: URL, origin: URL) -> String {
        guard ServerOrigin.matches(url,origin),
              let parts = URLComponents(url:url, resolvingAgainstBaseURL:false) else { return "/" }
        let path = parts.percentEncodedPath
        let keys: Set<String>
        switch path {
        case "/office": keys = ["task"]
        case "/feature-05": keys = ["task","template_version","task_version"]
        case "/feature-06": keys = ["project","task","tab"]
        case "/feature-03": keys = ["project","start","end"]
        case "/reports", "/feature-04":
            keys = ["tab","project","view","cadence","report_type","date","team_id","user_id","snapshot_id"]
        case "/automation":
            switch parts.percentEncodedQuery {
            case "relay=1", "view=review", "view=execute", "view=created": return path + "?" + (parts.percentEncodedQuery ?? "")
            default: return path
            }
        case "/", "/mine", "/feature-01", "/feature-02", "/tasks", "/timeline", "/documents",
             "/assistant", "/organization", "/deployments", "/customers", "/branches", "/settings": return path
        default:
            guard path.range(of:"^/tasks/[A-Za-z0-9_-]{1,128}$",options:.regularExpression) != nil else { return "/" }
            keys = ["delivery"]
        }
        guard let query=parts.percentEncodedQuery, !query.isEmpty, query.utf8.count<=2048 else { return path }
        var seen=Set<String>()
        for pair in query.components(separatedBy:"&") {
            let item=pair.components(separatedBy:"=")
            guard item.count==2, keys.contains(item[0]), seen.insert(item[0]).inserted,
                  item[1].range(of:"^[A-Za-z0-9_-]{1,128}$",options:.regularExpression) != nil else { return path }
        }
        return path + "?" + query
    }
}
