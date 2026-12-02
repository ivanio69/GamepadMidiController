# Gamepad MIDI — macOS edition

A standalone macOS application based on [romandykyi/GamepadMidiController](https://github.com/romandykyi/GamepadMidiController), retaining the original GPL-3.0 source and attribution. This edition adds an AppKit/WebKit interface, an SDL3 controller adapter and a native CoreMIDI backend. The original C++ command-line implementation remains in `GamepadMidiController/`.

## Install and play

The supplied app targets **Apple Silicon (M1/M2/M3/M4 and newer), macOS 26 or later**. No Python, Homebrew, Xcode, MIDI driver, IAC configuration or Internet connection is required to run it. The app forwards MIDI; it does not contain a synthesizer.

1. Unzip `Gamepad-MIDI-macOS-Apple-Silicon.zip` and move **Gamepad MIDI.app** to Applications.
2. Connect your controller over USB or pair it in macOS Bluetooth settings.
3. Open the app and choose the controller. Inputs reported by the controller are marked **Available**.
4. Leave MIDI output on **Gamepad MIDI · virtual port**, then select **Gamepad MIDI** as a MIDI input in your DAW. Arm a software instrument track. Alternatively choose an existing MIDI destination directly in the app.
5. Press **Send test note** to send MIDI note 60 on channel 1, with automatic note-off after 300 ms.

The packaged Python/SDL binaries require macOS 26; the packager derives the minimum OS from the embedded Mach-O deployment targets. The build is locally ad-hoc signed. It has not been signed with an Apple Developer ID or notarized. Intel builds are not included.

## Controls

- 26 standardized button positions: face buttons, D-pad, bumpers, stick clicks, Start/Options, Back/Share, Guide/Home, Share/Capture/Mic, paddles, touchpad click and extra buttons.
- Both stick X/Y axes and both analog triggers.
- First touchpad/finger X/Y and pressure, when available.
- Unknown joystick devices use raw button, axis and hat inputs, so they remain configurable without an SDL gamepad mapping.
- Per-input Note, Control Change, Pitch Bend or Disabled action; MIDI channel 1–16, note/CC 0–127, velocity and inversion.
- Stick dead zone, live input diagram, input meters, MIDI event monitor, Drum kit and Chromatic notes presets.
- Auto-saved settings, JSON import/export, background input and hot-plug reconnection.
- All notes off resets sustain, sound, held notes and pitch on every MIDI channel. Disconnecting, changing destination, pausing and editing mappings also release active notes.

The physical device and macOS determine which inputs can be read. System shortcuts can reserve Guide/Home. Paddles that firmware duplicates as another button cannot be distinguished. The diagram is a generic position reference; the mapping list includes PlayStation labels. Motion sensors, touchpad gestures, audio and vibration are outside this version.

Default face-button notes match upstream: A/Cross 36, B/Circle 42, X/Square 38, Y/Triangle 46, on channel 1. Triggers retain upstream CC 70 and 69 on channel 2. Sticks default to continuous CC 16–19 in this edition, rather than upstream's fixed direction-to-note scheme. Select Note or Pitch Bend per axis to change their behavior.

Settings: `~/Library/Application Support/Gamepad MIDI/profile.json`. A single editable profile is shared between controllers. Export profiles to keep separate setups.

## Development and packaging

The runtime code uses Python's standard library and typed `ctypes` calls to system AppKit, WebKit and CoreMIDI, plus SDL3. It does not expose a server or load remote UI content.

For source development on an Apple Silicon Mac with a framework build of Python 3.14 and SDL3:

```sh
brew install python@3.14 sdl3
ln -sf /opt/homebrew/opt/sdl3/lib/libSDL3.0.dylib macos/libSDL3.0.dylib
/opt/homebrew/bin/python3.14 macos/main.py
```

Run the relevant checks:

```sh
PYTHONPATH=macos /opt/homebrew/bin/python3.14 -m unittest discover -s macos/tests -v
```

The two SDL adapter tests attach a process-local virtual controller and validate the actual SDL polling/event code for every standardized button, axes and disconnect. They skip if SDL3 is unavailable. You can set `SDL3_LIBRARY` to its absolute path.

Build an autonomous application and ZIP:

```sh
/opt/homebrew/bin/python3.14 macos/scripts/build.py --output /tmp/gamepad-midi-release
```

`build.py` packages a private framework Python runtime and SDL, rewrites Homebrew Mach-O load commands to relative paths, signs embedded binaries, verifies the complete bundle and produces the archive. Signing occurs in a temporary directory to avoid file-provider FinderInfo attributes. The output ZIP preserves the signed bundle. Required third-party license notices are included inside Resources. The private runtime intentionally omits unused binary extensions.

Tested locally: 13 routing/SDL regression tests, standalone runtime relocation, bundle signature verification, UI startup, PS4 Controller discovery (25 reported inputs), CoreMIDI test note on/off and profile editing/saving. Every physical button has not been manually pressed during validation. No Intel or older macOS machine was available for testing.
