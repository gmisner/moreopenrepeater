import SwiftUI

#if canImport(AppKit)
import AppKit
private typealias PlatformColor = NSColor
#elseif canImport(UIKit)
import UIKit
private typealias PlatformColor = UIColor
#endif

/// Lab / CI accessibility floors for ARC Command native UI (#540, `MASTER.md`).
public enum ArcAccessibilityPolicy {
    public static let minimumTextContrastRatio: Double = 4.5
    public static let minimumTouchTargetPoints: CGFloat = ArcMetrics.minTouchTarget

    /// Whole labels that would be color-only or meaningless in VoiceOver.
    private static let bannedWholeLabels: Set<String> = [
        "red", "green", "amber", "gray", "grey", "cyan", "blue", "yellow", "orange",
    ]

    public static func isVoiceOverLabelSubstantive(_ label: String) -> Bool {
        let trimmed = label.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else { return false }
        let lower = trimmed.lowercased()
        if bannedWholeLabels.contains(lower) { return false }
        return lower.rangeOfCharacter(from: .letters) != nil
    }

    /// WCAG 2.x contrast ratio for sRGB foreground on background.
    public static func contrastRatio(foreground: Color, background: Color) -> Double? {
        guard let fg = relativeLuminance(foreground), let bg = relativeLuminance(background) else {
            return nil
        }
        let lighter = max(fg, bg)
        let darker = min(fg, bg)
        return (lighter + 0.05) / (darker + 0.05)
    }

    private static func relativeLuminance(_ color: Color) -> Double? {
        guard let (r, g, b) = sRGBComponents(color) else { return nil }
        func channel(_ value: Double) -> Double {
            value <= 0.03928 ? value / 12.92 : pow((value + 0.055) / 1.055, 2.4)
        }
        let rl = channel(r)
        let gl = channel(g)
        let bl = channel(b)
        return 0.2126 * rl + 0.7152 * gl + 0.0722 * bl
    }

    private static func sRGBComponents(_ color: Color) -> (Double, Double, Double)? {
        #if canImport(AppKit)
        guard let converted = PlatformColor(color).usingColorSpace(.sRGB) else { return nil }
        return (Double(converted.redComponent), Double(converted.greenComponent), Double(converted.blueComponent))
        #elseif canImport(UIKit)
        var r: CGFloat = 0
        var g: CGFloat = 0
        var b: CGFloat = 0
        var a: CGFloat = 0
        guard PlatformColor(color).getRed(&r, green: &g, blue: &b, alpha: &a) else { return nil }
        return (Double(r), Double(g), Double(b))
        #else
        return nil
        #endif
    }
}