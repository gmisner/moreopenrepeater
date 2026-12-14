// swift-tools-version: 6.0
// ARC Command design system (#526). Fixtures and previews only — no production networking.

import PackageDescription

let package = Package(
    name: "ArcCommandDesignSystem",
    platforms: [
        .iOS(.v18),
        .macOS(.v15),
    ],
    products: [
        .library(
            name: "ArcCommandDesignSystem",
            targets: ["ArcCommandDesignSystem"]
        ),
    ],
    targets: [
        .target(
            name: "ArcCommandDesignSystem",
            swiftSettings: [
                .enableUpcomingFeature("StrictConcurrency"),
            ]
        ),
        .testTarget(
            name: "ArcCommandDesignSystemTests",
            dependencies: ["ArcCommandDesignSystem"]
        ),
    ]
)