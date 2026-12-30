// The Shade window on a Mac. It asks the installed Shade for its private address and shows that page. It holds no rules itself.
// Build it with: python3 scripts/mac/build.py
import Cocoa
import WebKit

let night = NSColor(srgbRed: 10 / 255, green: 6 / 255, blue: 16 / 255, alpha: 1)

final class Shade: NSObject, NSApplicationDelegate, WKNavigationDelegate {
    var window: NSWindow!
    var web: WKWebView!
    let note = NSTextField(wrappingLabelWithString: "")
    let again = NSButton(title: "Try again", target: nil, action: nil)
    var tools = false // This Mac first needs Apple's own free tools.
    var link = ""
    var asking = false

    func applicationDidFinishLaunching(_ notice: Notification) {
        let setup = WKWebViewConfiguration()
        // The page moves its own words below the window buttons.
        setup.userContentController.addUserScript(WKUserScript(
            source: "document.documentElement.classList.add('mac')", injectionTime: .atDocumentStart, forMainFrameOnly: true))
        web = WKWebView(frame: NSRect(x: 0, y: 0, width: 1180, height: 760), configuration: setup)
        web.navigationDelegate = self
        web.underPageBackgroundColor = night
        web.isHidden = true // Until the page is there, so nothing flashes white.
        web.autoresizingMask = [.width, .height]

        window = NSWindow(contentRect: web.frame, styleMask: [.titled, .closable, .miniaturizable, .resizable, .fullSizeContentView],
                          backing: .buffered, defer: false)
        window.title = "Shade"
        window.titleVisibility = .hidden
        window.titlebarAppearsTransparent = true
        window.appearance = NSAppearance(named: .darkAqua)
        window.backgroundColor = night
        window.minSize = NSSize(width: 400, height: 600)
        window.isReleasedWhenClosed = false

        let room = NSView(frame: web.frame)
        note.alignment = .center
        note.font = .systemFont(ofSize: 15)
        note.textColor = NSColor(white: 1, alpha: 0.8)
        note.translatesAutoresizingMaskIntoConstraints = false
        again.bezelStyle = .rounded
        again.controlSize = .large
        again.keyEquivalent = "\r"
        again.target = self
        again.action = #selector(retry)
        again.isHidden = true
        again.translatesAutoresizingMaskIntoConstraints = false
        room.addSubview(note)
        room.addSubview(again)
        room.addSubview(web)
        NSLayoutConstraint.activate([
            note.centerXAnchor.constraint(equalTo: room.centerXAnchor), note.centerYAnchor.constraint(equalTo: room.centerYAnchor),
            note.widthAnchor.constraint(lessThanOrEqualToConstant: 420),
            again.centerXAnchor.constraint(equalTo: room.centerXAnchor), again.topAnchor.constraint(equalTo: note.bottomAnchor, constant: 20),
        ])
        window.contentView = room
        menu()
        #if SNAP
        window.alphaValue = 0.02 // A test build: nobody can see or click it, but the page still draws.
        window.ignoresMouseEvents = true
        window.level = .floating
        window.center()
        window.orderFrontRegardless()
        #else
        window.center()
        window.setFrameAutosaveName("Shade")
        window.makeKeyAndOrderFront(nil)
        #endif
        open()
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ app: NSApplication) -> Bool { true }
    func applicationDidBecomeActive(_ notice: Notification) { if window != nil { open() } } // Shade sleeps when nobody uses it.
    func applicationShouldHandleReopen(_ app: NSApplication, hasVisibleWindows seen: Bool) -> Bool {
        window.makeKeyAndOrderFront(nil)
        return true
    }

    /// Start Shade if it sleeps, and load the page when its address is new.
    func open() {
        guard !asking, let start = Bundle.main.url(forResource: "start", withExtension: "sh") else { return }
        asking = true
        again.isHidden = true
        if link.isEmpty { // The first start also sets Shade up, so say what the wait is for.
            note.stringValue = ""
            DispatchQueue.main.asyncAfter(deadline: .now() + 1) { if self.asking { self.note.stringValue = "Starting Shade. The first time takes longer." } }
        }
        DispatchQueue.global(qos: .userInitiated).async {
            let task = Process(), out = Pipe()
            task.executableURL = URL(fileURLWithPath: "/bin/sh")
            task.arguments = [start.path]
            task.standardInput = FileHandle.nullDevice
            task.standardOutput = out
            task.standardError = out
            var said = ""
            do {
                try task.run()
                said = String(decoding: out.fileHandleForReading.readDataToEndOfFile(), as: UTF8.self)
                task.waitUntilExit()
            } catch { said = error.localizedDescription }
            let found = said.range(of: #"http://127\.0\.0\.1:\d+/#[\w-]+"#, options: .regularExpression).map { String(said[$0]) }
            DispatchQueue.main.async {
                self.asking = false
                guard let found = found, let url = URL(string: found) else {
                    if self.link.isEmpty { self.failed(said) }
                    return
                }
                if found == self.link { return }
                self.link = found
                self.web.load(URLRequest(url: url))
            }
        }
    }

    func failed(_ said: String) {
        tools = said.contains("NEEDS TOOLS")
        let last = said.split(separator: "\n").last.map(String.init) ?? ""
        note.stringValue = tools
            ? "Shade needs Apple's free command line tools.\nClick the button, then click Install in the window from Apple. When it is done, open Shade again."
            : last.hasPrefix("Shade ") ? last : "Shade could not start.\nDownload it again from tryshade.vercel.app."
        again.title = tools ? "Get Apple's tools" : "Try again"
        again.isHidden = false
        #if SNAP
        print("note:", note.stringValue, "| button:", again.title)
        NSApp.terminate(nil)
        #endif
    }
    @objc func retry() {
        if tools {
            let task = Process()
            task.executableURL = URL(fileURLWithPath: "/usr/bin/xcode-select")
            task.arguments = ["--install"]
            try? task.run()
            tools = false
            again.title = "Try again"
        } else { open() }
    }

    func webView(_ web: WKWebView, didFinish navigation: WKNavigation!) {
        web.isHidden = false
        #if SNAP
        snap()
        #else
        window.makeFirstResponder(web)
        #endif
    }
    func webViewWebContentProcessDidTerminate(_ web: WKWebView) { web.reload() }
    func webView(_ web: WKWebView, decidePolicyFor action: WKNavigationAction, decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        decisionHandler(action.request.url?.host == "127.0.0.1" ? .allow : .cancel) // This window shows Shade and nothing else.
    }

    /// The usual Mac menu, so copy, paste, undo and quit work.
    func menu() {
        let bar = NSMenu()
        func add(_ title: String, _ rows: [(String, Selector, String)?]) {
            let item = NSMenuItem(), list = NSMenu(title: title)
            for row in rows {
                if let (name, does, key) = row { list.addItem(withTitle: name, action: does, keyEquivalent: key) } else { list.addItem(.separator()) }
            }
            item.submenu = list
            bar.addItem(item)
        }
        add("Shade", [("About Shade", #selector(NSApplication.orderFrontStandardAboutPanel(_:)), ""), nil,
                      ("Hide Shade", #selector(NSApplication.hide(_:)), "h"), nil, ("Quit Shade", #selector(NSApplication.terminate(_:)), "q")])
        add("Edit", [("Undo", Selector(("undo:")), "z"), ("Redo", Selector(("redo:")), "Z"), nil, ("Cut", #selector(NSText.cut(_:)), "x"),
                     ("Copy", #selector(NSText.copy(_:)), "c"), ("Paste", #selector(NSText.paste(_:)), "v"), ("Select All", #selector(NSText.selectAll(_:)), "a")])
        add("View", [("Reload", #selector(WKWebView.reload(_:)), "r"), ("Enter Full Screen", #selector(NSWindow.toggleFullScreen(_:)), "f")])
        add("Window", [("Minimize", #selector(NSWindow.performMiniaturize(_:)), "m"), ("Close", #selector(NSWindow.performClose(_:)), "w")])
        bar.items[2].submenu?.items[1].keyEquivalentModifierMask = [.command, .control]
        NSApp.mainMenu = bar
    }

    #if SNAP
    func snap() {
        DispatchQueue.main.asyncAfter(deadline: .now() + 2) {
            let js = "JSON.stringify([document.documentElement.className, document.querySelector('#app').innerText.length, document.title, document.hidden])"
            self.web.evaluateJavaScript(js) { out, _ in
                print(out ?? "no page", "seen:", self.window.occlusionState.contains(.visible), "web hidden:", self.web.isHidden)
                self.web.takeSnapshot(with: nil) { picture, _ in
                    self.window.standardWindowButton(.closeButton).map { print("buttons", $0.convert($0.bounds, to: nil), self.window.frame.size) }
                    if let bits = picture?.tiffRepresentation, let png = NSBitmapImageRep(data: bits)?.representation(using: .png, properties: [:]) {
                        try? png.write(to: URL(fileURLWithPath: ProcessInfo.processInfo.environment["SNAP"]!))
                    }
                    NSApp.terminate(nil)
                }
            }
        }
    }
    #endif
}

let app = NSApplication.shared
let shade = Shade()
app.delegate = shade
#if SNAP
app.setActivationPolicy(.accessory)
#else
app.setActivationPolicy(.regular)
#endif
app.run()
