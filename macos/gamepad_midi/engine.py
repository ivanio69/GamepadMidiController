"""Platform independent MIDI routing. Values at the boundary are normalized to 0..1."""
from collections import Counter, deque
from dataclasses import dataclass, asdict
import json
import math
from pathlib import Path

BUTTONS = [
    ('a', 'A / Cross'), ('b', 'B / Circle'), ('x', 'X / Square'), ('y', 'Y / Triangle'),
    ('back', 'Back / Share'), ('guide', 'Guide / PS / Home'), ('start', 'Start / Options'),
    ('l3', 'L3 · left stick'), ('r3', 'R3 · right stick'),
    ('lb', 'LB / L1'), ('rb', 'RB / R1'),
    ('up', 'D-pad ↑'), ('down', 'D-pad ↓'), ('left', 'D-pad ←'), ('right', 'D-pad →'),
    ('misc1', 'Share / Capture / Mic'), ('rp1', 'Right paddle 1'), ('lp1', 'Left paddle 1'),
    ('rp2', 'Right paddle 2'), ('lp2', 'Left paddle 2'), ('touch', 'Touchpad click'),
    ('misc2', 'Extra 2'), ('misc3', 'Extra 3'), ('misc4', 'Extra 4'), ('misc5', 'Extra 5'), ('misc6', 'Extra 6'),
]
AXES = [('lx', 'Left stick · X'), ('ly', 'Left stick · Y'), ('rx', 'Right stick · X'),
        ('ry', 'Right stick · Y'), ('lt', 'LT / L2'), ('rt', 'RT / R2'),
        ('touchx', 'Touchpad · X'), ('touchy', 'Touchpad · Y'), ('touchpressure', 'Touchpad · pressure')]
LABELS = dict(BUTTONS + AXES)

@dataclass(frozen=True)
class Mapping:
    kind: str = 'note'
    channel: int = 1
    number: int = 60
    velocity: int = 100
    invert: bool = False

    @classmethod
    def parse(cls, data):
        if not isinstance(data, dict):
            raise ValueError('A mapping must be an object')
        kind = data.get('kind', 'note')
        if kind not in ('note', 'cc', 'pitch', 'off'):
            raise ValueError('Unknown MIDI action')
        def integer(key, default, low, high):
            n = data.get(key, default)
            if isinstance(n, bool) or not isinstance(n, int) or not low <= n <= high:
                raise ValueError(f'{key} must be {low}–{high}')
            return n
        invert = data.get('invert', False)
        if not isinstance(invert, bool):
            raise ValueError('invert must be true or false')
        return cls(kind, integer('channel', 1, 1, 16), integer('number', 60, 0, 127),
                   integer('velocity', 100, 1, 127), invert)

def defaults(preset='drums'):
    if preset not in ('drums', 'melody'):
        raise ValueError('Unknown preset')
    drum_notes = [36, 42, 38, 46, 49, 51, 57, 39, 37, 45, 47, 60, 62, 64, 65]
    result = {}
    for i, (key, _) in enumerate(BUTTONS):
        number = (drum_notes[i] if i < len(drum_notes) else 66 + i - 15) if preset == 'drums' else 60 + i
        result[key] = Mapping('note', 1, number)
    for i, (key, _) in enumerate(AXES):
        result[key] = Mapping('cc', 2, [16, 17, 18, 19, 70, 69, 20, 21, 22][i])
    return result

def profile_document(mappings, deadzone):
    return {'version': 1, 'deadzone': deadzone, 'mappings': {k: asdict(v) for k, v in mappings.items()}}

def parse_profile(data):
    if not isinstance(data, dict) or data.get('version') != 1:
        raise ValueError('Unsupported profile version')
    dz = data.get('deadzone', 0.12)
    if isinstance(dz, bool) or not isinstance(dz, (int, float)) or not math.isfinite(dz) or not 0 <= dz <= 0.5:
        raise ValueError('Dead zone must be 0–0.5')
    raw = data.get('mappings')
    if not isinstance(raw, dict) or len(raw) > 1024:
        raise ValueError('Invalid mappings')
    result = defaults()
    for key, value in raw.items():
        if not isinstance(key, str) or not key or len(key) > 100:
            raise ValueError('Invalid input identifier')
        result[key] = Mapping.parse(value)
    return result, float(dz)

def save_profile(path, mappings, deadzone):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix('.tmp')
    temp.write_text(json.dumps(profile_document(mappings, deadzone), indent=2), encoding='utf-8')
    temp.replace(path)

class Engine:
    def __init__(self, send):
        self.send = send
        self.mappings = defaults()
        self.deadzone = 0.12
        self.enabled = True
        self.values = {}
        self.held = {}  # input -> exact (channel, note) at note-on
        self.note_owners = Counter()
        self.sent_values = {}
        self.events = deque(maxlen=60)
        self.sequence = 0
        self.message_count = 0

    def emit(self, message, source=''):
        self.send(message)
        self.message_count += 1
        self.sequence += 1
        self.events.appendleft({'id': self.sequence, 'source': LABELS.get(source, source),
                                'bytes': ' '.join(f'{v:02X}' for v in message)})

    def release(self, key):
        note = self.held.pop(key, None)
        if note is not None:
            self.note_owners[note] -= 1
            if self.note_owners[note] <= 0:
                del self.note_owners[note]
                self.emit([0x80 | (note[0]-1), note[1], 0], key)

    def reset(self):
        # Release exact active notes before resetting pedals and pitch on every channel.
        for channel, note in list(self.note_owners):
            self.emit([0x80 | (channel-1), note, 0], 'All notes off')
        self.held.clear()
        self.note_owners.clear()
        for ch in range(16):
            for cc in (64, 120, 123):
                self.emit([0xB0 | ch, cc, 0], 'Panic')
            self.emit([0xE0 | ch, 0, 64], 'Panic')
        self.sent_values.clear()
        self.values.clear()

    def replace_profile(self, mappings, deadzone):
        self.reset()
        self.mappings = dict(mappings)
        self.deadzone = deadzone

    def set_mapping(self, key, mapping):
        # Changing a live CC/pedal assignment also resets its previous destination.
        self.reset()
        self.mappings[key] = mapping

    def input(self, key, value, bipolar=False):
        if not isinstance(value, (float, int)) or not math.isfinite(value):
            return
        value = max(-1.0 if bipolar else 0.0, min(1.0, float(value)))
        self.values[key] = value
        mapping = self.mappings.get(key)
        if not mapping or mapping.kind == 'off' or not self.enabled:
            return
        if bipolar:
            value = 0.0 if abs(value) <= self.deadzone else math.copysign((abs(value)-self.deadzone)/(1-self.deadzone), value)
            value = (value+1)/2
        if mapping.invert:
            value = 1-value
        channel = mapping.channel-1
        if mapping.kind == 'note':
            pressed = abs(value*2-1) > 0.5 if bipolar else value > 0.5
            if not pressed:
                self.release(key)
            elif key not in self.held:
                note = (mapping.channel, mapping.number)
                self.held[key] = note
                if self.note_owners[note] == 0:
                    self.emit([0x90 | channel, mapping.number, mapping.velocity], key)
                self.note_owners[note] += 1
        else:
            scaled = round(value * (16383 if mapping.kind == 'pitch' else 127))
            if self.sent_values.get(key) == scaled:
                return
            self.sent_values[key] = scaled
            if mapping.kind == 'cc':
                self.emit([0xB0 | channel, mapping.number, scaled], key)
            else:
                self.emit([0xE0 | channel, scaled & 127, scaled >> 7], key)
