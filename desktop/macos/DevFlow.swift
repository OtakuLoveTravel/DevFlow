import SwiftUI
import WebKit
import AppKit

enum Screen: String, CaseIterable, Identifiable {
    case home = "/", mine = "/mine", office = "/office", today = "/feature-02"
    case inbox = "/feature-03", activity = "/reports?tab=activity", handoff = "/feature-05", materials = "/feature-06"
    case devices = "/feature-01", relay = "/automation?relay=1"
    var id: String { rawValue }
    func label(_ english: Bool) -> String {
        switch self {
        case .home: return english ? "My workspace" : "个人工作台"
        case .mine: return english ? "My tasks" : "我的任务"
        case .office: return english ? "Virtual office" : "虚拟办公室"
        case .today: return english ? "Today" : "今日计划"
        case .inbox: return english ? "Notifications" : "任务通知"
        case .activity: return english ? "Reports" : "报告中心"
        case .handoff: return english ? "Execution" : "执行进度"
        case .materials: return english ? "Batch drafts" : "批量建单"
        case .devices: return english ? "Connect plugin" : "连接插件"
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
        ServerOrigin.matches(url,base)
    }
}

// SwiftUI owns the window delegate. Preserve its behavior while a page is being edited.
private final class DraftWindowDelegate:NSObject,NSWindowDelegate {
    weak var original: NSWindowDelegate?
    weak var owner: Workspace?
    func windowShouldClose(_ sender:NSWindow)->Bool {
        guard owner?.allowDiscard() != false else {return false}
        return original?.windowShouldClose?(sender) ?? true
    }
    override func responds(to selector: Selector!)->Bool {
        super.responds(to:selector) || original?.responds(to:selector) == true
    }
    override func forwardingTarget(for selector:Selector!)->Any? { original }
}

final class DesktopDelegate:NSObject,NSApplicationDelegate {
    weak var workspace:Workspace?
    func applicationShouldTerminate(_ sender:NSApplication)->NSApplication.TerminateReply {
        workspace?.allowDiscard() == false ? .terminateCancel : .terminateNow
    }
}

@MainActor
final class Workspace: NSObject, ObservableObject, WKNavigationDelegate, WKUIDelegate, WKDownloadDelegate, WKScriptMessageHandler {
    let origin: URL
    let web: WKWebView
    @Published var page: Screen? = .home
    private static var preferredEnglish: Bool {
        (UserDefaults.standard.string(forKey:"DevFlowLocale")
            ?? Locale.preferredLanguages.first ?? "zh-CN").hasPrefix("en")
    }
    @Published var english = Workspace.preferredEnglish
    @Published var failure = false
    @Published var loading = false
    private var route = Screen.home.rawValue
    private var observation: NSKeyValueObservation?
    private var unsaved=false
    private let closeGuard=DraftWindowDelegate()

    private func setEdited(_ edited:Bool) {
        unsaved=edited
        guard let window=web.window else {return}
        window.isDocumentEdited=edited
        if edited && window.delegate !== closeGuard {
            closeGuard.original=window.delegate
            closeGuard.owner=self
            window.delegate=closeGuard
        } else if !edited && window.delegate === closeGuard {
            window.delegate=closeGuard.original
        }
    }

    func allowDiscard()->Bool {
        guard unsaved else {return true}
        guard web.window?.attachedSheet == nil else {return false}
        let alert=NSAlert()
        alert.messageText=english ? "Discard unsaved changes?" : "要放弃未保存的修改吗？"
        alert.informativeText=english ? "Choose Keep editing to return to your work." : "选择「继续编辑」可以回到刚才的内容。"
        alert.addButton(withTitle:english ? "Keep editing" : "继续编辑")
        alert.addButton(withTitle:english ? "Discard" : "放弃修改")
        return alert.runModal() == .alertSecondButtonReturn
    }

    // The page reports only language and whether it has edits. No command or path bridge.
    func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage) {
        guard message.webView === web, message.frameInfo.isMainFrame,
              let url=message.frameInfo.request.url, Destination.matches(url,origin),
              let language=message.body as? String else {return}
        if message.name == "devFlowDraft" {
            if language=="draft:edited" || language=="draft:clean" {setEdited(language=="draft:edited")}
            return
        }
        guard message.name=="devFlowLocale", ["zh-CN","en-US"].contains(language) else {return}
        english = language == "en-US"
        UserDefaults.standard.set(language,forKey:"DevFlowLocale")
    }

    override init() {
        let base = Bundle.main.object(forInfoDictionaryKey:"DevFlowOrigin") as! String
        origin = URL(string:base)!
        let configuration = WKWebViewConfiguration()
        configuration.applicationNameForUserAgent = "DevFlowDesktop/1 DevFlowLocale/" + (Self.preferredEnglish ? "en-US" : "zh-CN")
        configuration.preferences.javaScriptCanOpenWindowsAutomatically = false
        web = WKWebView(frame:.zero,configuration:configuration)
        super.init()
        web.configuration.userContentController.add(self,name:"devFlowLocale")
        web.configuration.userContentController.add(self,name:"devFlowDraft")
        web.navigationDelegate = self
        web.uiDelegate = self
        web.allowsBackForwardNavigationGestures = true
        observation = web.observe(\.url, options:[.new]) { [weak self] view,_ in
            Task { @MainActor in
                guard let self, let url = view.url, Destination.matches(url,self.origin) else {return}
                self.route = Reconnect.route(url, origin:self.origin)
                let dest: Screen? = url.path == "/feature-04" ? .activity : Screen.allCases.first(where: {$0.rawValue.split(separator:"?").first.map(String.init) == url.path})
                let query = URLComponents(url:url,resolvingAgainstBaseURL:false)?.queryItems ?? []
                let relay = query.filter { $0.name == "relay" }.map { $0.value } == ["1"]
                    && !query.contains { ["device", "install", "intent"].contains($0.name) }
                self.page = dest == .relay && !relay ? nil : dest
            }
        }
        open(route)
    }
    func open(_ path: String) {
        guard let url = URL(string:path, relativeTo:origin)?.absoluteURL, Destination.matches(url,origin) else {return}
        route = Reconnect.route(url, origin:origin)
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
            if action.targetFrame?.isMainFrame == true && !allowDiscard() {
                loading=false
                if let current=view.url { route=Reconnect.route(current, origin:origin) }
                decisionHandler(.cancel)
                objectWillChange.send()
                return
            }
            if action.targetFrame?.isMainFrame == true {
                route = Reconnect.route(url, origin:origin)
            }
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
    // WKWebView otherwise treats window.confirm as cancelled without asking.
    func webView(_ view:WKWebView, runJavaScriptConfirmPanelWithMessage message:String,
                 initiatedByFrame frame:WKFrameInfo, completionHandler:@escaping (Bool)->Void) {
        guard view === web, frame.isMainFrame, let url=frame.request.url,
              Destination.matches(url,origin), let window=view.window, window.attachedSheet == nil
        else { completionHandler(false);return }
        let alert=NSAlert()
        alert.messageText="DevFlow · " + (origin.host ?? "")
        alert.informativeText=message
        alert.addButton(withTitle:english ? "Cancel" : "取消")
        alert.addButton(withTitle:english ? "Confirm" : "确认")
        alert.beginSheetModal(for:window) { response in
            completionHandler(response == .alertSecondButtonReturn)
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
    func webView(_ view:WKWebView,didCommit navigation:WKNavigation!) { setEdited(false) }
    func webView(_ view:WKWebView,didFinish navigation:WKNavigation!) { loading=false;failure=false }
    func webView(_ view:WKWebView,didFailProvisionalNavigation navigation:WKNavigation!,withError error:Error) {
        if (error as NSError).code != NSURLErrorCancelled { loading=false; failure=true }
    }
    func webView(_ view:WKWebView,didFail navigation:WKNavigation!,withError error:Error) {
        webView(view,didFailProvisionalNavigation:navigation,withError:error)
    }
    func webViewWebContentProcessDidTerminate(_ webView:WKWebView) { setEdited(false);failure=true;loading=false }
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
                group(model.english ? "Plugins" : "插件",[.devices,.relay])
            }
            .listStyle(.sidebar).navigationSplitViewColumnWidth(min:184,ideal:model.english ? 225 : 202,max:292)
            .safeAreaInset(edge:.bottom) {
                VStack(alignment:.leading, spacing:4) {
                    Text(model.origin.host ?? "DevFlow").font(.caption).foregroundStyle(.secondary)
                        .lineLimit(1).help(model.origin.absoluteString)
                    if model.origin.scheme == "http" {
                        Label(model.english ? "Unencrypted HTTP" : "HTTP 明文连接", systemImage:"exclamationmark.triangle")
                            .font(.caption).foregroundStyle(.orange)
                            .help(model.english ? "Use HTTP only on a trusted network." : "仅在可信网络使用 HTTP。")
                    }
                }.padding(12)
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
    @NSApplicationDelegateAdaptor(DesktopDelegate.self) var appDelegate
    @StateObject private var model = Workspace()
    var body: some Scene {
        Window("DevFlow",id:"main") { Desktop(model:model).onAppear{appDelegate.workspace=model} }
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
