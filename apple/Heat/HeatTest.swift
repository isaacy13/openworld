// SPDX-License-Identifier: Apache-2.0
import CryptoKit
import OpenWorldKit
import PhotosUI
import SwiftUI

/// What one run measured. It holds nothing from the video but its size and length.
struct HeatLog: Codable {
    struct Sample: Codable {
        var seconds: Double
        /// nominal, fair, serious, critical.
        var thermal: String
        /// 0 to 1. iOS rounds it.
        var battery: Double?
        var charging: Bool?
        /// The memory iOS counts against the app, now and at its highest since launch.
        var memoryBytes: UInt64?
        var peakMemoryBytes: Int64?
        /// Frames analyzed since the start, over every pass of the video.
        var frames: UInt64
    }

    /// One pass of the video.
    struct Scan: Codable {
        var startSeconds: Double
        var endSeconds: Double
        var status: String
        /// Why it was incomplete or refused.
        var reason: String?
        /// The path that ran: CoreMlGpu or CoreMlCpu.
        var provider: String?
        var detectionLongSide: Int?
        var framesAnalyzed: UInt64
        var facesSeen: UInt64
        var facesCompared: UInt64
    }

    var schema = "openworld.heat.v1"
    /// The commit scripts/heat-test.sh built.
    var build: String?
    /// The unofficial copy of Fast that reads the Mac's curves (scripts/heat-test.sh).
    var bundle = "heat"
    /// Apple's model identifier, like iPhone16,1.
    var model: String
    var system: String
    var startedAt: Date
    var askedProvider: String
    var lowPowerMode: Bool
    var brightness: Double
    var video: MediaFacts
    var samples: [Sample] = []
    var scans: [Scan] = []
    /// `time_limit`, or the code of what ended the run, like `stopped_heat`. Missing when the system killed it.
    var ended: String?
}

/// Scans one video over and over with the real models, as the app would, until the time is up
/// or the app's own rules stop it (`StopPolicy`), and records the device as it goes.
@MainActor
@Observable
final class HeatTest {
    private static let limit: TimeInterval = 20 * 60
    private static let sampleEvery: TimeInterval = 5
    /// SFace, as bundles/fast/manifest.toml pins it. The core refuses a pack of another embedder.
    private static let embedder = "0ba9fbfa01b5270c96627c4ef784da859931e02f04419c829e83484087c34e79"

    private(set) var log: HeatLog?
    /// The last run's result, also after the system killed the app.
    private(set) var file = HeatTest.lastResult()
    private(set) var running = false
    private(set) var status: String?
    private var runner: ScanRunner?
    private var stopping: StopReason?
    private var start = Date()
    /// Frames of the passes that ended, and of the one running.
    private var framesBefore: UInt64 = 0
    private var framesNow: UInt64 = 0

    /// Deletes the video copy and face crops a killed run left, as the app does at launch.
    static func clean() {
        guard let core = Linked.core(), let places = try? Places.standard(bundles: Bundle.main.bundleURL) else { return }
        _ = Housekeeping.launch(core: core, places: places)
    }

    func stop(_ reason: StopReason) {
        guard running, stopping == nil else { return }
        stopping = reason
        runner?.stop(reason)
    }

    func run(_ item: PhotosPickerItem, fast: Bool) async {
        guard !running else { return }
        running = true
        log = nil
        file = nil
        stopping = nil
        framesBefore = 0
        framesNow = 0
        status = "Reading the video"
        ScanKeeper.shared.began()
        defer {
            running = false
            ScanKeeper.shared.ended()
        }
        do {
            guard let core = Linked.core(), let bundles = Bundle.main.url(forResource: "heat-bundles", withExtension: nil),
                  let movie = try await item.loadTransferable(type: PickedMovie.self)?.file else { throw ProbeFailure.unreadable }
            let places = try Places.standard(bundles: bundles)
            defer { Importer.discard(movie, imports: places.imports) }
            let probed = try await VideoDecoder.probe(movie.url)
            let provider = fast ? "CoreMlGpu" : "CoreMlCpu"
            try Self.writePack(places.posters, provider: provider)
            begin(probed.facts, provider: provider)
            let sampler = Task { await self.sample() }
            await scan(core: core, places: places, movie: movie, probed: probed, fast: fast)
            sampler.cancel()
            record()
            save()
            status = "Finished: \(log?.ended ?? "unknown")"
        } catch {
            status = "Could not run: \(error)"
        }
    }

    private func begin(_ facts: MediaFacts, provider: String) {
        start = Date()
        file = URL.documentsDirectory.appendingPathComponent("heat-\(Int(start.timeIntervalSince1970)).json")
        var video = facts
        // When the video was recorded is not part of the measurement.
        video.containerUnix = nil
        let build = Bundle.main.url(forResource: "heat-bundles/commit", withExtension: "txt").flatMap { try? String(contentsOf: $0, encoding: .utf8) }
        log = HeatLog(
            build: build?.trimmingCharacters(in: .whitespacesAndNewlines), model: Self.model(), system: UIDevice.current.systemVersion,
            startedAt: start, askedProvider: provider,
            lowPowerMode: ProcessInfo.processInfo.isLowPowerModeEnabled, brightness: Double(UIScreen.main.brightness), video: video
        )
        status = "Running"
        record()
    }

    private func scan(core: any Core, places: Places, movie: ImportedFile, probed: ProbedMedia, fast: Bool) async {
        let journal = ScanJournal(folder: places.journal)
        while stopping == nil {
            let out = places.newResultFolder()
            let request = ScanRequest(
                input: movie.url.path, bundles: places.bundles.path, bundle: "heat", posters: places.posters.path, out: out.path,
                coverage: .complete, missing: true, wanted: true, accelerate: fast, device: DeviceState.facts(),
                media: probed.facts, fileMtimeUnix: nil
            )
            let marker = journal.begin(out)
            let began = elapsed
            let runner = ScanRunner()
            self.runner = runner
            var report: Report?
            for await update in runner.run(core: core, request: Request.job(request).json, plan: probed.plan) {
                switch update {
                case .event(.progress(let frames, _)): framesNow = frames
                case .event: break
                case .finished(let finished): report = finished
                }
            }
            self.runner = nil
            // The result holds face crops: gone before the next pass.
            _ = core.call(Request.delete(out: out.path).json)
            journal.end(marker)
            guard let report else { break }
            framesBefore += report.counts.framesAnalyzed
            framesNow = 0
            let reason = report.refusal ?? report.reason?.code
            log?.scans.append(HeatLog.Scan(
                startSeconds: began, endSeconds: elapsed, status: report.status.rawValue, reason: reason, provider: report.provider,
                detectionLongSide: report.detectionLongSide, framesAnalyzed: report.counts.framesAnalyzed,
                facesSeen: report.counts.facesSeen, facesCompared: report.counts.facesCompared
            ))
            if report.status != .complete {
                log?.ended = reason
                break
            }
        }
        if let stopping {
            log?.ended = stopping == .cancel ? "time_limit" : "stopped_\(stopping.rawValue)"
        }
    }

    /// Checks the app's stop rules each second and records every `sampleEvery` seconds.
    private func sample() async {
        while (try? await Task.sleep(for: .seconds(1))) != nil {
            if let reason = StopPolicy.reason(for: DeviceState.facts()) { stop(reason) }
            if elapsed >= Self.limit { stop(.cancel) }
            if elapsed - (log?.samples.last?.seconds ?? 0) >= Self.sampleEvery {
                record()
                // Saved as it goes: a run the system kills keeps what it measured.
                save()
            }
        }
    }

    private var elapsed: Double { Date().timeIntervalSince(start) }

    private func record() {
        let device = DeviceState.facts()
        let memory = Self.memory()
        log?.samples.append(HeatLog.Sample(
            seconds: elapsed, thermal: DeviceState.thermal(), battery: device.battery, charging: device.charging,
            memoryBytes: memory?.phys_footprint, peakMemoryBytes: memory?.ledger_phys_footprint_peak,
            frames: framesBefore + framesNow
        ))
    }

    private func save() {
        guard let log, let file else { return }
        let encoder = JSONEncoder()
        encoder.dateEncodingStrategy = .iso8601
        encoder.outputFormatting = [.prettyPrinted, .sortedKeys]
        try? encoder.encode(log).write(to: file, options: .atomic)
    }

    /// One made-up vector, so the embedder runs as it does against real posters. It is nobody's face.
    private static func writePack(_ folder: URL, provider: String) throws {
        let now = Date()
        let pack: [String: Any] = [
            "schema": "openworld.poster_pack.v1", "id": "heat-test", "source": "heat test", "perception": "onnx",
            "created_at": now.formatted(.iso8601), "expires_at": now.addingTimeInterval(86400).formatted(.iso8601),
            "embedder_sha256": embedder, "provider": provider,
            "posters": [["id": "heat-test", "class": "missing", "title": "Heat test", "embedding": [1] + [Int](repeating: 0, count: 127)]],
        ]
        let data = try JSONSerialization.data(withJSONObject: pack)
        try? FileManager.default.removeItem(at: folder)
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        try data.write(to: folder.appendingPathComponent("snapshot.json"))
        let digest = SHA256.hash(data: data).map { String(format: "%02x", $0) }.joined()
        try Data(digest.utf8).write(to: folder.appendingPathComponent("snapshot.sha256"))
    }

    private static func model() -> String {
        var info = utsname()
        uname(&info)
        return withUnsafeBytes(of: &info.machine) { String(decoding: $0.prefix { $0 != 0 }, as: UTF8.self) }
    }

    private static func lastResult() -> URL? {
        let files = (try? FileManager.default.contentsOfDirectory(at: .documentsDirectory, includingPropertiesForKeys: nil)) ?? []
        // The name ends in the start time.
        return files.filter { $0.lastPathComponent.hasPrefix("heat-") }.max { $0.lastPathComponent < $1.lastPathComponent }
    }

    private static func memory() -> task_vm_info_data_t? {
        var info = task_vm_info_data_t()
        var count = mach_msg_type_number_t(MemoryLayout<task_vm_info_data_t>.size / MemoryLayout<natural_t>.size)
        let result = withUnsafeMutablePointer(to: &info) {
            $0.withMemoryRebound(to: integer_t.self, capacity: Int(count)) {
                task_info(mach_task_self_, task_flavor_t(TASK_VM_INFO), $0, &count)
            }
        }
        return result == KERN_SUCCESS ? info : nil
    }
}
