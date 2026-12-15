import ArcCommandDesignSystem
import SwiftUI

public struct ArcDispatchTXPanel: View {
    @Environment(\.arcPalette) private var palette

  @Bindable public var model: ArcDispatchConsoleModel
    public let pttInteractor: ArcDispatchPTTInteractor?

    public init(model: ArcDispatchConsoleModel, pttInteractor: ArcDispatchPTTInteractor?) {
        self.model = model
        self.pttInteractor = pttInteractor
    }

    public var body: some View {
        ArcAdaptiveCard(title: "Transmit") {
            VStack(alignment: .leading, spacing: 12) {
                destinationRow
                ArcDispatchPTTControl(
                    phase: model.pttPhase(),
                    isEnabled: pttInteractor?.canBeginTransmit == true,
                    onPress: {
                        Task { await pttInteractor?.beginHold() }
                    },
                    onRelease: {
                        Task { await pttInteractor?.endHold() }
                    }
                )
            }
        }
    }

    private var destinationRow: some View {
        VStack(alignment: .leading, spacing: 4) {
            Text("TX destination")
                .font(.caption.weight(.semibold))
                .foregroundStyle(palette.textSecondary)
            if let label = model.transmitDestinationLabel() {
                Text(label)
                    .font(.headline)
                    .foregroundStyle(palette.txConfirmed)
                    .accessibilityLabel("Transmit destination, \(label)")
            } else {
                Text("Choose a channel — monitor taps do not set TX")
                    .font(.subheadline)
                    .foregroundStyle(palette.textSecondary)
                    .accessibilityLabel("No transmit destination selected")
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}