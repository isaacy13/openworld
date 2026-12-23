// SPDX-License-Identifier: Apache-2.0
import OpenWorldKit
import PhotosUI
import SwiftUI

/// The phone heat test (docs/release-gates.md, Phone thermals). Not the app, and never released.
@main
struct HeatApp: App {
    init() { HeatTest.clean() }

    var body: some Scene {
        WindowGroup { HeatView() }
    }
}

struct HeatView: View {
    @State private var test = HeatTest()
    @State private var fast = true
    @State private var pick: PhotosPickerItem?
    @Environment(\.scenePhase) private var scenePhase

    var body: some View {
        Form {
            Section {
                Picker("Models run on", selection: $fast) {
                    Text("GPU").tag(true)
                    Text("CPU").tag(false)
                }
                .pickerStyle(.segmented)
                PhotosPicker("Choose a video and start", selection: $pick, matching: .videos)
            } footer: {
                Text("Unplug the iPhone and keep this screen open. The test ends by itself after 20 minutes, or sooner if the iPhone gets too hot. Close and reopen the app before switching between GPU and CPU, so only one set of models is in memory.")
            }
            .disabled(test.running)
            if let status = test.status {
                Section("Status") { Text(status) }
            }
            if let log = test.log, let last = log.samples.last {
                Section("Now") {
                    LabeledContent("Time", value: Duration.seconds(last.seconds).formatted(.time(pattern: .minuteSecond)))
                    LabeledContent("Heat", value: last.thermal)
                    LabeledContent("Frames", value: last.frames.formatted())
                }
            }
            if !test.running, let file = test.file {
                ShareLink("Send the result", item: file)
            }
        }
        .onChange(of: pick) { _, item in
            guard let item else { return }
            pick = nil
            Task { await test.run(item, fast: fast) }
        }
        .onChange(of: scenePhase) { _, phase in
            if phase == .background {
                ScanKeeper.shared.enteredBackground()
                test.stop(.background)
            }
        }
    }
}
