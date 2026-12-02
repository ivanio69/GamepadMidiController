"""Exercise the real SDL device/event adapter using SDL's virtual HID device."""
import ctypes as C
import os
import unittest
from gamepad_midi.controller import Controllers
from gamepad_midi.engine import BUTTONS, Engine

class VirtualDesc(C.Structure):
    _fields_=[('version',C.c_uint32),('type',C.c_uint16),('padding',C.c_uint16),
              ('vendor_id',C.c_uint16),('product_id',C.c_uint16),('naxes',C.c_uint16),
              ('nbuttons',C.c_uint16),('nballs',C.c_uint16),('nhats',C.c_uint16),
              ('ntouchpads',C.c_uint16),('nsensors',C.c_uint16),('padding2',C.c_uint16*2),
              ('button_mask',C.c_uint32),('axis_mask',C.c_uint32),('name',C.c_char_p),
              ('pointers',C.c_void_p*12)]

@unittest.skipUnless(os.path.exists(os.environ.get('SDL3_LIBRARY','/opt/homebrew/lib/libSDL3.dylib')),'SDL3 not installed')
class SDLIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.messages=[];self.engine=Engine(self.messages.append)
        self.pad=Controllers(os.environ.get('SDL3_LIBRARY','/opt/homebrew/lib/libSDL3.dylib'),self.engine.input,self.engine.reset)
        self.s=self.pad.s
        for name,args,ret in [
            ('SDL_AttachVirtualJoystick',[C.POINTER(VirtualDesc)],C.c_uint32),
            ('SDL_DetachVirtualJoystick',[C.c_uint32],C.c_bool),
            ('SDL_SetJoystickVirtualButton',[C.c_void_p,C.c_int,C.c_bool],C.c_bool),
            ('SDL_SetJoystickVirtualAxis',[C.c_void_p,C.c_int,C.c_int16],C.c_bool),
            ('SDL_GetGamepadJoystick',[C.c_void_p],C.c_void_p)]:
            f=getattr(self.s,name);f.argtypes=args;f.restype=ret
        self.desc=VirtualDesc();self.desc.version=C.sizeof(VirtualDesc);self.desc.type=1
        self.desc.nbuttons=len(BUTTONS);self.desc.naxes=6
        self.desc.button_mask=(1<<len(BUTTONS))-1;self.desc.axis_mask=63;self.desc.name=b'Gamepad MIDI regression test'
        self.ident=self.s.SDL_AttachVirtualJoystick(C.byref(self.desc))
        self.assertNotEqual(self.ident,0,self.pad.error())
        self.pad.scan();self.pad.select(self.ident)
        self.joystick=self.s.SDL_GetGamepadJoystick(self.pad.handle)
        self.pad.poll();self.messages.clear()

    def tearDown(self):
        self.s.SDL_DetachVirtualJoystick(self.ident);self.pad.close()

    def test_all_standardized_buttons_pass_through_real_sdl(self):
        self.assertTrue(self.pad.gamepad)
        for i,(key,_) in enumerate(BUTTONS):
            with self.subTest(key=key):
                self.assertIn(key,self.pad.supported)
                self.messages.clear()
                self.assertTrue(self.s.SDL_SetJoystickVirtualButton(self.joystick,i,True))
                self.pad.poll()
                self.assertTrue(self.s.SDL_SetJoystickVirtualButton(self.joystick,i,False))
                self.pad.poll()
                notes=[m for m in self.messages if m[0]&0xf0 in (0x80,0x90)]
                self.assertEqual(notes,[[0x90,self.engine.mappings[key].number,100],[0x80,self.engine.mappings[key].number,0]])

    def test_axes_and_disconnect_release(self):
        for i,key in enumerate(('lx','ly','rx','ry','lt','rt')):
            self.messages.clear()
            self.s.SDL_SetJoystickVirtualAxis(self.joystick,i,-32768);self.pad.poll()
            self.s.SDL_SetJoystickVirtualAxis(self.joystick,i,32767);self.pad.poll()
            self.assertTrue(any(m[0]==0xb1 and m[1]==self.engine.mappings[key].number and m[2]==127 for m in self.messages),key)
        self.s.SDL_SetJoystickVirtualButton(self.joystick,0,True);self.pad.poll()
        self.assertIn('a',self.engine.held)
        self.s.SDL_DetachVirtualJoystick(self.ident);self.pad.poll();self.pad.scan()
        self.assertFalse(self.engine.held)

if __name__=='__main__':unittest.main()
