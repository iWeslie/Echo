"""Finite Foundation activity in the Python helper, not just its GUI parent."""
import ctypes
import functools
import sys


@functools.lru_cache(maxsize=1)
def _api():
    if sys.platform != "darwin":
        return None
    try:
        ctypes.CDLL('/System/Library/Frameworks/Foundation.framework/Foundation')
        objc = ctypes.CDLL('/usr/lib/libobjc.A.dylib')
        objc.objc_getClass.argtypes = [ctypes.c_char_p]
        objc.objc_getClass.restype = ctypes.c_void_p
        objc.sel_registerName.argtypes = [ctypes.c_char_p]
        objc.sel_registerName.restype = ctypes.c_void_p
        address = ctypes.cast(objc.objc_msgSend, ctypes.c_void_p).value
        pointer = ctypes.c_void_p
        send = ctypes.CFUNCTYPE(pointer, pointer, pointer)(address)
        string = ctypes.CFUNCTYPE(pointer, pointer, pointer, ctypes.c_char_p)(address)
        begin = ctypes.CFUNCTYPE(pointer, pointer, pointer, ctypes.c_uint64, pointer)(address)
        end = ctypes.CFUNCTYPE(None, pointer, pointer, pointer)(address)
        release = ctypes.CFUNCTYPE(None, pointer, pointer)(address)
        return objc, send, string, begin, end, release
    except (AttributeError, OSError, ValueError):
        return None


class ProcessActivity:
    def __enter__(self):
        self.api, self.token, self.info = _api(), None, None
        if self.api is None:
            return self
        objc, send, string, begin, _, release = self.api
        selector = objc.sel_registerName
        pool = send(objc.objc_getClass(b'NSAutoreleasePool'), selector(b'new'))
        try:
            self.info = send(objc.objc_getClass(b'NSProcessInfo'), selector(b'processInfo'))
            reason = string(objc.objc_getClass(b'NSString'), selector(b'stringWithUTF8String:'), b'VoiceDock streaming speech')
            # NSActivityUserInitiatedAllowingIdleSystemSleep | LatencyCritical.
            # Neither display sleep nor normal idle system sleep is disabled.
            options = (0x00FFFFFF & ~(1 << 20)) | 0xFF00000000
            self.token = begin(self.info, selector(b'beginActivityWithOptions:reason:'), options, reason)
            if self.token:
                send(self.token, selector(b'retain'))
        finally:
            release(pool, selector(b'drain'))
        return self

    def __exit__(self, *args):
        if not self.token:
            return
        objc, send, _, _, end, release = self.api
        selector = objc.sel_registerName
        pool = send(objc.objc_getClass(b'NSAutoreleasePool'), selector(b'new'))
        try:
            end(self.info, selector(b'endActivity:'), self.token)
            release(self.token, selector(b'release'))
            self.token = None
        finally:
            release(pool, selector(b'drain'))
