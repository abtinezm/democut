// A WebKit window that takes orders: one JSON object per line on stdin, one answer per line on
// stdout. This is the engine of Safari, driven with real mouse and key events, for the tour of
// the Studio (tools/webkit.py). macOS only, built into out/ by whoever needs it.

import AppKit
import WebKit

/// A page only gives the focus and the clipboard to a window that has the keyboard.
final class Room: NSWindow {
    override var isKeyWindow: Bool { true }
    override var isMainWindow: Bool { true }
    override var canBecomeKey: Bool { true }
    /// The page believes in our pointer, wherever the one of the person at this Mac is.
    var pointer = NSPoint(x: 2, y: 2)
    override var mouseLocationOutsideOfEventStream: NSPoint { pointer }
}

/// Files held over the window, as the Finder announces them.
final class Drag: NSObject, NSDraggingInfo {
    let board = NSPasteboard(name: NSPasteboard.Name("democut-tour-drag"))
    let window: NSWindow
    var at: NSPoint
    init(_ files: [URL], over window: NSWindow, at: NSPoint) {
        self.window = window
        self.at = at
        super.init()
        board.clearContents()
        board.writeObjects(files as [NSURL])
    }
    var draggingDestinationWindow: NSWindow? { window }
    var draggingSourceOperationMask: NSDragOperation { .copy }
    var draggingLocation: NSPoint { at }
    var draggedImageLocation: NSPoint { at }
    var draggedImage: NSImage? { nil }
    var draggingPasteboard: NSPasteboard { board }
    var draggingSource: Any? { nil }
    var draggingSequenceNumber: Int { 1 }
    var draggingFormation: NSDraggingFormation = .default
    var animatesToDestination = false
    var numberOfValidItemsForDrop = 1
    var springLoadingHighlight: NSSpringLoadingHighlight { .none }
    func slideDraggedImage(to screenPoint: NSPoint) {}
    func resetSpringLoading() {}
    func enumerateDraggingItems(options: NSDraggingItemEnumerationOptions, for view: NSView?, classes: [AnyClass],
        searchOptions: [NSPasteboard.ReadingOptionKey: Any], using block: (NSDraggingItem, Int, UnsafeMutablePointer<ObjCBool>) -> Void) {}
}

final class Driver: NSObject, WKUIDelegate, WKNavigationDelegate, WKScriptMessageHandler {
    let window: Room
    let view: WKWebView
    var chosen: [URL] = []

    init(width: CGFloat, height: CGFloat) {
        let setup = WKWebViewConfiguration()
        setup.websiteDataStore = .nonPersistent()
        setup.mediaTypesRequiringUserActionForPlayback = .audio      // as Safari does by default
        setup.preferences.isElementFullscreenEnabled = true
        setup.preferences.tabFocusesLinks = true      // "Press Tab to highlight each item", in Safari's settings
        let watch = """
        addEventListener('error', (e) => webkit.messageHandlers.said.postMessage('exception: ' + (e.message || (e.target && (e.target.src || e.target.href)) || e.type)), true);
        addEventListener('unhandledrejection', (e) => webkit.messageHandlers.said.postMessage('rejection: ' + (e.reason && (e.reason.stack || e.reason.message) || e.reason)));
        const loud = console.error; console.error = (...a) => { webkit.messageHandlers.said.postMessage('console: ' + a.map((x) => x && x.stack || String(x)).join(' ')); loud(...a); };
        """
        setup.userContentController.addUserScript(WKUserScript(source: watch, injectionTime: .atDocumentStart, forMainFrameOnly: true))
        let frame = NSRect(x: 0, y: 0, width: width, height: height)
        view = WKWebView(frame: frame, configuration: setup)
        window = Room(contentRect: frame, styleMask: [.borderless], backing: .buffered, defer: false)
        super.init()
        setup.userContentController.add(self, name: "said")
        view.uiDelegate = self
        view.navigationDelegate = self
        window.contentView = view
        // Never seen by the person at this Mac, and drawn all the same: a window that is only
        // behind the others still flashes every page of the tour wherever they leave a gap.
        window.alphaValue = 0
        window.ignoresMouseEvents = true
        window.collectionBehavior = [.stationary, .ignoresCycle]
        hush("_setWindowOcclusionDetectionEnabled:", 0)
        hush("_setPageMuted:", 1)
        window.orderBack(nil)
        window.makeFirstResponder(view)
    }

    /// Two switches WebKit keeps for its own tests; without them the tour is slower and audible.
    private func hush(_ name: String, _ value: Int) {
        let selector = NSSelectorFromString(name)
        guard view.responds(to: selector), let method = view.method(for: selector) else { return }
        typealias Call = @convention(c) (AnyObject, Selector, Int) -> Void
        unsafeBitCast(method, to: Call.self)(view, selector, value)
    }

    func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage) {
        answer(["said": "\(message.body)"])
    }

    func webView(_ webView: WKWebView, runOpenPanelWith parameters: WKOpenPanelParameters,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping @MainActor ([URL]?) -> Void) {
        completionHandler(chosen.isEmpty ? nil : chosen)
        chosen = []
    }

    func answer(_ given: [String: Any]) {
        guard let data = try? JSONSerialization.data(withJSONObject: given) else { return }
        FileHandle.standardOutput.write(data + Data([10]))
    }

    private func press(_ kind: NSEvent.EventType, _ x: CGFloat, _ y: CGFloat) {
        let at = NSPoint(x: x, y: view.bounds.height - y)
        window.pointer = at
        guard let event = NSEvent.mouseEvent(with: kind, location: at, modifierFlags: [], timestamp: ProcessInfo.processInfo.systemUptime,
            windowNumber: window.windowNumber, context: nil, eventNumber: 0, clickCount: kind == .mouseMoved ? 0 : 1, pressure: kind == .leftMouseDown ? 1 : 0) else { return }
        switch kind {
        case .leftMouseDown: view.mouseDown(with: event)
        case .leftMouseUp: view.mouseUp(with: event)
        default: view.mouseMoved(with: event)
        }
    }

    func obey(_ order: [String: Any]) {
        let id = order["id"] as? Int ?? 0
        let done = { (value: Any?) in self.answer(["id": id, "value": value ?? NSNull()]) }
        let failed = { (why: String) in self.answer(["id": id, "error": why]) }
        let number = { (key: String) in CGFloat((order[key] as? NSNumber)?.doubleValue ?? 0) }
        switch order["do"] as? String ?? "" {
        case "go":
            view.load(URLRequest(url: URL(string: order["url"] as! String)!))
            done(true)
        case "run":
            let body = "const value = await (\(order["script"] as! String)); return JSON.stringify(value === undefined ? null : value);"
            view.callAsyncJavaScript(body, arguments: [:], in: nil, in: .page) { result in
                switch result {
                case .success(let value): done(value as? String ?? "null")
                case .failure(let error):
                    failed((error as NSError).userInfo["WKJavaScriptExceptionMessage"] as? String ?? error.localizedDescription)
                }
            }
        case "size":
            window.setFrame(NSRect(x: 0, y: 0, width: number("width"), height: number("height")), display: true)
            done(true)
        case "click":
            press(.mouseMoved, number("x"), number("y"))
            press(.leftMouseDown, number("x"), number("y"))
            press(.leftMouseUp, number("x"), number("y"))
            done(true)
        case "move":
            press(.mouseMoved, number("x"), number("y"))
            done(true)
        case "text":
            view.window?.makeFirstResponder(view)
            (view as? NSTextInputClient)?.insertText(order["text"] as! String, replacementRange: NSRange(location: NSNotFound, length: 0))
            done(true)
        case "key":
            let flags: NSEvent.ModifierFlags = order["command"] as? Bool == true ? .command : []
            for kind in [NSEvent.EventType.keyDown, .keyUp] {
                if let event = NSEvent.keyEvent(with: kind, location: .zero, modifierFlags: flags, timestamp: ProcessInfo.processInfo.systemUptime,
                    windowNumber: window.windowNumber, context: nil, characters: order["characters"] as! String,
                    charactersIgnoringModifiers: order["characters"] as! String, isARepeat: false, keyCode: UInt16(number("code"))) {
                    if kind == .keyDown { view.keyDown(with: event) } else { view.keyUp(with: event) }
                }
            }
            done(true)
        case "files":
            chosen = (order["paths"] as! [String]).map { URL(fileURLWithPath: $0) }
            done(true)
        case "drop":
            let files = (order["paths"] as! [String]).map { URL(fileURLWithPath: $0) }
            let drag = Drag(files, over: window, at: NSPoint(x: number("x"), y: view.bounds.height - number("y")))
            _ = view.draggingEntered(drag)
            // The page answers a drag after the fact: give it the time to say it wants the files.
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.4) {
                _ = self.view.draggingUpdated(drag)
                DispatchQueue.main.asyncAfter(deadline: .now() + 0.4) {
                    _ = self.view.prepareForDragOperation(drag)
                    done(self.view.performDragOperation(drag))
                }
            }
        case "shot":
            view.takeSnapshot(with: WKSnapshotConfiguration()) { image, error in
                let size = self.view.bounds.size
                guard let image = image, let sheet = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: Int(size.width), pixelsHigh: Int(size.height),
                    bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)
                else { failed(error?.localizedDescription ?? "no picture"); return }
                NSGraphicsContext.saveGraphicsState()
                NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: sheet)
                NSGraphicsContext.current?.imageInterpolation = .high
                image.draw(in: NSRect(origin: .zero, size: size))
                NSGraphicsContext.restoreGraphicsState()
                do {
                    try sheet.representation(using: .png, properties: [:])!.write(to: URL(fileURLWithPath: order["target"] as! String))
                    done(true)
                } catch { failed(error.localizedDescription) }
            }
        default: failed("unknown order")
        }
    }
}

let app = NSApplication.shared
app.setActivationPolicy(.accessory)
let given = CommandLine.arguments.dropFirst().compactMap { Double($0) }
let driver = Driver(width: given.first ?? 1440, height: given.last ?? 900)
Thread.detachNewThread {
    while let line = readLine() {
        guard let order = try? JSONSerialization.jsonObject(with: Data(line.utf8)) as? [String: Any] else { continue }
        DispatchQueue.main.async { driver.obey(order) }
    }
    DispatchQueue.main.async { exit(0) }
}
driver.answer(["ready": true])
app.run()
