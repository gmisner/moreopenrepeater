// swift-tools-version: 6.0
// ARC Command iPhone operator dashboard shell (#527). Mock Hub / lab only.

import PackageDescription

let package = Package(
    name: "ArcCommandOperatorShell",
    platforms: [
        .iOS(.v18),
        .macOS(.v15),
    ],
    products: [
        .library(
            name: "ArcCommandOperatorShell",
            targets: ["ArcCommandOperatorShell"]
        ),
    ],
    dependencies: [
        .package(path: "../ClientSDK"),
        .package(path: "../DesignSystem"),
        .package(path: "../WatchCompanion"),
    ],
    targets: [
        .target(
            name: "ArcCommandOperatorShell",
            dependencies: [
                .product(name: "ArcCommandSDK", package: "ClientSDK"),
                .product(name: "ArcCommandDesignSystem", package: "DesignSystem"),
                .product(name: "ArcCommandWatchCompanion", package: "WatchCompanion"),
            ],
            swiftSettings: [
                .enableUpcomingFeature("StrictConcurrency"),
            ]
        ),
        .testTarget(
            name: "ArcCommandOperatorShellTests",
            dependencies: ["ArcCommandOperatorShell"],
            resources: [
                .copy("Fixtures"),
            ]
        ),
    ]
)