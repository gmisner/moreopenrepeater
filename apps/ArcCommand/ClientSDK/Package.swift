// swift-tools-version: 6.0
// ARC Command shared client SDK (ARC-M03, #524). Mock Hub / lab only — no live RF.

import PackageDescription

let package = Package(
    name: "ArcCommandSDK",
    platforms: [
        .iOS(.v18),
        .macOS(.v15),
    ],
    products: [
        .library(
            name: "ArcCommandSDK",
            targets: ["ArcCommandSDK"]
        ),
    ],
    targets: [
        .target(
            name: "ArcCommandSDK",
            swiftSettings: [
                .enableUpcomingFeature("StrictConcurrency"),
            ]
        ),
        .testTarget(
            name: "ArcCommandSDKTests",
            dependencies: ["ArcCommandSDK"],
            resources: [
                .copy("Fixtures"),
            ]
        ),
        .testTarget(
            name: "ArcCommandSDKLabHarnessTests",
            dependencies: ["ArcCommandSDK"],
            resources: [
                .copy("Fixtures"),
            ]
        ),
    ]
)