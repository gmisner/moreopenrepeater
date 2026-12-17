// swift-tools-version: 6.0
// ARC Command paired read-only Watch companion projection (#539). Mock Hub / lab only.

import PackageDescription

let package = Package(
    name: "ArcCommandWatchCompanion",
    platforms: [
        .iOS(.v18),
        .macOS(.v15),
        .watchOS(.v11),
    ],
    products: [
        .library(
            name: "ArcCommandWatchCompanion",
            targets: ["ArcCommandWatchCompanion"]
        ),
        .library(
            name: "ArcCommandWatchCompanionWatchUI",
            targets: ["ArcCommandWatchCompanionWatchUI"]
        ),
    ],
    dependencies: [
        .package(path: "../ClientSDK"),
    ],
    targets: [
        .target(
            name: "ArcCommandWatchCompanion",
            dependencies: [
                .product(name: "ArcCommandSDK", package: "ClientSDK"),
            ],
            swiftSettings: [
                .enableUpcomingFeature("StrictConcurrency"),
            ]
        ),
        .target(
            name: "ArcCommandWatchCompanionWatchUI",
            dependencies: ["ArcCommandWatchCompanion"],
            swiftSettings: [
                .enableUpcomingFeature("StrictConcurrency"),
            ]
        ),
        .testTarget(
            name: "ArcCommandWatchCompanionTests",
            dependencies: ["ArcCommandWatchCompanion"],
            resources: [
                .copy("Fixtures"),
            ]
        ),
    ]
)