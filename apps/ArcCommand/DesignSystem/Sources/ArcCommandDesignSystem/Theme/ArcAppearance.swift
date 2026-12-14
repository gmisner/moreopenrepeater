import SwiftUI

/// ARC Command surface theme. Independent from the MOR dashboard PWA (`frontend/`).
public enum ArcAppearance: String, CaseIterable, Sendable {
    case dark
    case dim
    case light

    public var displayName: String {
        switch self {
        case .dark: "Dark"
        case .dim: "Dim"
        case .light: "Light"
        }
    }
}

/// Semantic palette aligned with epic #521 mockups: dark slate, cyan selection,
/// green RX, amber confirmed TX, gray idle, red faults.
public struct ArcColorPalette: Sendable, Equatable {
    public var background: Color
    public var surface: Color
    public var surfaceElevated: Color
    public var border: Color
    public var textPrimary: Color
    public var textSecondary: Color
    public var selection: Color
    public var rx: Color
    public var txConfirmed: Color
    public var idle: Color
    public var fault: Color
    public var onStatus: Color

    public init(
        background: Color,
        surface: Color,
        surfaceElevated: Color,
        border: Color,
        textPrimary: Color,
        textSecondary: Color,
        selection: Color,
        rx: Color,
        txConfirmed: Color,
        idle: Color,
        fault: Color,
        onStatus: Color
    ) {
        self.background = background
        self.surface = surface
        self.surfaceElevated = surfaceElevated
        self.border = border
        self.textPrimary = textPrimary
        self.textSecondary = textSecondary
        self.selection = selection
        self.rx = rx
        self.txConfirmed = txConfirmed
        self.idle = idle
        self.fault = fault
        self.onStatus = onStatus
    }

    public static func palette(for appearance: ArcAppearance) -> ArcColorPalette {
        switch appearance {
        case .dark:
            ArcColorPalette(
                background: Color(red: 0.043, green: 0.071, blue: 0.125),
                surface: Color(red: 0.078, green: 0.110, blue: 0.173),
                surfaceElevated: Color(red: 0.102, green: 0.141, blue: 0.212),
                border: Color(red: 0.141, green: 0.188, blue: 0.267),
                textPrimary: Color(red: 0.898, green: 0.906, blue: 0.922),
                textSecondary: Color(red: 0.541, green: 0.569, blue: 0.612),
                selection: Color(red: 0.133, green: 0.827, blue: 0.933),
                rx: Color(red: 0.208, green: 0.816, blue: 0.498),
                txConfirmed: Color(red: 1.0, green: 0.690, blue: 0.125),
                idle: Color(red: 0.227, green: 0.251, blue: 0.290),
                fault: Color(red: 1.0, green: 0.439, blue: 0.439),
                onStatus: Color(red: 0.043, green: 0.071, blue: 0.125)
            )
        case .dim:
            ArcColorPalette(
                background: Color(red: 0.059, green: 0.082, blue: 0.122),
                surface: Color(red: 0.090, green: 0.118, blue: 0.165),
                surfaceElevated: Color(red: 0.114, green: 0.145, blue: 0.196),
                border: Color(red: 0.165, green: 0.196, blue: 0.247),
                textPrimary: Color(red: 0.859, green: 0.875, blue: 0.898),
                textSecondary: Color(red: 0.502, green: 0.541, blue: 0.600),
                selection: Color(red: 0.110, green: 0.722, blue: 0.824),
                rx: Color(red: 0.188, green: 0.722, blue: 0.447),
                txConfirmed: Color(red: 0.910, green: 0.635, blue: 0.118),
                idle: Color(red: 0.290, green: 0.318, blue: 0.365),
                fault: Color(red: 0.910, green: 0.408, blue: 0.408),
                onStatus: Color(red: 0.059, green: 0.082, blue: 0.122)
            )
        case .light:
            ArcColorPalette(
                background: Color(red: 0.953, green: 0.957, blue: 0.965),
                surface: Color.white,
                surfaceElevated: Color(red: 0.933, green: 0.941, blue: 0.953),
                border: Color(red: 0.835, green: 0.851, blue: 0.871),
                textPrimary: Color(red: 0.102, green: 0.114, blue: 0.133),
                textSecondary: Color(red: 0.353, green: 0.384, blue: 0.439),
                selection: Color(red: 0.0, green: 0.580, blue: 0.710),
                rx: Color(red: 0.039, green: 0.420, blue: 0.231),
                txConfirmed: Color(red: 0.541, green: 0.322, blue: 0.0),
                idle: Color(red: 0.725, green: 0.749, blue: 0.784),
                fault: Color(red: 0.722, green: 0.161, blue: 0.165),
                onStatus: Color.white
            )
        }
    }
}

/// Minimum touch target per `design-system/moreopenrepeater/MASTER.md` (44pt on touch).
public enum ArcMetrics {
    public static let minTouchTarget: CGFloat = 44
    public static let cardCornerRadius: CGFloat = 10
    public static let chipCornerRadius: CGFloat = 8
    public static let controlSpacing: CGFloat = 8
}

private struct ArcPaletteKey: EnvironmentKey {
    static let defaultValue = ArcColorPalette.palette(for: .dark)
}

private struct ArcAppearanceKey: EnvironmentKey {
    static let defaultValue = ArcAppearance.dark
}

public extension EnvironmentValues {
    var arcPalette: ArcColorPalette {
        get { self[ArcPaletteKey.self] }
        set { self[ArcPaletteKey.self] = newValue }
    }

    var arcAppearance: ArcAppearance {
        get { self[ArcAppearanceKey.self] }
        set { self[ArcAppearanceKey.self] = newValue }
    }
}

public extension View {
    func arcTheme(_ appearance: ArcAppearance) -> some View {
        environment(\.arcAppearance, appearance)
            .environment(\.arcPalette, .palette(for: appearance))
            .preferredColorScheme(appearance == .light ? .light : .dark)
    }
}