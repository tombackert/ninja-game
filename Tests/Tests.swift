import XCTest

final class Tests: XCTestCase {
    let board = XCUIApplication(bundleIdentifier: "com.apple.springboard")
    let safari = XCUIApplication(bundleIdentifier: "com.apple.mobilesafari")
    let web = XCUIApplication(bundleIdentifier: "com.apple.webapp")
    let out = "/tmp/probe/shots/"

    func note(_ s: String) {
        let line = String(format: "%.1f ", Date().timeIntervalSince1970) + "== " + s + "\n"
        if let f = FileHandle(forWritingAtPath: "/tmp/probe/log.txt") { f.seekToEndOfFile(); f.write(line.data(using: .utf8)!); f.closeFile() }
    }
    func shot(_ name: String) {
        note("shot " + name)
        try? XCUIScreen.main.screenshot().pngRepresentation.write(to: URL(fileURLWithPath: out + name + ".png"))
    }
    func first(_ app: XCUIApplication, _ names: [String], wait: TimeInterval = 4) -> XCUIElement? {
        let end = Date().addingTimeInterval(wait)
        repeat {
            for n in names {
                let found = app.descendants(matching: .any).matching(NSPredicate(format: "label ==[c] %@ OR identifier ==[c] %@", n, n)).allElementsBoundByIndex
                if let e = found.last(where: { $0.exists && $0.isHittable }) { return e }
            }
            usleep(300_000)
        } while Date() < end
        return nil
    }
    func dump(_ app: XCUIApplication, _ name: String) {
        shot("fail_" + name)
        try? app.debugDescription.write(toFile: out + name + ".txt", atomically: true, encoding: .utf8)
    }
    func install(_ v: String) -> Bool {
        XCUIDevice.shared.orientation = .portrait
        XCUIDevice.shared.system.open(URL(string: "http://127.0.0.1:8123/\(v)/")!)
        _ = safari.wait(for: .runningForeground, timeout: 20)
        if let open = first(board, ["Open"], wait: 1) { open.tap() }
        sleep(4)
        for b in ["Continue"] { first(safari, [b], wait: 0.5)?.tap() }
        if first(safari, ["Share", "ShareButton"], wait: 2) == nil {
            guard let more = first(safari, ["MoreMenuButton", "More", "PageFormatMenuButton", "Page Menu"]) else { dump(safari, v + "_more"); return false }
            more.tap(); sleep(1)
        }
        guard let share = first(safari, ["Share", "ShareButton"]) else { dump(safari, v + "_share"); return false }
        share.tap(); sleep(2)
        var add = first(safari, ["Add to Home Screen"], wait: 2)
        if add == nil { first(safari, ["View More", "More", "Edit Actions…"], wait: 1)?.tap(); sleep(1); add = first(safari, ["Add to Home Screen"], wait: 2) }
        for _ in 0..<3 where add == nil { safari.swipeUp(); sleep(1); add = first(safari, ["Add to Home Screen"], wait: 1) }
        guard let a = add else { dump(safari, v + "_add"); return false }
        a.tap(); sleep(2)
        
        guard let ok = first(safari, ["Add"]) ?? first(board, ["Add"]) else { dump(safari, v + "_ok"); return false }
        ok.tap(); sleep(3)
        return true
    }
    func launch(_ v: String) -> Bool {
        for n in 0..<4 {
            let all = board.icons.matching(NSPredicate(format: "label BEGINSWITH %@ OR identifier BEGINSWITH %@", v, v)).allElementsBoundByIndex
            note("icon \(v) page \(n): " + all.map { "\($0.label) \($0.frame) \($0.isHittable)" }.joined(separator: "; "))
            if let icon = all.last(where: { $0.frame.minX >= 0 && $0.frame.maxX <= board.frame.maxX && $0.frame.width > 0 }) {
                icon.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.4)).tap(); return true
            }
            if n == 0 { dump(board, v + "_icons") }
            board.swipeLeft(); sleep(2)
        }
        dump(board, v + "_icon"); return false
    }
    /// until the page in the Home Screen app says its first numbers
    func shown(_ v: String) {
        let lines = { ((try? String(contentsOfFile: "/tmp/probe/log.txt", encoding: .utf8)) ?? "").components(separatedBy: "== \(v) launch").last! }
        for _ in 0..<360 where !lines().contains("\"app\":true") { usleep(500_000) }
        sleep(4)
    }
    func turn(_ o: UIDeviceOrientation) { XCUIDevice.shared.orientation = o; sleep(3) }

    func testAll() {
        continueAfterFailure = true
        let names = (try! String(contentsOfFile: "/tmp/probe/names.txt", encoding: .utf8)).split(whereSeparator: \.isWhitespace).map(String.init)
        XCUIDevice.shared.system.open(URL(string: "http://127.0.0.1:8123/V0/")!); sleep(20); shot("warm")
        for v in names {
            note("install " + v)
            var open = false
            for _ in 0..<3 where !open {
                let added = install(v)
                XCUIDevice.shared.press(.home); sleep(2); XCUIDevice.shared.press(.home); sleep(1)
                if added { note(v + " launch upright"); open = launch(v) }
            }
            guard open else { continue }
            shown(v); shot(v + "_a_start")
            turn(.landscapeLeft); shot(v + "_b_left")
            turn(.portrait); shot(v + "_c_up")
            turn(.landscapeRight); shot(v + "_d_right")
            turn(.portrait); shot(v + "_e_up")
            XCUIDevice.shared.press(.home); sleep(2); note(v + " back"); if ProcessInfo.processInfo.operatingSystemVersion.majorVersion > 26 { web.activate() } else { _ = launch(v) }; sleep(3); shot(v + "_f_back")
            XCUIDevice.shared.press(.home); sleep(1); web.terminate(); sleep(2); XCUIDevice.shared.press(.home); sleep(1)
            XCUIDevice.shared.orientation = .landscapeLeft; sleep(1)
            note(v + " launch on its side"); _ = launch(v); shown(v); shot(v + "_g_start_side")
            turn(.portrait); shot(v + "_h_up")
            for n in 1...3 {
                XCUIDevice.shared.press(.home); sleep(1); web.terminate(); sleep(2); XCUIDevice.shared.press(.home); sleep(1)
                XCUIDevice.shared.orientation = n == 2 ? .landscapeRight : .landscapeLeft; sleep(1)
                note(v + " launch on its side \(n)"); guard launch(v) else { break }; shown(v); shot(v + "_side\(n)")
                XCUIDevice.shared.orientation = .portrait; sleep(1)
            }
            XCUIDevice.shared.press(.home); sleep(1); web.terminate()
        }
    }
}
