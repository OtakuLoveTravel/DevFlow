import SwiftUI
import WebKit
import AppKit

enum Screen: String, CaseIterable, Identifiable {
    case home = "/", mine = "/mine", office = "/office", today = "/feature-02"
    case inbox = "/feature-03", activity = "/feature-04", handoff = "/feature-05", materials = "/feature-06"
    case devices = "/feature-01", relay = "/automation?relay=1"
    var id: String { rawValue }
    func label(_ english: Bool) -> String {
        switch self {
        case .home: return english ? "My workspace" : "个人工作台"
        case .mine: return english ? "My tasks" : "我的任务"
        case .office: return english ? "Virtual office" : "虚拟办公室"
        case .today: return english ? "Today" : "今日计划"
        case .inbox: return english ? "Inbox" : "收件箱"
        case .activity: return english ? "Activity & risks" : "开发活动与风险"
        case .handoff: return english ? "Execution & handoff" : "执行与交接"
        case .materials: return english ? "Materials" : "材料与知识"
        case .devices: return english ? "Connect plugins" : "连接插件"
        case .relay: return english ? "Auto handoff" : "自动接力"
        }
    }
    var symbol: String {
        switch self {
        case .home: return "rectangle.grid.2x2"
        case .mine: return "checklist"
        case .office: return "building.2"
        case .today: return "sun.max"
        case .inbox: return "tray"
        case .activity: return "chart.bar"
        case .handoff: return "arrow.triangle.swap"
        case .materials: return "doc.text"
        case .devices: return "puzzlepiece.extension"
        case .relay: return "arrow.right.circle"
        }
    }
}

// Deep links only choose a view. They never approve a task or change a server setting.
enum Destination {
    static func route(_ url: URL) -> String? {
        guard url.scheme == "devflow", let host = url.host, url.user == nil, url.password == nil,
              url.port == nil, url.path.isEmpty, url.fragment == nil else { return nil }
        if host == "office", let query = URLComponents(url:url,resolvingAgainstBaseURL:false)?.queryItems,
           query.count == 1, query[0].name == "task", let id = query[0].value,
           id.range(of:"^[A-Za-z0-9_-]{1,128}$", options:.regularExpression) != nil {
            return "/office?task=" + id
        }
        guard url.query == nil else { return nil }
        return Screen.allCases.first(where: {String(describing:$0) == host})?.rawValue
    }
    static func matches(_ url: URL, _ base: URL) -> Bool {
        url.scheme == base.scheme && url.host == base.host && url.port == base.port &&
            url.user == nil && url.password == nil
    }
}

@MainActor
final class Workspace: NSObject, ObservableObject, WKNavigationDelegate, WKUIDelegate, WKDownloadDelegate, WKScriptMessageHandler {
    let origin: URL
    let web: WKWebView
    @Published var page: Screen? = .home
    @Published var english = (UserDefaults.standard.string(forKey:"DevFlowLocale")
        ?? Locale.preferredLanguages.first ?? "zh-CN").hasPrefix("en")
    @Published var failure = false
    @Published var loading = false
    private var route = Screen.home.rawValue
    private var observation: NSKeyValueObservation?

    // The web content may request a display language only. No command or path bridge.
    func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage) {
        guard message.name == "devFlowLocale", message.webView === web, message.frameInfo.isMainFrame,
              let url=message.frameInfo.request.url, Destination.matches(url,origin),
              let language=message.body as? String, ["zh-CN","en-US"].contains(language) else {return}
        english = language == "en-US"
        UserDefaults.standard.set(language,forKey:"DevFlowLocale")
    }

    override init() {
        let base = Bundle.main.object(forInfoDictionaryKey:"DevFlowOrigin") as! String
        origin = URL(string:base)!
        let configuration = WKWebViewConfiguration()
        configuration.applicationNameForUserAgent = "DevFlowDesktop/1"
        configuration.preferences.javaScriptCanOpenWindowsAutomatically = false
        web = WKWebView(frame:.zero,configuration:configuration)
        super.init()
        web.configuration.userContentController.add(self,name:"devFlowLocale")
        web.navigationDelegate = self
        web.uiDelegate = self
        web.allowsBackForwardNavigationGestures = true
        observation = web.observe(\.url, options:[.new]) { [weak self] view,_ in
            Task { @MainActor in
                guard let self, let url = view.url, Destination.matches(url,self.origin) else {return}
                let dest = Screen.allCases.first(where: {$0.rawValue.split(separator:"?").first.map(String.init) == url.path})
                self.page = dest == .relay && url.query != "relay=1" ? nil : dest
            }
        }
        open(route)
    }
    func open(_ path: String) {
        guard let url = URL(string:path, relativeTo:origin)?.absoluteURL, Destination.matches(url,origin) else {return}
        route = path
        loading = true
        failure = false
        web.load(URLRequest(url:url))
    }
    func reload() {
        if failure || web.url == nil { open(route) } else { web.reload() }
    }
    func webView(_ view:WKWebView, decidePolicyFor action:WKNavigationAction,
                 decisionHandler:@escaping (WKNavigationActionPolicy)->Void) {
        guard let url=action.request.url else { decisionHandler(.cancel); return }
        if action.targetFrame?.isMainFrame == false && ["about:srcdoc","about:blank"].contains(url.absoluteString) {
            decisionHandler(.allow); return
        }
        if action.shouldPerformDownload && (Destination.matches(url,origin) ||
            url.absoluteString.hasPrefix("blob:" + origin.absoluteString + "/")) {
            decisionHandler(.download)
        } else if Destination.matches(url,origin) {
            if action.targetFrame == nil { view.load(action.request); decisionHandler(.cancel) }
            else { decisionHandler(.allow) }
        } else { decisionHandler(.cancel) }
    }
    func webView(_ view:WKWebView, decidePolicyFor response:WKNavigationResponse,
                 decisionHandler:@escaping (WKNavigationResponsePolicy)->Void) {
        guard let url=response.response.url, Destination.matches(url,origin) else {decisionHandler(.cancel);return}
        decisionHandler(response.canShowMIMEType ? .allow : .download)
    }
    func webView(_ view:WKWebView, navigationAction:WKNavigationAction, didBecome download:WKDownload) {
        download.delegate=self
    }
    func webView(_ view:WKWebView, navigationResponse:WKNavigationResponse, didBecome download:WKDownload) {
        download.delegate=self
    }
    func download(_ download:WKDownload, decideDestinationUsing response:URLResponse,
                  suggestedFilename:String, completionHandler:@escaping (URL?)->Void) {
        let panel = NSSavePanel()
        panel.nameFieldStringValue=(suggestedFilename as NSString).lastPathComponent
        panel.begin { result in
            completionHandler(result == .OK ? panel.url : nil)
        }
    }
    func webView(_ view:WKWebView, runOpenPanelWith parameters:WKOpenPanelParameters,
                 initiatedByFrame frame:WKFrameInfo, completionHandler:@escaping ([URL]?)->Void) {
        guard frame.isMainFrame, let url=frame.request.url, Destination.matches(url,origin) else {completionHandler(nil);return}
        let panel=NSOpenPanel()
        panel.allowsMultipleSelection=parameters.allowsMultipleSelection
        panel.canChooseDirectories=false
        panel.begin { result in completionHandler(result == .OK ? panel.urls : nil) }
    }
    func webView(_ view:WKWebView,didFinish navigation:WKNavigation!) { loading=false;failure=false }
    func webView(_ view:WKWebView,didFailProvisionalNavigation navigation:WKNavigation!,withError error:Error) {
        if (error as NSError).code != NSURLErrorCancelled { loading=false; failure=true }
    }
    func webView(_ view:WKWebView,didFail navigation:WKNavigation!,withError error:Error) {
        webView(view,didFailProvisionalNavigation:navigation,withError:error)
    }
    func webViewWebContentProcessDidTerminate(_ webView:WKWebView) { failure=true;loading=false }
}

struct Content: NSViewRepresentable {
    let browser:WKWebView
    func makeNSView(context:Context)->WKWebView { browser }
    func updateNSView(_ view:WKWebView,context:Context) {}
}

struct Desktop: View {
    @ObservedObject var model: Workspace
    private func group(_ label:String,_ pages:[Screen])->some View {
        Section(label) {
            ForEach(pages) { page in
                Label(page.label(model.english),systemImage:page.symbol)
                    .font(.system(size:14)).padding(.vertical,4).tag(page)
            }
        }
    }
    var body: some View {
        NavigationSplitView {
            List(selection:Binding<Screen?>(get:{model.page},set:{ if let page=$0 {model.open(page.rawValue)} })) {
                group(model.english ? "Work" : "我的工作",[.home,.mine,.office])
                group(model.english ? "Tools" : "日常工具",[.today,.inbox,.activity,.handoff,.materials])
                group("Codex",[.devices,.relay])
            }
            .listStyle(.sidebar).navigationSplitViewColumnWidth(min:184,ideal:model.english ? 225 : 202,max:292)
            .safeAreaInset(edge:.bottom) {
                Text(model.origin.host ?? "DevFlow").font(.caption).foregroundStyle(.secondary)
                    .lineLimit(1).padding(12).help(model.origin.absoluteString)
            }
        } detail: {
            ZStack {
                Content(browser:model.web).opacity(model.failure ? 0 : 1)
                if model.failure {
                    VStack(spacing:14) {
                        Image(systemName:"wifi.exclamationmark").font(.system(size:38))
                        Text(model.english ? "Can't reach DevFlow" : "连接不到 DevFlow 服务").font(.title2)
                        Text(model.origin.absoluteString).textSelection(.enabled)
                        Text(model.english ? "Check that the service is running and try again." : "请核对服务是否启动，再重新连接。").foregroundStyle(.secondary)
                        Button(model.english ? "Retry" : "重新连接"){model.reload()}.buttonStyle(.borderedProminent)
                    }
                }
            }
            .toolbar {
                Button(action:{model.web.goBack()}){Label(model.english ? "Back" : "后退",systemImage:"chevron.left")}
                    .keyboardShortcut("[",modifiers:.command)
                Button(action:{model.web.goForward()}){Label(model.english ? "Forward" : "前进",systemImage:"chevron.right")}
                    .keyboardShortcut("]",modifiers:.command)
                if model.loading {ProgressView().controlSize(.small)}
                Button(action:{model.reload()}){Label(model.english ? "Refresh" : "刷新",systemImage:"arrow.clockwise")}
                    .keyboardShortcut("r",modifiers:.command)
            }
        }
        .navigationTitle("DevFlow").navigationSubtitle(model.page?.label(model.english) ?? "")
        .frame(minWidth:890,minHeight:610)
        .tint(Color(red:0.07,green:0.40,blue:0.32))
        .onOpenURL { url in if let path=Destination.route(url){model.open(path)} }
    }
}

@main struct DevFlowApp:App {
    @StateObject private var model = Workspace()
    var body: some Scene {
        Window("DevFlow",id:"main") { Desktop(model:model) }
            .defaultSize(width:1260,height:820)
            .commands {
                CommandMenu(model.english ? "Workspace" : "工作台"){
                    ForEach(Array(Screen.allCases.enumerated()),id:\.element) { index,screen in
                        Button(screen.label(model.english)){ model.open(screen.rawValue) }
                            .keyboardShortcut(KeyEquivalent(Character(String((index+1)%10))),modifiers:.command)
                    }
                }
            }
    }
}
