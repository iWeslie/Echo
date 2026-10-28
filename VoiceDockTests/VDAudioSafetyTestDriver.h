#pragma once
#import <Foundation/Foundation.h>

@interface VDAudioSafetyTestDriver : NSObject
+ (NSError * _Nullable)prepareException;
+ (NSError * _Nullable)startException;
+ (NSError * _Nullable)tapException;
+ (NSError * _Nullable)staleTapFormat;
@end
