// Private local pipe for the F8 recorder. No files, device selection or networking.
import AVFoundation
import CoreAudio
import Darwin
import Foundation

// The recorder maps these failures to safe messages without logging audio or device details.
enum Failure: Int32, Error {
    case permission = 3, timeout, unavailable
}

func hasDefault(_ selector: AudioObjectPropertySelector) -> Bool {
    var address = AudioObjectPropertyAddress(mSelector: selector, mScope: kAudioObjectPropertyScopeGlobal,
                                             mElement: kAudioObjectPropertyElementMain)
    var device = AudioDeviceID(kAudioObjectUnknown)
    var size = UInt32(MemoryLayout.size(ofValue: device))
    return AudioObjectGetPropertyData(AudioObjectID(kAudioObjectSystemObject), &address, 0, nil,
                                      &size, &device) == noErr && device != kAudioObjectUnknown
}

func permission() -> String {
    switch AVCaptureDevice.authorizationStatus(for: .audio) {
    case .authorized: return "authorized"
    case .restricted: return "restricted"
    case .denied: return "denied"
    case .notDetermined: return "notDetermined"
    @unknown default: return "unknown"
    }
}

func requireMicrophone() throws {
    if permission() == "notDetermined" {
        let answered = DispatchSemaphore(value: 0)
        AVCaptureDevice.requestAccess(for: .audio) { _ in answered.signal() }
        guard answered.wait(timeout: .now() + 30) == .success else { throw Failure.timeout }
    }
    guard permission() == "authorized" else { throw Failure.permission }
}

// Keep one rate converter across callbacks, so its filter state survives tap boundaries.
struct Capture {
    let converter: AVAudioConverter

    init(_ input: AVAudioFormat) throws {
        guard input.sampleRate > 0, input.channelCount > 0,
              let pcm = AVAudioFormat(commonFormat: .pcmFormatInt16, sampleRate: 16000,
                                      channels: 1, interleaved: true),
              let converter = AVAudioConverter(from: input, to: pcm) else { throw Failure.unavailable }
        converter.downmix = input.channelCount > 1
        self.converter = converter
    }

    func convert(_ input: AVAudioPCMBuffer) throws -> AVAudioPCMBuffer {
        let frames = ceil(Double(input.frameLength) * 16000 / input.format.sampleRate)
        guard let output = AVAudioPCMBuffer(pcmFormat: converter.outputFormat,
                                             frameCapacity: AVAudioFrameCount(frames) + 128)
            else { throw Failure.unavailable }
        var supplied = false
        var error: NSError?
        let status = converter.convert(to: output, error: &error) { _, state in
            if supplied {
                state.pointee = .noDataNow
                return nil
            }
            supplied = true
            state.pointee = .haveData
            return input
        }
        guard status != .error, error == nil else { throw Failure.unavailable }
        return output
    }
}

func record() throws {
    guard hasDefault(kAudioHardwarePropertyDefaultInputDevice) else { throw Failure.unavailable }
    try requireMicrophone()
    let engine = AVAudioEngine()
    let input = engine.inputNode
    let converter = try Capture(input.outputFormat(forBus: 0))
    // Do not queue unbounded samples if the UI stops draining the pipe.
    guard fcntl(STDOUT_FILENO, F_SETFL, O_NONBLOCK) == 0 else { throw Failure.unavailable }
    input.installTap(onBus: 0, bufferSize: 1024, format: nil) { block, _ in
        autoreleasepool {
            guard let pcm = try? converter.convert(block), let samples = pcm.int16ChannelData else {
                _exit(Failure.unavailable.rawValue)
            }
            let bytes = Int(pcm.frameLength) * 2
            if write(STDOUT_FILENO, samples[0], bytes) != bytes {
                _exit(Failure.unavailable.rawValue)
            }
        }
    }
    try engine.start()
    while engine.isRunning { RunLoop.current.run(until: Date(timeIntervalSinceNow: 0.25)) }
    throw Failure.unavailable
}

let replayFormat = AVAudioFormat(standardFormatWithSampleRate: 16000, channels: 1)!

func replayBuffer(_ bytes: [UInt8], count: Int) throws -> AVAudioPCMBuffer {
    guard count > 0, count.isMultiple(of: 2),
          let pcm = AVAudioPCMBuffer(pcmFormat: replayFormat, frameCapacity: AVAudioFrameCount(count / 2)),
          let samples = pcm.floatChannelData else { throw Failure.unavailable }
    for i in 0..<(count / 2) {
        let bits = UInt16(bytes[2*i]) | UInt16(bytes[2*i+1]) << 8
        samples[0][i] = Float(Int16(bitPattern: bits)) / 32768
    }
    pcm.frameLength = pcm.frameCapacity
    return pcm
}

func play() throws {
    guard hasDefault(kAudioHardwarePropertyDefaultOutputDevice) else { throw Failure.unavailable }
    let engine = AVAudioEngine()
    let player = AVAudioPlayerNode()
    engine.attach(player)
    engine.connect(player, to: engine.mainMixerNode, format: replayFormat)
    try engine.start()
    defer { engine.stop() }
    // Queue at most three 100ms buffers, including the one being played.
    // Wait only on completions. On EOF, timeout or bad input there must never
    // be fewer signals than the semaphore's initial count at disposal.
    let completed = DispatchSemaphore(value: 0)
    var pending = 0
    func finishOne() throws {
        guard completed.wait(timeout: .now() + 3) == .success else { throw Failure.unavailable }
        pending -= 1
    }
    var bytes = [UInt8](repeating: 0, count: 3200)
    var partial = 0
    while true {
        let size = bytes.withUnsafeMutableBytes { raw in
            read(STDIN_FILENO, raw.baseAddress! + partial, raw.count - partial)
        }
        guard size >= 0 else { throw Failure.unavailable }
        if size == 0 { break }
        let count = size + partial
        let even = count & ~1
        if even > 0 {
            let pcm = try replayBuffer(bytes, count: even)
            if pending == 3 { try finishOne() }
            player.scheduleBuffer(pcm, completionCallbackType: .dataPlayedBack) { _ in completed.signal() }
            pending += 1
            if !player.isPlaying { player.play() }
        }
        partial = count - even
        if partial != 0 { bytes[0] = bytes[even] }
    }
    guard partial == 0 else { throw Failure.unavailable }
    while pending > 0 { try finishOne() }
}

// Test both conversion paths in memory. Never construct an audio engine or request access.
func selfTest() throws {
    for (rate, width) in [(16000, 1), (24000, 1), (44100, 2), (48000, 1), (48000, 2)] {
        guard let format = AVAudioFormat(standardFormatWithSampleRate: Double(rate),
                                        channels: AVAudioChannelCount(width)),
              let source = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: AVAudioFrameCount(rate / 10)),
              let channels = source.floatChannelData else { throw Failure.unavailable }
        source.frameLength = source.frameCapacity
        for i in 0..<(rate / 10) {
            let value = Float(0.5 * sin(2 * .pi * 440 * Double(i) / Double(rate)))
            for channel in 0..<width { channels[channel][i] = value }
        }
        let capture = try Capture(format)
        var signal = [Float]()
        for _ in 0..<10 {
            let pcm = try capture.convert(source)
            let bytes = Array(UnsafeRawBufferPointer(start: pcm.int16ChannelData![0],
                                                     count: 2 * Int(pcm.frameLength)))
            let replay = try replayBuffer(bytes, count: bytes.count)
            signal += UnsafeBufferPointer(start: replay.floatChannelData![0], count: Int(replay.frameLength))
        }
        let rises = zip(signal, signal.dropFirst()).filter { $0 <= 0 && $1 > 0 }.count
        guard (15800...16000).contains(signal.count), (434...441).contains(rises),
              signal.allSatisfy({ abs($0) < 0.56 }), signal.contains(where: { $0 > 0.45 }),
              signal.contains(where: { $0 < -0.45 }) else { throw Failure.unavailable }
    }
}

guard CommandLine.arguments.count == 2 else { exit(2) }
do {
    switch CommandLine.arguments[1] {
    case "status":
        let input = hasDefault(kAudioHardwarePropertyDefaultInputDevice)
        let output = hasDefault(kAudioHardwarePropertyDefaultOutputDevice)
        print(#"{"permission":"\#(permission())","input":\#(input),"output":\#(output)}"#)
    case "self-test":
        try selfTest()
        print(#"{"ok":true}"#)
    case "record": try record()
    case "play": try play()
    default: exit(2)
    }
} catch let error as Failure {
    exit(error.rawValue)
} catch {
    exit(Failure.unavailable.rawValue)
}
