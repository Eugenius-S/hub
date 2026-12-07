import Foundation

/// Where the screen of a foldable is bent, in the page's terms (§5.3) — the same as the Android Fold: on <html>,
/// `data-hub-fold="book|tabletop"` and `--hub-fold-start`, `--hub-fold-size` in CSS pixels from the WebView's own
/// edge. On iOS the system gives the active division region (a half-open iPhone Duo) in the view's points, which are
/// the page's CSS pixels.
public enum Fold {
    public struct State: Equatable {
        public let kind: String
        public let start: Double
        public let size: Double
        public init(kind: String, start: Double, size: Double) {
            self.kind = kind
            self.start = start
            self.size = size
        }
    }

    /// A fold band [from, to] along the view's axis of `extent`. Nil: no fold to lay out around — not half open, cut
    /// by the view's edge, outside it, or a line of no width on the edge.
    public static func state(vertical: Bool, halfOpened: Bool, from: Double, to: Double, extent: Double, scale: Double = 1)
        -> State? {
        guard halfOpened, scale > 0, extent > 0 else { return nil }
        if to < from || from < 0 || to > extent || (to == from && (from == 0 || from == extent)) { return nil }
        return State(kind: vertical ? "book" : "tabletop", start: from / scale, size: (to - from) / scale)
    }

    /// An active division region's frame in the view's own coordinates (points): the fold runs the long way of it.
    public static func state(regionX x: Double, y: Double, width w: Double, height h: Double, viewWidth: Double,
                             viewHeight: Double) -> State? {
        let vertical = h >= w
        return vertical ? state(vertical: true, halfOpened: true, from: x, to: x + w, extent: viewWidth)
            : state(vertical: false, halfOpened: true, from: y, to: y + h, extent: viewHeight)
    }

    static func css(_ v: Double) -> String {
        var s = String(format: "%.2f", locale: Locale(identifier: "en_US_POSIX"), v)
        while s.contains(".") && (s.hasSuffix("0") || s.hasSuffix(".")) { s.removeLast() }
        return s.isEmpty || s == "-0" ? "0" : s
    }

    /// The script that writes the fold (or takes it off): it names nothing global, reads nothing back, answers nothing.
    /// At document start <html> may not exist yet — then it waits for it. guardTop: only the top frame gets it.
    public static func write(_ s: State?, guardTop: Bool) -> String {
        let set: String
        if let s {
            set = "h.setAttribute('data-hub-fold','\(s.kind)');h.style.setProperty('--hub-fold-start','\(css(s.start))px');" +
                "h.style.setProperty('--hub-fold-size','\(css(s.size))px');"
        } else {
            set = "h.removeAttribute('data-hub-fold');h.style.removeProperty('--hub-fold-start');" +
                "h.style.removeProperty('--hub-fold-size');"
        }
        return "(function(){" + (guardTop ? "if(window.top!==window)return;" : "") +
            "var w=function(){var h=document.documentElement;if(!h)return false;\(set) return true};" +
            "if(!w()){var o=new MutationObserver(function(){if(w())o.disconnect()});o.observe(document,{childList:true})}})();"
    }
}
