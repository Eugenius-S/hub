import XCTest
@testable import HubKit

/// The status bar's icons over the page's colour: the same cases as the Android side's PageThemeTest.
final class PageThemeTests: XCTestCase {
    private func ink(_ hex: String) -> Bool {
        let c = HubColor(hex)!
        return PageTheme.darkInk(red: Double(c.red) / 255, green: Double(c.green) / 255, blue: Double(c.blue) / 255)
    }

    func testTheIconsAreDarkOnALightGroundWhateverTheSystemsLook() {
        for light in ["#ffffff", "#f1f1f3", "#f4f4f5"] { XCTAssertTrue(ink(light), light) }
        for dark in ["#121214", "#1c1c1f", "#161619", "#000000"] { XCTAssertFalse(ink(dark), dark) }
        XCTAssertTrue(ink("#808080"))    // the middle grey: black reads better
        XCTAssertFalse(ink("#555555"))
    }
}
