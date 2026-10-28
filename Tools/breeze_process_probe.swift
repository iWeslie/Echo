import Foundation

// A silent control: the same Foundation Process launch as the desktop app,
// without any window, audio graph, model changes or extra text processing.
let args = CommandLine.arguments
guard args.count >= 5 else { fatalError("python, working directory, QoS, Python arguments required") }
let helper = Process()
helper.executableURL = URL(fileURLWithPath: args[1])
helper.currentDirectoryURL = URL(fileURLWithPath: args[2])
helper.environment = ProcessInfo.processInfo.environment
helper.qualityOfService = args[3] == "interactive" ? .userInteractive : .userInitiated
helper.arguments = Array(args.dropFirst(4))
helper.standardOutput = FileHandle.standardOutput
helper.standardError = FileHandle.standardError
helper.standardInput = FileHandle.nullDevice
try helper.run()
// The controller closes stdin after every probe, including exceptions.
_ = readLine()
if helper.isRunning { helper.terminate() }
helper.waitUntilExit()
