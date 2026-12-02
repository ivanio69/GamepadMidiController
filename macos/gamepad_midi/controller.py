"""SDL3 standardized gamepads plus raw joystick fallback for unknown USB devices."""
import ctypes as C
import os
import time
from .engine import BUTTONS, AXES

class Controllers:
    def __init__(self, library, on_input, on_disconnect):
        self.s = C.CDLL(str(library))
        self.on_input = on_input
        self.on_disconnect = on_disconnect
        self.devices = {}; self.selected = None; self.handle = None; self.gamepad = False
        self.previous = {}; self.supported = []; self.last_scan = 0
        specs = {
            'SDL_SetHint': ([C.c_char_p, C.c_char_p], C.c_bool),
            'SDL_Init': ([C.c_uint32], C.c_bool),
            'SDL_GetError': ([], C.c_char_p),
            'SDL_PollEvent': ([C.c_void_p], C.c_bool),
            'SDL_GetJoysticks': ([C.POINTER(C.c_int)], C.POINTER(C.c_uint32)),
            'SDL_free': ([C.c_void_p], None),
            'SDL_IsGamepad': ([C.c_uint32], C.c_bool),
            'SDL_GetJoystickNameForID': ([C.c_uint32], C.c_char_p),
            'SDL_OpenGamepad': ([C.c_uint32], C.c_void_p),
            'SDL_OpenJoystick': ([C.c_uint32], C.c_void_p),
            'SDL_CloseGamepad': ([C.c_void_p], None),
            'SDL_CloseJoystick': ([C.c_void_p], None),
            'SDL_GetGamepadButton': ([C.c_void_p, C.c_int], C.c_bool),
            'SDL_GamepadHasButton': ([C.c_void_p, C.c_int], C.c_bool),
            'SDL_GamepadHasAxis': ([C.c_void_p, C.c_int], C.c_bool),
            'SDL_GetGamepadAxis': ([C.c_void_p, C.c_int], C.c_int16),
            'SDL_GetNumGamepadTouchpads': ([C.c_void_p], C.c_int),
            'SDL_GetGamepadTouchpadFinger': ([C.c_void_p, C.c_int, C.c_int, C.POINTER(C.c_bool), C.POINTER(C.c_float), C.POINTER(C.c_float), C.POINTER(C.c_float)], C.c_bool),
            'SDL_GetNumJoystickButtons': ([C.c_void_p], C.c_int),
            'SDL_GetNumJoystickAxes': ([C.c_void_p], C.c_int),
            'SDL_GetNumJoystickHats': ([C.c_void_p], C.c_int),
            'SDL_GetJoystickButton': ([C.c_void_p, C.c_int], C.c_bool),
            'SDL_GetJoystickAxis': ([C.c_void_p, C.c_int], C.c_int16),
            'SDL_GetJoystickHat': ([C.c_void_p, C.c_int], C.c_uint8),
            'SDL_Quit': ([], None),
        }
        for name, (args, ret) in specs.items():
            fn = getattr(self.s, name); fn.argtypes = args; fn.restype = ret
        self.s.SDL_SetHint(b'SDL_JOYSTICK_ALLOW_BACKGROUND_EVENTS', b'1')
        self.s.SDL_SetHint(b'SDL_JOYSTICK_HIDAPI_PS5', b'1')
        self.s.SDL_SetHint(b'SDL_JOYSTICK_HIDAPI_PS4', b'1')
        if not self.s.SDL_Init(0x00002000 | 0x00000200):
            raise RuntimeError(self.error())
        self.scan()

    def error(self):
        return (self.s.SDL_GetError() or b'Controller error').decode('utf-8', 'replace')

    def scan(self):
        count = C.c_int()
        ids = self.s.SDL_GetJoysticks(C.byref(count))
        devices = {}
        try:
            for i in range(count.value):
                ident = int(ids[i])
                devices[ident] = {'id': ident, 'name': (self.s.SDL_GetJoystickNameForID(ident) or b'USB controller').decode('utf-8', 'replace'),
                                  'standard': bool(self.s.SDL_IsGamepad(ident))}
        finally:
            if ids: self.s.SDL_free(ids)
        self.devices = devices
        if self.selected not in devices:
            if self.handle: self.close_device()
            if devices: self.select(next(iter(devices)))
        self.last_scan = time.monotonic()

    def close_device(self):
        self.on_disconnect()
        if self.handle:
            (self.s.SDL_CloseGamepad if self.gamepad else self.s.SDL_CloseJoystick)(self.handle)
        self.handle = None; self.selected = None; self.previous.clear(); self.supported = []

    def select(self, ident):
        if ident not in self.devices: raise ValueError('Controller disconnected')
        if ident == self.selected and self.handle: return
        self.close_device()
        self.gamepad = self.devices[ident]['standard']
        self.handle = (self.s.SDL_OpenGamepad if self.gamepad else self.s.SDL_OpenJoystick)(ident)
        if not self.handle: raise RuntimeError(self.error())
        self.selected = ident
        if self.gamepad:
            self.supported = [key for i, (key, _) in enumerate(BUTTONS) if self.s.SDL_GamepadHasButton(self.handle, i)]
            self.supported += [key for i, (key, _) in enumerate(AXES[:6]) if self.s.SDL_GamepadHasAxis(self.handle, i)]
            if self.s.SDL_GetNumGamepadTouchpads(self.handle) > 0:
                self.supported += ['touchx', 'touchy', 'touchpressure']
        else:
            self.supported = [f'button{i}' for i in range(self.s.SDL_GetNumJoystickButtons(self.handle))]
            self.supported += [f'axis{i}' for i in range(self.s.SDL_GetNumJoystickAxes(self.handle))]
            for h in range(self.s.SDL_GetNumJoystickHats(self.handle)):
                self.supported += [f'hat{h}_{d}' for d in ('up', 'right', 'down', 'left')]

    def update(self, key, value, bipolar=False):
        # Quantization is in Engine. Here retain enough precision for 14-bit pitch.
        if key not in self.previous or self.previous[key] != value:
            self.previous[key] = value
            self.on_input(key, value, bipolar)

    def poll(self):
        event = C.create_string_buffer(256)
        # Drain the queue so button up/down edges survive between UI refreshes.
        while self.s.SDL_PollEvent(event):
            kind = C.c_uint32.from_buffer(event).value
            if kind in (0x651, 0x652):  # SDL_EVENT_GAMEPAD_BUTTON_DOWN / UP
                ident = C.c_uint32.from_buffer(event, 16).value
                button = event[20][0]
                if self.gamepad and ident == self.selected and button < len(BUTTONS):
                    self.update(BUTTONS[button][0], 1.0 if kind == 0x651 else 0.0)
            elif kind in (0x603, 0x604):  # SDL_EVENT_JOYSTICK_BUTTON_DOWN / UP
                ident = C.c_uint32.from_buffer(event, 16).value
                if not self.gamepad and ident == self.selected:
                    self.update(f'button{event[20][0]}', 1.0 if kind == 0x603 else 0.0)
        if time.monotonic() - self.last_scan > 0.75: self.scan()
        if not self.handle: return
        if self.gamepad:
            for i, (key, _) in enumerate(BUTTONS):
                if key in self.supported: self.update(key, float(self.s.SDL_GetGamepadButton(self.handle, i)))
            for i, (key, _) in enumerate(AXES[:6]):
                if key not in self.supported: continue
                raw = self.s.SDL_GetGamepadAxis(self.handle, i)
                self.update(key, max(-1, raw/32767) if i < 4 else max(0, raw/32767), i < 4)
            if 'touchx' in self.supported:
                down = C.c_bool(); x=C.c_float(); y=C.c_float(); pressure=C.c_float()
                if self.s.SDL_GetGamepadTouchpadFinger(self.handle, 0, 0, C.byref(down), C.byref(x), C.byref(y), C.byref(pressure)):
                    if down.value:
                        self.update('touchx', x.value); self.update('touchy', y.value)
                    self.update('touchpressure', pressure.value if down.value else 0)
        else:
            for i in range(self.s.SDL_GetNumJoystickButtons(self.handle)):
                self.update(f'button{i}', float(self.s.SDL_GetJoystickButton(self.handle, i)))
            for i in range(self.s.SDL_GetNumJoystickAxes(self.handle)):
                self.update(f'axis{i}', max(-1, self.s.SDL_GetJoystickAxis(self.handle, i)/32767), True)
            for h in range(self.s.SDL_GetNumJoystickHats(self.handle)):
                hat = self.s.SDL_GetJoystickHat(self.handle, h)
                for bit, direction in zip((1,2,4,8), ('up','right','down','left')):
                    self.update(f'hat{h}_{direction}', float(bool(hat & bit)))

    def close(self):
        self.close_device()
        self.s.SDL_Quit()
