"""CoreMIDI virtual source and physical/virtual destination output, no IAC setup."""
import ctypes as C

class MIDI:
    def __init__(self):
        self.lib = C.CDLL('/System/Library/Frameworks/CoreMIDI.framework/CoreMIDI')
        self.cf = C.CDLL('/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation')
        self.cf.CFStringCreateWithCString.argtypes = [C.c_void_p, C.c_char_p, C.c_uint32]
        self.cf.CFStringCreateWithCString.restype = C.c_void_p
        self.cf.CFStringGetCString.argtypes = [C.c_void_p, C.c_char_p, C.c_long, C.c_uint32]
        self.cf.CFStringGetCString.restype = C.c_bool
        self.cf.CFRelease.argtypes = [C.c_void_p]
        signatures = {
            'MIDIClientCreate': ([C.c_void_p, C.c_void_p, C.c_void_p, C.POINTER(C.c_uint32)], C.c_int32),
            'MIDISourceCreate': ([C.c_uint32, C.c_void_p, C.POINTER(C.c_uint32)], C.c_int32),
            'MIDIOutputPortCreate': ([C.c_uint32, C.c_void_p, C.POINTER(C.c_uint32)], C.c_int32),
            'MIDIGetNumberOfDestinations': ([], C.c_ulong),
            'MIDIGetDestination': ([C.c_ulong], C.c_uint32),
            'MIDIObjectGetStringProperty': ([C.c_uint32, C.c_void_p, C.POINTER(C.c_void_p)], C.c_int32),
            'MIDIPacketListInit': ([C.c_void_p], C.c_void_p),
            'MIDIPacketListAdd': ([C.c_void_p, C.c_ulong, C.c_void_p, C.c_uint64, C.c_ulong, C.c_void_p], C.c_void_p),
            'MIDIReceived': ([C.c_uint32, C.c_void_p], C.c_int32),
            'MIDISend': ([C.c_uint32, C.c_uint32, C.c_void_p], C.c_int32),
            'MIDIClientDispose': ([C.c_uint32], C.c_int32),
        }
        for name, (args, ret) in signatures.items():
            fn = getattr(self.lib, name); fn.argtypes = args; fn.restype = ret
        self.client = C.c_uint32(); self.source = C.c_uint32(); self.port = C.c_uint32()
        self.destination = 0
        self.error = ''
        self.check(self.lib.MIDIClientCreate(self.string('Gamepad MIDI'), None, None, C.byref(self.client)))
        try:
            self.check(self.lib.MIDISourceCreate(self.client, self.string('Gamepad MIDI'), C.byref(self.source)))
            self.check(self.lib.MIDIOutputPortCreate(self.client, self.string('Gamepad MIDI Output'), C.byref(self.port)))
        except Exception:
            self.close()
            raise

    def string(self, value):
        # CF strings used here are tiny and retained for the client lifetime.
        if not hasattr(self, '_strings'): self._strings = []
        ptr = self.cf.CFStringCreateWithCString(None, value.encode(), 0x08000100)
        self._strings.append(ptr)
        return ptr

    @staticmethod
    def check(status):
        if status: raise RuntimeError(f'CoreMIDI error {status}')

    def destinations(self):
        result = [{'id': 0, 'name': 'Gamepad MIDI · virtual port'}]
        property_name = C.c_void_p.in_dll(self.lib, 'kMIDIPropertyDisplayName').value
        for i in range(self.lib.MIDIGetNumberOfDestinations()):
            endpoint = self.lib.MIDIGetDestination(i)
            name = C.c_void_p()
            status = self.lib.MIDIObjectGetStringProperty(endpoint, property_name, C.byref(name))
            label = f'MIDI destination {endpoint}'
            if not status and name:
                buffer = C.create_string_buffer(1024)
                if self.cf.CFStringGetCString(name, buffer, len(buffer), 0x08000100):
                    label = buffer.value.decode('utf-8', 'replace')
                self.cf.CFRelease(name)
            result.append({'id': endpoint, 'name': label})
        return result

    def send(self, data):
        if not self.client.value: return
        packet_list = C.create_string_buffer(1024)
        current = self.lib.MIDIPacketListInit(packet_list)
        payload = (C.c_ubyte * len(data))(*data)
        if not self.lib.MIDIPacketListAdd(packet_list, len(packet_list), current, 0, len(data), payload):
            raise RuntimeError('Cannot construct MIDI packet')
        status = (self.lib.MIDISend(self.port, self.destination, packet_list) if self.destination
                  else self.lib.MIDIReceived(self.source, packet_list))
        self.error = f'CoreMIDI error {status}' if status else ''

    def close(self):
        if self.client.value:
            self.lib.MIDIClientDispose(self.client)
            self.client.value = 0
        for ptr in getattr(self, '_strings', []): self.cf.CFRelease(ptr)
        self._strings = []
