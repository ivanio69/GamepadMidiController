import json
from pathlib import Path
import tempfile
import unittest
from gamepad_midi.engine import Engine, Mapping, BUTTONS, AXES, defaults, parse_profile, profile_document, save_profile

class RoutingTests(unittest.TestCase):
    def setUp(self):
        self.messages=[]
        self.engine=Engine(self.messages.append)

    def test_every_button_sends_balanced_note_on_off(self):
        for key,_ in BUTTONS:
            with self.subTest(key=key):
                self.messages.clear()
                self.engine.input(key,1);self.engine.input(key,1);self.engine.input(key,0)
                self.assertEqual(len(self.messages),2)
                self.assertEqual(self.messages[0][0],0x90)
                self.assertEqual(self.messages[1],[0x80,self.messages[0][1],0])

    def test_shared_note_released_after_last_owner(self):
        self.engine.mappings['b']=self.engine.mappings['a']
        for key,value in [('a',1),('b',1),('a',0)]:self.engine.input(key,value)
        self.assertEqual(len(self.messages),1)
        self.engine.input('b',0)
        self.assertEqual(len(self.messages),2)
        self.assertFalse(self.engine.held)

    def test_remapping_releases_original_channel_and_pitch(self):
        self.engine.mappings['a']=Mapping('note',16,127)
        self.engine.input('a',1)
        self.engine.set_mapping('a',Mapping('note',2,45))
        self.assertIn([0x8f,127,0],self.messages)
        self.assertFalse(self.engine.held)

    def test_all_axes_reach_full_cc_range(self):
        for key,_ in AXES:
            with self.subTest(key=key):
                self.messages.clear()
                self.engine.input(key,0);self.engine.input(key,1)
                self.assertEqual(self.messages[-2][-1],0)
                self.assertEqual(self.messages[-1][-1],127)

    def test_stick_deadzone_and_deduplication(self):
        self.engine.input('lx',.05,True);self.engine.input('lx',-.02,True)
        self.assertEqual(len(self.messages),1)
        self.assertEqual(self.messages[0][-1],64)
        self.engine.input('lx',-1,True);self.engine.input('lx',1,True)
        self.assertEqual([m[-1] for m in self.messages],[64,0,127])

    def test_cc_button_releases_to_zero(self):
        self.engine.mappings['lb']=Mapping('cc',4,64)
        self.engine.input('lb',1);self.engine.input('lb',0)
        self.assertEqual(self.messages,[[0xb3,64,127],[0xb3,64,0]])

    def test_pitch_bend_exact_endpoints_and_center(self):
        self.engine.mappings['lx']=Mapping('pitch',16)
        for value in [-1,0,1]: self.engine.input('lx',value,True)
        self.assertEqual(self.messages,[[0xef,0,0],[0xef,0,64],[0xef,127,127]])

    def test_pause_and_reset_release_sustain(self):
        self.engine.input('a',1);self.engine.reset();self.engine.enabled=False
        before=len(self.messages);self.engine.input('a',1)
        self.assertEqual(before,len(self.messages))
        self.assertIn([0xb0,64,0],self.messages)
        self.assertFalse(self.engine.note_owners)

    def test_invalid_nonfinite_input_ignored(self):
        for value in (float('nan'),float('inf')): self.engine.input('a',value)
        self.assertEqual(self.messages,[])

    def test_profile_roundtrip_and_atomic_save(self):
        document=profile_document(defaults('melody'),.2)
        mappings,dz=parse_profile(json.loads(json.dumps(document)))
        self.assertEqual(mappings,defaults('melody'));self.assertEqual(dz,.2)
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'profile.json';save_profile(path,mappings,dz)
            self.assertEqual(json.loads(path.read_text()),document)
            self.assertFalse(path.with_suffix('.tmp').exists())

    def test_invalid_profile_cannot_change_active_mapping(self):
        for field,value in [('channel',17),('number',128),('velocity',0),('kind','sysex'),('invert',1)]:
            with self.subTest(field=field):
                data=profile_document(defaults(),.12);data['mappings']['a'][field]=value
                with self.assertRaises(ValueError):parse_profile(data)
        for dz in [float('nan'),float('inf'),-.1,.6,True]:
            with self.assertRaises(ValueError):parse_profile({'version':1,'deadzone':dz,'mappings':{}})

if __name__=='__main__':unittest.main()
