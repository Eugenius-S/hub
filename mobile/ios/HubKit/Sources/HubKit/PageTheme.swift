import Foundation

/// The page's colour for the system bars (its theme-color, WKWebView.themeColor): the icons over it. The same as the
/// Android window's PageTheme.darkInk.
public enum PageTheme {
    /// Whether the status bar's icons over this colour (0…1 each) are the dark ones (a light ground): its relative luminance
    /// (sRGB, WCAG) over the point where black and white text have the same contrast on it. A page in Clean light on a phone
    /// at night paints the bar light — the system's white icons would vanish.
    public static func darkInk(red: Double, green: Double, blue: Double) -> Bool {
        func lin(_ c: Double) -> Double { c <= 0.03928 ? c / 12.92 : pow((c + 0.055) / 1.055, 2.4) }
        return 0.2126 * lin(red) + 0.7152 * lin(green) + 0.0722 * lin(blue) > 0.179
    }
}
