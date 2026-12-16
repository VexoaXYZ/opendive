<p align="center"><img src="assets/icon/opendive-icon-256.png" width="128" alt="OpenDive icon: a cream bird diving, on charcoal"></p>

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

You need an Apple Silicon Mac and Python 3.11 or newer.

```bash
git clone https://github.com/sahilmahendrakar/opendive && cd opendive
uv venv --python 3.12 && uv pip install -r requirements.txt
.venv/bin/python -m opendive
```

> **The Kinglet weights are not public yet.** They are coming with our write-up on how we
> post-trained them. Star or watch the repo to hear when they land.

Earlybird and the base models download on first start. macOS will ask for **Microphone**,
**Accessibility** and **Screen Recording** access.

| Key | |
|---|---|
| hold **⌃⌥** | talk while held |
| **⌃⌥ Space** | listen on / off |
| **⌃⌥ T** | type a command instead |
| **Esc Esc** | stop |

## Status

A research preview, tested on an M4 Pro with macOS 26. Works best with Spotify, Finder, Notes,
Calendar, System Settings and the browser. A write-up on how we post-trained Kinglet is coming soon.

## License

MIT
