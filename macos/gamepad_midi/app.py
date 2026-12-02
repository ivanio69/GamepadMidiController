import json
import sys
import time
from dataclasses import asdict
from pathlib import Path
from .engine import Engine, Mapping, BUTTONS, AXES, LABELS, defaults, parse_profile, save_profile
from .midi import MIDI
from .controller import Controllers

class Application:
    def __init__(self, resources, settings):
        from .cocoa import Window
        self.settings=Path(settings); self.error=''; self.notice=''; self.last_ui=0; self.last_midi_scan=0
        self.test_until=0; self.selected_filter='all'; self.destinations=[]; self.revision=0
        self.midi=MIDI()
        self.engine=Engine(self.midi.send)
        try:
            if self.settings.exists():
                maps,dz=parse_profile(json.loads(self.settings.read_text()))
                self.engine.mappings=maps; self.engine.deadzone=dz
        except Exception as e: self.error=f'Could not load saved profile: {e}'
        self.controllers=Controllers(resources/'libSDL3.0.dylib',self.engine.input,self.engine.reset)
        self.ensure_raw_mappings()
        self.window=Window(resources/'ui.html',self.action,self.tick,self.close)

    def ensure_raw_mappings(self):
        for i,key in enumerate(self.controllers.supported):
            if key not in self.engine.mappings:
                self.engine.mappings[key]=Mapping('cc' if key.startswith('axis') else 'note',1,(20+i)%128)
                self.revision+=1

    def persist(self):
        save_profile(self.settings,{k:v for k,v in self.engine.mappings.items() if k!='test_note'},self.engine.deadzone)
        self.notice='Profile saved automatically'
        self.revision+=1

    def action(self,data):
        try:
            if not isinstance(data,dict): raise ValueError('Invalid command')
            command=data.get('command')
            self.error=''
            if command=='ready': self.window.ready=True; self.last_ui=0
            elif command=='clientError':self.error=data.get('message','Interface error')
            elif command=='panic': self.engine.reset(); self.notice='All notes released'
            elif command=='enabled':
                self.engine.reset(); self.engine.enabled=bool(data['value'])
                self.notice='MIDI output on' if self.engine.enabled else 'MIDI output paused'
            elif command=='device':
                self.controllers.select(int(data['id'])); self.ensure_raw_mappings(); self.revision+=1
            elif command=='destination':
                ident=int(data['id'])
                if ident not in [d['id'] for d in self.midi.destinations()]: raise ValueError('MIDI destination disconnected')
                self.engine.reset(); self.midi.destination=ident; self.engine.sent_values.clear(); self.notice='MIDI destination changed'
            elif command=='mapping':
                key=data['key']
                if key not in self.engine.mappings: raise ValueError('Unknown controller input')
                self.engine.set_mapping(key,Mapping.parse(data['mapping'])); self.persist()
            elif command=='deadzone':
                maps,dz=parse_profile({'version':1,'deadzone':data['value'],'mappings':{}})
                self.engine.reset(); self.engine.deadzone=dz; self.persist()
            elif command=='preset':
                self.engine.replace_profile(defaults(data['name']),self.engine.deadzone)
                self.ensure_raw_mappings(); self.persist(); self.notice='Preset applied and saved'
            elif command in ('import','export'):
                self.engine.reset()
                path=self.window.choose_file(command=='export')
                if path:
                    if command=='export': save_profile(path,self.engine.mappings,self.engine.deadzone)
                    else:
                        if path.stat().st_size>262144: raise ValueError('Profile is too large')
                        maps,dz=parse_profile(json.loads(path.read_text()))
                        self.engine.replace_profile(maps,dz); self.ensure_raw_mappings(); self.persist()
                    self.notice='Profile exported' if command=='export' else 'Profile imported and saved'
            elif command=='test':
                self.engine.input('test_note',0)
                self.engine.mappings['test_note']=Mapping('note',1,60,100)
                self.engine.input('test_note',1); self.test_until=time.monotonic()+0.3
                self.notice='Sent C4 on MIDI channel 1'
            elif command=='simulate':
                # Onscreen audition uses exactly the same routing as the physical input.
                key=data['key']
                if key not in self.engine.mappings or key not in dict(BUTTONS): raise ValueError('Unknown button')
                self.engine.input(key,1 if data['down'] else 0)
            self.last_ui=0
        except Exception as e:
            self.error=str(e); self.last_ui=0

    def tick(self):
        try:
            self.controllers.poll(); self.ensure_raw_mappings()
            now=time.monotonic()
            if self.test_until and now>=self.test_until:
                self.engine.input('test_note',0); self.engine.mappings.pop('test_note',None); self.test_until=0
            if now-self.last_midi_scan>2:
                self.destinations=self.midi.destinations(); self.last_midi_scan=now
                if self.midi.destination and self.midi.destination not in [d['id'] for d in self.destinations]:
                    # Route is gone; release active ownership before accepting further input.
                    self.engine.reset(); self.midi.destination=0
                    self.error='MIDI destination disconnected. Switched to the virtual port.'
            if now-self.last_ui<1/24 or not self.window.ready: return
            self.last_ui=now
            keys=list(LABELS)+[k for k in self.controllers.supported if k not in LABELS]
            self.window.update({'devices':list(self.controllers.devices.values()),'selected':self.controllers.selected,
                'supported':self.controllers.supported,'destinations':self.destinations,'destination':self.midi.destination,
                'enabled':self.engine.enabled,'values':self.engine.values,'deadzone':self.engine.deadzone,
                'mappings':{k:asdict(self.engine.mappings[k]) for k in keys},'labels':{k:LABELS.get(k,k) for k in keys},
                'events':list(self.engine.events)[:16],'count':self.engine.message_count,
                'error':self.error or self.midi.error,'notice':self.notice,'revision':self.revision})
        except Exception as e:
            import traceback
            traceback.print_exc()
            self.error=str(e)

    def close(self):
        self.controllers.close(); self.midi.close()

def main():
    resources=Path(__file__).resolve().parent.parent
    settings=Path.home()/'Library/Application Support/Gamepad MIDI/profile.json'
    if '--settings' in sys.argv: settings=Path(sys.argv[sys.argv.index('--settings')+1])
    app=Application(resources,settings)
    app.window.run()

if __name__=='__main__': main()
