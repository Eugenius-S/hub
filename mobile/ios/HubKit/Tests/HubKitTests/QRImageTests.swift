import CoreImage
import Foundation
import ImageIO
import XCTest
@testable import HubKit

/// The QR codes in a picture (the Mac's pairing: a pasted screenshot, a dropped or chosen file) — made here with
/// CoreImage's own generator and read back by Vision, on a white sheet the way a screenshot has them.
final class QRImageTests: XCTestCase {
    private let link = "https://connect.example.test/pair#v=1&s=s1.example.test&r=abcdefghijklmnopqrstuvwxyz"
        + "&k=AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA&t=abcdefghijklmnopqrstuv&n=Maps%20hub"

    /// A PNG: the codes side by side on a white sheet of the given size, each `module` pixels per module.
    private func picture(_ texts: [String], module: CGFloat = 6, sheet: CGSize = CGSize(width: 900, height: 500)) -> Data {
        var canvas = CIImage(color: .white).cropped(to: CGRect(origin: .zero, size: sheet))
        var x: CGFloat = 60
        for text in texts {
            let f = CIFilter(name: "CIQRCodeGenerator")!
            f.setValue(Data(text.utf8), forKey: "inputMessage")
            f.setValue("M", forKey: "inputCorrectionLevel")
            let qr = f.outputImage!.samplingNearest().transformed(by: CGAffineTransform(scaleX: module, y: module))
            canvas = qr.transformed(by: CGAffineTransform(translationX: x, y: 60)).composited(over: canvas)
            x += qr.extent.width + 60
        }
        let cg = CIContext().createCGImage(canvas, from: canvas.extent)!
        let out = NSMutableData()
        let dest = CGImageDestinationCreateWithData(out, "public.png" as CFString, 1, nil)!
        CGImageDestinationAddImage(dest, cg, nil)
        XCTAssertTrue(CGImageDestinationFinalize(dest))
        return out as Data
    }

    func testAPairingLinkComesBackAsItWas() throws {
        XCTAssertEqual(try QRImage.decode(picture([link])), [link])
    }

    func testAForeignCodeIsReadToo() throws {
        // what it is, the shell decides (it refuses what is not a pairing link, as it does the scanner's string)
        XCTAssertEqual(try QRImage.decode(picture(["https://example.test/menu"])), ["https://example.test/menu"])
    }

    func testASmallCodeOnABigScreenshot() throws {
        let big = picture([link], module: 3, sheet: CGSize(width: 2880, height: 1800))
        XCTAssertEqual(try QRImage.decode(big), [link])
    }

    func testTwoCodesInOnePictureAreBothGiven() throws {
        let both = Set(try QRImage.decode(picture([link, "https://example.test/other"])))
        XCTAssertEqual(both, [link, "https://example.test/other"])
    }

    func testAPictureWithoutACodeIsRefused() {
        XCTAssertThrowsError(try QRImage.decode(picture([]))) { XCTAssertEqual($0 as? QRImage.Failure, .noCode) }
    }

    func testWhatIsNotAPictureIsRefused() {
        for data in [Data(), Data("not a picture".utf8), Data(repeating: 0xff, count: 4096)] {
            XCTAssertThrowsError(try QRImage.decode(data)) { XCTAssertEqual($0 as? QRImage.Failure, .notImage) }
        }
    }

    func testABigFileIsNotRead() {
        XCTAssertThrowsError(try QRImage.decode(Data(count: QRImage.maxBytes + 1))) {
            XCTAssertEqual($0 as? QRImage.Failure, .tooBig)
        }
    }
}
