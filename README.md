<h1 align="center">OpenDive</h1>

<p align="center"><b>Talk to your Mac. It acts while you're still talking.</b><br>
Open source, fully local voice control for macOS.</p>

<p align="center"><img src="assets/demo.gif" width="720" alt="Saying 'open spotify and play kind of blue': Spotify opens at the word 'spotify' and Kind of Blue starts playing"></p>

You say what you want and OpenDive does it on your screen. It doesn't wait for you to finish the
sentence: in *"open Spotify and play Kind of Blue"*, Spotify is already opening when you say
"Spotify". Speech and actions run on your Mac, on two small models we trained for this:
**Earlybird** (speech) and **Kinglet** (computer use).

## Things to say

| Say | What happens |
|---|---|
| *open spotify and play kind of blue* | Spotify opens, finds the album and plays it |
| *turn the volume down* · *mute* | done, no window needed |
| *open my browser and go to gmail* | your default browser, straight to Gmail |
| *write a draft to Sam and type running five minutes late* | a Gmail draft to Sam, never sent without you |
| *open notes and type this is a new note* | the text appears as you say it |
| *open the downloads folder and switch to list view* | Finder, in list view |
| *remember that Sam's email is sam@example.com* | saved on your Mac for next time (addresses are easiest typed: ⌃⌥T) |

Anything final, like sending, deleting or running a command in Terminal, asks you first.

## How it works

```
your voice ──► Earlybird ──► Kinglet ──► your Mac
              words as you     what to do,    clicks, keys and app actions
              speak them       and when       through macOS Accessibility
```

- **[Earlybird](https://huggingface.co/sahilmahendrakar/Earlybird-29M)** is a 29M-parameter
  streaming speech recognizer that writes each word as it's being said
  ([paper](https://arxiv.org/abs/2611.14421)).
- **Kinglet** reads the screen and picks the action. It is two post-trained models: a 23M model
  that decides *when* there is enough to act on, and a 2B model that decides *which* action.
  On 356 commands over screens it never trained on, it got 87% right end to end.

Nothing leaves your Mac. For open-ended tasks you can turn on a hand-off to a stronger online
model; it is off by default.

## Get started

Requires Python 3.11 or newer (3.12 recommended) on **macOS (Apple Silicon)** or **Windows 10/11**.

### macOS

```bash
git clone https://github.com/VexoaXYZ/opendive && cd opendive
uv venv --python 3.12 && uv pip install -r requirements.txt
.venv/bin/python -m opendive
```

Earlybird and the base models download on first start. macOS will ask for **Microphone**,
**Accessibility** and **Screen Recording** access.

| Key (macOS) | |
|---|---|
| hold **⌃⌥** | talk while held |
| **⌃⌥ Space** | listen on / off |
| **⌃⌥ T** | type a command instead |
| **Esc Esc** | stop |

### Windows (10 / 11)

```powershell
git clone https://github.com/VexoaXYZ/opendive
cd opendive
uv venv --python 3.12
# Optional (NVIDIA GPU): install CUDA PyTorch first
uv pip install --python .venv\Scripts\python.exe torch torchvision --index-url https://download.pytorch.org/whl/cu126
uv pip install --python .venv\Scripts\python.exe -r requirements.txt

# Verify UI Automation, apps, screenshots, CUDA, and microphone
.venv\Scripts\python.exe -m fastcu.win.doctor

# Run OpenDive (system tray + floating frosted HUD + Earlybird microphone)
.venv\Scripts\python.exe -m opendive
# Or without a microphone (type commands with Ctrl+Alt+T):
.venv\Scripts\python.exe -m opendive --no-voice
# Or terminal dry-run REPL:
.venv\Scripts\python.exe -m fastcu.live --zeroshot
```

| Key (Windows) | |
|---|---|
| hold **Ctrl+Alt** | talk while held |
| **Ctrl+Alt+Space** | listen on / off |
| **Ctrl+Alt+T** | type a command instead |
| **Ctrl+Alt+,** | open tray menu at cursor |
| **Esc Esc** | stop |

> **The Kinglet weights are not public yet.** They are coming with upstream's write-up on how they
> post-trained them. Until they land, OpenDive automatically falls back to a built-in local
> zero-shot matcher (`--zeroshot`, plus `--semantic` for optional MiniLM embeddings) together with
> Earlybird-29M speech recognition, the app-name fast path, and memory skills so you can run
> voice & typed commands immediately on Windows and macOS. Once Kinglet weights are available,
> place them locally or set `FASTCU_WEIGHTS_REPO` and OpenDive uses CUDA on Windows / MPS on macOS.

## Windows port notes

- **Accessibility & App Control (`fastcu/win/`)**: Uses Windows UI Automation (`IUIAutomation` via
  `comtypes`) mapped to the same neutral AX role tree (`AXButton`, `AXTextField`, `AXWebArea`, etc.)
  that `fastcu.mac.walk`, `fastcu.mac.convert`, and Kinglet expect. Scans Start Menu `.lnk`
  shortcuts, Store/UWP packages, Registry App Paths, and built-in Windows apps.
- **Input & System Actions (`fastcu/live/windows.py`)**: Uses Win32 `SendInput` (tagged with
  `SYNTHETIC_MARK` so real user input still takes control back), DPI-aware coordinates, in-memory
  Pillow screenshots, and native Windows system actions (volume, mute, WMI brightness, dark mode,
  media keys, Snipping Tool, Task View, Show Desktop, Settings, Task Manager, Lock Screen, Sleep,
  Recycle Bin, Wi-Fi).
- **Floating HUD & Target Ring (`fastcu/ui/win.py`)**: Native transparent, non-activating floating
  HUD capsule + click-through target ring rendered with `PySide6` (`QWebEngineView`), system tray
  icon, Win32 `RegisterHotKey`, and low-level `WH_KEYBOARD_LL` / `WH_MOUSE_LL` hooks.
- **Speech & ML**: Supports three local ASR backends (`--asr auto|parakeet|whisper|earlybird`):
  - **`parakeet`** (`onnx-asr` `nemo-parakeet-tdt-0.6b-v2`, CUDA default on Windows): ultra-fast NVIDIA FastConformer TDT transducer (~34 ms per decode on RTX 4070 SUPER) with zero silence hallucinations.
  - **`whisper`** (`faster-whisper` `large-v3-turbo`, CUDA `float16`): strong on British & regional English accents with Silero VAD and anti-hallucination filtering (~100 ms per decode on RTX 4070 SUPER).
  - **`earlybird`** (`sahilmahendrakar/Earlybird-29M`): lightweight 29M CPU streaming recognizer (~12 ms per 80 ms step).

## Status

A research preview, tested on an M4 Pro with macOS 26. Works best with Spotify, Finder, Notes,
Calendar, System Settings and the browser. A write-up on how we post-trained Kinglet is coming soon.

## License

MIT
