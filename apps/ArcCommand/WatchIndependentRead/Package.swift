// swift-tools-version: 6.0
// Phone-independent Watch HTTPS read + OIDC PKCE lab spike (#579, ADR 0020).

import PackageDescription

let package = Package(
    name: "ArcCommandWatchIndependentRead",
    platforms: [
        .macOS(.v15),
        .watchOS(.v11),
    ],
    products: [
        .library(
            name: "ArcCommandWatchIndependentRead",
            targets: ["ArcCommandWatchIndependentRead"]
        ),
    ],
    dependencies: [
        .package(path: "../ClientSDK"),
        .package(path: "../WatchCompanion"),
    ],
    targets: [
        .target(
            name: "ArcCommandWatchIndependentRead",
            dependencies: [
                .product(name: "ArcCommandSDK", package: "ClientSDK"),
                .product(name: "ArcCommandWatchCompanion", package: "WatchCompanion"),
            ],
            swiftSettings: [
                .enableUpcomingFeature("StrictConcurrency"),
            ]
        ),
        .testTarget(
            name: "ArcCommandWatchIndependentReadTests",
            dependencies: ["ArcCommandWatchIndependentRead"],
            resources: [
                .copy("Fixtures"),
            ]
        ),
    ]
)