import CoreGraphics
import Foundation
import ImageIO
#if canImport(Vision)
import Vision
#endif

/// The QR codes in a picture, read by the system's Vision (VNDetectBarcodesRequest), no library of ours. A Mac has no
/// camera for the pairing scanner: there the person pastes a screenshot of the hub's code, drops the picture or picks
/// the file, and this reads what is on it. It returns the strings only — whether one is a pairing link of this hub,
/// and every check of it, stay where the scanner's string goes (the shell's `link()`, then `Pairing.pair`).
public enum QRImage {
    /// A picture bigger than this is not read: a screenshot of a whole display is a few MB, a photo of a sheet more.
    public static let maxBytes = 12 * 1024 * 1024
    /// Decoded no larger than this on a side (a Retina display's screenshot is below it): memory stays small.
    static let maxSide = 4096
    /// A picture that claims more pixels than this is not decoded at all (a few bytes can claim a gigapixel).
    static let maxPixels = 120_000_000
    /// Codes taken from one picture, and the longest of them: a pairing link is a few hundred characters.
    static let maxCodes = 8
    static let maxLength = 4096

    public enum Failure: Error, Equatable {
        case tooBig      // more bytes than maxBytes
        case notImage    // not a picture the system reads, or claims too many pixels
        case noCode      // a picture, and no QR code in it
    }

    /// The QR strings of the picture, the first found first, each once. Throws `Failure`.
    public static func decode(_ data: Data) throws -> [String] {
        guard data.count <= maxBytes else { throw Failure.tooBig }
        guard let source = CGImageSourceCreateWithData(data as CFData, nil), CGImageSourceGetCount(source) > 0,
              let props = CGImageSourceCopyPropertiesAtIndex(source, 0, nil) as? [CFString: Any],
              let w = (props[kCGImagePropertyPixelWidth] as? NSNumber)?.intValue,
              let h = (props[kCGImagePropertyPixelHeight] as? NSNumber)?.intValue,
              w > 0, h > 0, w <= 1 << 20, h <= 1 << 20, w * h <= maxPixels else { throw Failure.notImage }
        let options: [CFString: Any] = [
            kCGImageSourceCreateThumbnailFromImageAlways: true,
            kCGImageSourceCreateThumbnailWithTransform: true,
            kCGImageSourceThumbnailMaxPixelSize: min(max(w, h), maxSide),   // never enlarged: a small picture stays small
        ]
        guard let image = CGImageSourceCreateThumbnailAtIndex(source, 0, options as CFDictionary) else { throw Failure.notImage }
        let codes = try read(image)
        if codes.isEmpty { throw Failure.noCode }
        return codes
    }

    static func read(_ image: CGImage) throws -> [String] {
        #if canImport(Vision)
        let request = VNDetectBarcodesRequest()
        request.symbologies = [.qr]
        do { try VNImageRequestHandler(cgImage: image, options: [:]).perform([request]) } catch { throw Failure.noCode }
        var out: [String] = []
        for o in request.results ?? [] {
            guard let s = o.payloadStringValue, !s.isEmpty, s.count <= maxLength, !out.contains(s) else { continue }
            out.append(s)
            if out.count == maxCodes { break }
        }
        return out
        #else
        throw Failure.noCode
        #endif
    }
}
