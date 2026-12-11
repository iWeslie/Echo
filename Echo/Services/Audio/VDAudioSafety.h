#pragma once
#import <AVFoundation/AVFoundation.h>

NS_ASSUME_NONNULL_BEGIN

// AVFAudio can raise Objective-C exceptions during a hardware route change.
// Catch them before they unwind through a Swift task's executor bookkeeping.
@interface VDAudioSafety : NSObject
+ (BOOL)installInputTap:(AVAudioInputNode *)node
                 format:(AVAudioFormat *)format
             bufferSize:(AVAudioFrameCount)size
                handler:(AVAudioNodeTapBlock)handler
                  error:(NSError * _Nullable * _Nullable)error;
+ (BOOL)prepareEngine:(AVAudioEngine *)engine error:(NSError * _Nullable * _Nullable)error;
+ (BOOL)startEngine:(AVAudioEngine *)engine error:(NSError * _Nullable * _Nullable)error;
@end

NS_ASSUME_NONNULL_END
