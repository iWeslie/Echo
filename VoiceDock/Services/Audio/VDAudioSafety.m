#import "VDAudioSafety.h"

static NSError *VDAudioExceptionError(NSException *exception) {
  return [NSError errorWithDomain:@"VoiceDock.AudioGraph" code:31 userInfo:@{
    NSLocalizedDescriptionKey: @"音频设备格式已变化，请重试。",
    @"exceptionName": exception.name,
    @"audioReason": exception.reason ?: @""
  }];
}

@implementation VDAudioSafety
+ (BOOL)installInputTap:(AVAudioInputNode *)node format:(AVAudioFormat *)format
             bufferSize:(AVAudioFrameCount)size handler:(AVAudioNodeTapBlock)handler
                  error:(NSError **)error {
  @try {
    AVAudioFormat *hardware = [node inputFormatForBus:0];
    if (hardware.sampleRate <= 0 || hardware.channelCount == 0 ||
        hardware.sampleRate != format.sampleRate || hardware.channelCount != format.channelCount) {
      if (error) *error = [NSError errorWithDomain:@"VoiceDock.AudioGraph" code:32 userInfo:@{
        NSLocalizedDescriptionKey: @"麦克风采样率已变化，请重试。"
      }];
      return NO;
    }
    // An earlier 24kHz playback graph can leave the input's client bus stale
    // while the hardware is 48kHz. The input tap must use the hardware format.
    AVAudioFormat *client = [node outputFormatForBus:0];
    if (client.sampleRate != hardware.sampleRate || client.channelCount != hardware.channelCount) {
      [node.engine disconnectNodeOutput:node];
    }
    [node installTapOnBus:0 bufferSize:size format:format block:handler];
    return YES;
  } @catch (NSException *exception) {
    if (error) *error = VDAudioExceptionError(exception);
    return NO;
  }
}
+ (BOOL)prepareEngine:(AVAudioEngine *)engine error:(NSError **)error {
  @try {
    [engine prepare];
    return YES;
  } @catch (NSException *exception) {
    if (error) *error = VDAudioExceptionError(exception);
    return NO;
  }
}
+ (BOOL)startEngine:(AVAudioEngine *)engine error:(NSError **)error {
  @try {
    return [engine startAndReturnError:error];
  } @catch (NSException *exception) {
    if (error) *error = VDAudioExceptionError(exception);
    return NO;
  }
}
@end
