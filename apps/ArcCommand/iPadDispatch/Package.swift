// swift-tools-version: 6.0
// ARC-M07 iPad dispatch dashboard (#528). Lab / Mock Hub only.

import PackageDescription

let package = Package(
    name: "ArcCommandIPadDispatch",
    platforms: [
        .iOS(.v18),
        .macOS(.v15),
    ],
    products: [
        .library(
            name: "ArcCommandIPadDispatch",
            targets: ["ArcCommandIPadDispatch"]
        ),
    ],
    dependencies: [
        .package(path: "../ClientSDK"),
        .package(path: "../DesignSystem"),
    ],
    targets: [
        .target(
            name: "ArcCommandIPadDispatch",
            dependencies: [
                .product(name: "ArcCommandSDK", package: "ClientSDK"),
                .product(name: "ArcCommandDesignSystem", package: "DesignSystem"),
            ],
            swiftSettings: [
                .enableUpcomingFeature("StrictConcurrency"),
            ]
        ),
        .testTarget(
            name: "ArcCommandIPadDispatchTests",
            dependencies: [
                "ArcCommandIPadDispatch",
                .product(name: "ArcCommandSDK", package: "ClientSDK"),
            ],
            resources: [
                .copy("Fixtures"),
            ]
        ),
    ]
)