#import "VDAudioSafetyTestDriver.h"
#import "../VoiceDock/Services/Audio/VDAudioSafety.h"

// Throw only in Objective-C, as AVFAudio does. A Swift override that throws
// NSException would itself unwind through Swift and invalidate this test.
@interface VDThrowingAudioEngine : AVAudioEngine
@end
@implementation VDThrowingAudioEngine
- (void)prepare {
  @throw [NSException exceptionWithName:@"InjectedAudioRouteChange"
    reason:@"input hw 48000, stale client 24000" userInfo:nil];
}
- (BOOL)startAndReturnError:(NSError **)error {
  @throw [NSException exceptionWithName:@"InjectedAudioRouteChange"
    reason:@"hardware changed before start" userInfo:nil];
}
@end

// A test double for the input-node selector contract. No real microphone or
// audio engine is touched by the tap exception and stale-format tests.
@interface VDFakeInputNode : NSObject
- (AVAudioFormat *)inputFormatForBus:(AVAudioNodeBus)bus;
- (AVAudioFormat *)outputFormatForBus:(AVAudioNodeBus)bus;
- (void)installTapOnBus:(AVAudioNodeBus)bus bufferSize:(AVAudioFrameCount)size
                format:(AVAudioFormat *)format block:(AVAudioNodeTapBlock)block;
@end
@implementation VDFakeInputNode
- (AVAudioFormat *)inputFormatForBus:(AVAudioNodeBus)bus {
  return [[AVAudioFormat alloc] initWithCommonFormat:AVAudioPCMFormatFloat32
    sampleRate:48000 channels:1 interleaved:NO];
}
- (AVAudioFormat *)outputFormatForBus:(AVAudioNodeBus)bus { return [self inputFormatForBus:bus]; }
- (void)installTapOnBus:(AVAudioNodeBus)bus bufferSize:(AVAudioFrameCount)size
                format:(AVAudioFormat *)format block:(AVAudioNodeTapBlock)block {
  @throw [NSException exceptionWithName:@"InjectedAudioRouteChange"
    reason:@"route changed during tap installation" userInfo:nil];
}
@end

@implementation VDAudioSafetyTestDriver
+ (NSError *)prepareException {
  NSError *error = nil;
  [VDAudioSafety prepareEngine:[VDThrowingAudioEngine new] error:&error];
  return error;
}
+ (NSError *)startException {
  NSError *error = nil;
  [VDAudioSafety startEngine:[VDThrowingAudioEngine new] error:&error];
  return error;
}
+ (NSError *)tapErrorAtRate:(double)rate {
  NSError *error = nil;
  AVAudioFormat *format = [[AVAudioFormat alloc] initWithCommonFormat:AVAudioPCMFormatFloat32
    sampleRate:rate channels:1 interleaved:NO];
  [VDAudioSafety installInputTap:(AVAudioInputNode *)(id)[VDFakeInputNode new]
    format:format bufferSize:512 handler:^(AVAudioPCMBuffer *buffer, AVAudioTime *when) {}
    error:&error];
  return error;
}
+ (NSError *)tapException { return [self tapErrorAtRate:48000]; }
+ (NSError *)staleTapFormat { return [self tapErrorAtRate:24000]; }
@end
