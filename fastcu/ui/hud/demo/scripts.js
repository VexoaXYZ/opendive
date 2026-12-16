// written by scripts/ui_record_demo.py from demo/*.json: do not edit (file:// pages cannot fetch JSON)
window.FASTCU_DEMO_SCRIPTS = [
{
 "v": 1,
 "name": "spotify",
 "short": "Mid-sentence",
 "title": "Acts mid-sentence, on the computer",
 "blurb": "“open spotify and play some music”: Spotify opens at the word “spotify”, while the rest is still being said; the music starts at the end. The capsule only shows the words.",
 "mode": "act",
 "wps": 2.5,
 "lines": [
  "open spotify and play some music"
 ],
 "duration": 6.559,
 "recorded": "fastcu.live.session + WhenbigPolicy + Hands on the simulated Mac, scripted model scores, modelled timing (scripts/ui_record_demo.py)",
 "screen": {
  "size": [
   1440,
   900
  ],
  "note": "simulated desktop (a drawing of the test fixture), not a capture of a real Mac",
  "front": "Finder",
  "apps": {
   "Finder": {
    "frame": [
     150,
     66,
     880,
     540
    ],
    "title": "Downloads",
    "running": true,
    "elements": [
     {
      "label": "Back",
      "frame": [
       330,
       79,
       30,
       28
      ]
     },
     {
      "label": "Share",
      "frame": [
       766,
       79,
       30,
       28
      ]
     },
     {
      "label": "Search",
      "frame": [
       808,
       81,
       206,
       24
      ]
     }
    ]
   },
   "TextEdit": {
    "frame": [
     300,
     84,
     760,
     520
    ],
    "title": "Untitled",
    "running": false,
    "elements": []
   },
   "Terminal": {
    "frame": [
     280,
     110,
     720,
     420
    ],
    "title": "Terminal",
    "running": false,
    "elements": []
   },
   "Spotify": {
    "frame": [
     230,
     60,
     960,
     590
    ],
    "title": "Spotify",
    "running": false,
    "elements": []
   }
  }
 },
 "scripted": "",
 "events": [
  {"v": 1, "type": "hello", "t": 0.0, "mode": "act", "engine": "fastcu", "source": "demo"},
  {"v": 1, "type": "state", "t": 0.0, "state": "idle", "prev": null},
  {"v": 1, "type": "state", "t": 0.6, "state": "listening", "prev": "idle"},
  {"v": 1, "type": "command", "t": 1.1, "phase": "start"},
  {"v": 1, "type": "word", "t": 1.1, "i": 0, "text": "open", "revised": false},
  {"v": 1, "type": "step", "t": 1.46, "step": 0, "app": "Finder", "candidates": 58, "capture_ms": 360.0, "rescreen": false},
  {"v": 1, "type": "word", "t": 1.5, "i": 1, "text": "spotify", "revised": false},
  {"v": 1, "type": "action", "t": 1.503, "id": 1, "candidate": "app:Spotify", "kind": "app", "tier": "look", "label": "Open Spotify", "past": "Opened Spotify", "would": "Would open Spotify", "app": "Spotify", "rect": null, "words": [0, 1], "trigger": 1, "own": true, "end_signal": null, "who": "rule:app", "mode": "act"},
  {"v": 1, "type": "timing", "t": 1.503, "action": 1, "word_to_action_ms": 3.0, "own": true},
  {"v": 1, "type": "state", "t": 1.503, "state": "acting", "prev": "listening"},
  {"v": 1, "type": "result", "t": 2.283, "action": 1, "status": "done", "label": "Opened Spotify", "why": "", "reason": "", "ms": 480.0},
  {"v": 1, "type": "state", "t": 2.283, "state": "listening", "prev": "acting"},
  {"v": 1, "type": "word", "t": 2.583, "i": 2, "text": "and", "revised": false},
  {"v": 1, "type": "step", "t": 2.943, "step": 1, "app": "Spotify", "candidates": 51, "capture_ms": 360.0, "rescreen": false},
  {"v": 1, "type": "word", "t": 2.946, "i": 3, "text": "play", "revised": false},
  {"v": 1, "type": "word", "t": 2.949, "i": 4, "text": "some", "revised": false},
  {"v": 1, "type": "word", "t": 3.1, "i": 5, "text": "music", "revised": false},
  {"v": 1, "type": "state", "t": 3.103, "state": "thinking", "prev": "listening"},
  {"v": 1, "type": "state", "t": 3.369, "state": "listening", "prev": "thinking"},
  {"v": 1, "type": "action", "t": 3.369, "id": 2, "candidate": "sys:play_pause", "kind": "system", "tier": "change", "label": "Play or pause media", "past": "Play or pause media", "would": "Would play or pause media", "app": "Spotify", "rect": null, "words": [2, 3, 4, 5], "trigger": 5, "own": true, "end_signal": null, "who": "2b:act", "mode": "act"},
  {"v": 1, "type": "timing", "t": 3.369, "action": 2, "word_to_action_ms": 269.0, "own": true},
  {"v": 1, "type": "state", "t": 3.369, "state": "acting", "prev": "listening"},
  {"v": 1, "type": "result", "t": 3.659, "action": 2, "status": "done", "label": "Play or pause media", "why": "", "reason": "", "ms": 250.0},
  {"v": 1, "type": "state", "t": 3.659, "state": "listening", "prev": "acting"},
  {"v": 1, "type": "command", "t": 3.959, "phase": "end", "utterance": "open spotify and play some music", "stopped": false},
  {"v": 1, "type": "state", "t": 5.559, "state": "idle", "prev": "listening"}
 ],
 "log": [
  "  [screen] Finder: 58 candidates (capture 170 ms, encode 190 ms)",
  "   1 open           -> wait  (gate)  [gate closed]  small 3 ms",
  "   2 spotify        -> app:Spotify  (rule:app)  [gate closed, ACTED ON ITS OWN]  small 3 ms",
  "  [done] open -a /Applications/Spotify.app [front app is 'Spotify']  (480 ms)",
  "  [screen] Spotify: 51 candidates (capture 170 ms, encode 190 ms)",
  "   1 and            -> wait  (gate)  [gate closed]  small 3 ms",
  "   2 play           -> wait  (gate)  [gate closed]  small 3 ms",
  "   3 some           -> wait  (gate)  [gate closed]  small 3 ms",
  "   4 music          -> sys:play_pause  (2b:act)  [gate open, 2B: sys:play_pause, ACTED ON ITS OWN]  small 3 ms  big 266 ms",
  "  [done] Play or pause media (media: play)  (250 ms)"
 ]
},
{
 "v": 1,
 "name": "typing",
 "short": "Live typing",
 "title": "Types where you are, as you speak",
 "blurb": "The text appears in the document itself, about a word behind speech. Nothing is mirrored in the capsule: its orb becomes a caret while it types.",
 "mode": "act",
 "wps": 2.5,
 "lines": [
  "type i will be there at five and bring the snacks"
 ],
 "duration": 8.474,
 "recorded": "fastcu.live.session + WhenbigPolicy + Hands on the simulated Mac, scripted model scores, modelled timing (scripts/ui_record_demo.py)",
 "screen": {
  "size": [
   1440,
   900
  ],
  "note": "simulated desktop (a drawing of the test fixture), not a capture of a real Mac",
  "front": "TextEdit",
  "apps": {
   "Finder": {
    "frame": [
     150,
     66,
     880,
     540
    ],
    "title": "Downloads",
    "running": true,
    "elements": [
     {
      "label": "Back",
      "frame": [
       330,
       79,
       30,
       28
      ]
     },
     {
      "label": "Share",
      "frame": [
       766,
       79,
       30,
       28
      ]
     },
     {
      "label": "Search",
      "frame": [
       808,
       81,
       206,
       24
      ]
     }
    ]
   },
   "TextEdit": {
    "frame": [
     300,
     84,
     760,
     520
    ],
    "title": "Untitled",
    "running": true,
    "elements": []
   },
   "Terminal": {
    "frame": [
     280,
     110,
     720,
     420
    ],
    "title": "Terminal",
    "running": false,
    "elements": []
   },
   "Spotify": {
    "frame": [
     230,
     60,
     960,
     590
    ],
    "title": "Spotify",
    "running": false,
    "elements": []
   }
  }
 },
 "scripted": "",
 "events": [
  {"v": 1, "type": "hello", "t": 0.0, "mode": "act", "engine": "fastcu", "source": "demo"},
  {"v": 1, "type": "state", "t": 0.0, "state": "idle", "prev": null},
  {"v": 1, "type": "state", "t": 0.6, "state": "listening", "prev": "idle"},
  {"v": 1, "type": "command", "t": 1.1, "phase": "start"},
  {"v": 1, "type": "word", "t": 1.1, "i": 0, "text": "type", "revised": false},
  {"v": 1, "type": "step", "t": 1.46, "step": 0, "app": "TextEdit", "candidates": 50, "capture_ms": 360.0, "rescreen": false},
  {"v": 1, "type": "word", "t": 1.5, "i": 1, "text": "i", "revised": false},
  {"v": 1, "type": "state", "t": 1.503, "state": "thinking", "prev": "listening"},
  {"v": 1, "type": "state", "t": 1.769, "state": "listening", "prev": "thinking"},
  {"v": 1, "type": "action", "t": 1.769, "id": 1, "candidate": "route:type", "kind": "route", "tier": "change", "label": "Type text", "past": "Typed the text", "would": "Would type text", "app": "TextEdit", "rect": null, "words": [0, 1], "trigger": 1, "own": false, "end_signal": null, "who": "2b:hold-text", "mode": "act"},
  {"v": 1, "type": "typing", "t": 1.769, "action": 1, "phase": "start", "text": "", "target": "type into the focused field of TextEdit", "enter": false, "live": "type", "removed": 0, "reason": ""},
  {"v": 1, "type": "state", "t": 1.769, "state": "typing", "prev": "listening"},
  {"v": 1, "type": "word", "t": 1.9, "i": 2, "text": "will", "revised": false},
  {"v": 1, "type": "typing", "t": 2.177, "action": 1, "phase": "update", "text": "i", "target": "type into the focused field of TextEdit", "enter": false, "live": "type", "removed": 0, "reason": ""},
  {"v": 1, "type": "word", "t": 2.3, "i": 3, "text": "be", "revised": false},
  {"v": 1, "type": "typing", "t": 2.577, "action": 1, "phase": "update", "text": "i will", "target": "type into the focused field of TextEdit", "enter": false, "live": "type", "removed": 0, "reason": ""},
  {"v": 1, "type": "word", "t": 2.7, "i": 4, "text": "there", "revised": false},
  {"v": 1, "type": "typing", "t": 2.977, "action": 1, "phase": "update", "text": "i will be", "target": "type into the focused field of TextEdit", "enter": false, "live": "type", "removed": 0, "reason": ""},
  {"v": 1, "type": "word", "t": 3.1, "i": 5, "text": "at", "revised": false},
  {"v": 1, "type": "typing", "t": 3.377, "action": 1, "phase": "update", "text": "i will be there", "target": "type into the focused field of TextEdit", "enter": false, "live": "type", "removed": 0, "reason": ""},
  {"v": 1, "type": "word", "t": 3.5, "i": 6, "text": "five", "revised": false},
  {"v": 1, "type": "typing", "t": 3.777, "action": 1, "phase": "update", "text": "i will be there at", "target": "type into the focused field of TextEdit", "enter": false, "live": "type", "removed": 0, "reason": ""},
  {"v": 1, "type": "word", "t": 3.9, "i": 7, "text": "and", "revised": false},
  {"v": 1, "type": "typing", "t": 4.177, "action": 1, "phase": "update", "text": "i will be there at five", "target": "type into the focused field of TextEdit", "enter": false, "live": "type", "removed": 0, "reason": ""},
  {"v": 1, "type": "word", "t": 4.3, "i": 8, "text": "bring", "revised": false},
  {"v": 1, "type": "typing", "t": 4.58, "action": 1, "phase": "update", "text": "i will be there at five and", "target": "type into the focused field of TextEdit", "enter": false, "live": "type", "removed": 0, "reason": ""},
  {"v": 1, "type": "word", "t": 4.7, "i": 9, "text": "the", "revised": false},
  {"v": 1, "type": "typing", "t": 4.98, "action": 1, "phase": "update", "text": "i will be there at five and bring", "target": "type into the focused field of TextEdit", "enter": false, "live": "type", "removed": 0, "reason": ""},
  {"v": 1, "type": "word", "t": 5.1, "i": 10, "text": "snacks", "revised": false},
  {"v": 1, "type": "typing", "t": 5.38, "action": 1, "phase": "update", "text": "i will be there at five and bring the", "target": "type into the focused field of TextEdit", "enter": false, "live": "type", "removed": 0, "reason": ""},
  {"v": 1, "type": "typing", "t": 5.874, "action": 1, "phase": "update", "text": "i will be there at five and bring the snacks", "target": "type into the focused field of TextEdit", "enter": false, "live": "type", "removed": 0, "reason": ""},
  {"v": 1, "type": "timing", "t": 5.874, "action": 1, "word_to_action_ms": 774.0, "own": false},
  {"v": 1, "type": "typing", "t": 5.874, "action": 1, "phase": "commit", "text": "i will be there at five and bring the snacks", "target": "type into the focused field of TextEdit", "enter": false, "live": "type", "removed": 0, "reason": ""},
  {"v": 1, "type": "result", "t": 5.874, "action": 1, "status": "done", "label": "Typed the text", "why": "", "reason": "", "ms": 0.0},
  {"v": 1, "type": "state", "t": 5.874, "state": "listening", "prev": "typing"},
  {"v": 1, "type": "command", "t": 5.874, "phase": "end", "utterance": "type i will be there at five and bring the snacks", "stopped": false},
  {"v": 1, "type": "state", "t": 7.474, "state": "idle", "prev": "listening"}
 ],
 "log": [
  "  [screen] TextEdit: 50 candidates (capture 170 ms, encode 190 ms)",
  "   1 type           -> wait  (gate)  [gate closed]  small 3 ms",
  "   2 i              -> wait  (2b:hold-text)  [gate open, 2B: route:type]  small 3 ms  big 266 ms",
  "  [typing] start: type into the focused field of TextEdit",
  "   3 will           -> wait  (2b:hold-text)  [gate open, 2B: route:type]  small 3 ms  big 266 ms",
  "  [typing] i",
  "   4 be             -> wait  (2b:hold-text)  [gate open, 2B: route:type]  small 3 ms  big 266 ms",
  "  [typing] i will",
  "   5 there          -> wait  (2b:hold-text)  [gate open, 2B: route:type]  small 3 ms  big 266 ms",
  "  [typing] i will be",
  "   6 at             -> wait  (2b:hold-text)  [gate open, 2B: route:type]  small 3 ms  big 266 ms",
  "  [typing] i will be there",
  "   7 five           -> wait  (2b:hold-text)  [gate open, 2B: route:type]  small 3 ms  big 266 ms",
  "  [typing] i will be there at",
  "   8 and            -> wait  (2b:hold-text)  [gate open, 2B: route:type]  small 3 ms  big 266 ms",
  "  [typing] i will be there at five",
  "   9 bring          -> wait  (2b:hold-text)  [gate open, 2B: route:type]  small 3 ms  big 266 ms",
  "  [typing] i will be there at five and",
  "  10 the            -> wait  (2b:hold-text)  [gate open, 2B: route:type]  small 3 ms  big 266 ms",
  "  [typing] i will be there at five and bring",
  "  11 snacks         -> wait  (2b:hold-text)  [gate open, 2B: route:type]  small 3 ms  big 266 ms",
  "  [typing] i will be there at five and bring the",
  "  11 snacks         -> route:type  (2b:end) [end_of_speech, for 'type i will be there at five and bring the snacks']  [gate open, 2B: route:type, acted at the end signal (end_of_speech)]",
  "  [typing] i will be there at five and bring the snacks",
  "  [commit] (no Enter) 'i will be there at five and bring the snacks'"
 ]
},
{
 "v": 1,
 "name": "ring",
 "short": "On an element",
 "title": "A ring where it presses",
 "blurb": "“go back”: one soft ring pulses on the Back button as it is pressed. “make a new folder” is a menu item: no ring, the folder just appears.",
 "mode": "act",
 "wps": 2.5,
 "lines": [
  "go back",
  "make a new folder"
 ],
 "duration": 8.284,
 "recorded": "fastcu.live.session + WhenbigPolicy + Hands on the simulated Mac, scripted model scores, modelled timing (scripts/ui_record_demo.py)",
 "screen": {
  "size": [
   1440,
   900
  ],
  "note": "simulated desktop (a drawing of the test fixture), not a capture of a real Mac",
  "front": "Finder",
  "apps": {
   "Finder": {
    "frame": [
     150,
     66,
     880,
     540
    ],
    "title": "Downloads",
    "running": true,
    "elements": [
     {
      "label": "Back",
      "frame": [
       330,
       79,
       30,
       28
      ]
     },
     {
      "label": "Share",
      "frame": [
       766,
       79,
       30,
       28
      ]
     },
     {
      "label": "Search",
      "frame": [
       808,
       81,
       206,
       24
      ]
     }
    ]
   },
   "TextEdit": {
    "frame": [
     300,
     84,
     760,
     520
    ],
    "title": "Untitled",
    "running": false,
    "elements": []
   },
   "Terminal": {
    "frame": [
     280,
     110,
     720,
     420
    ],
    "title": "Terminal",
    "running": false,
    "elements": []
   },
   "Spotify": {
    "frame": [
     230,
     60,
     960,
     590
    ],
    "title": "Spotify",
    "running": false,
    "elements": []
   }
  }
 },
 "scripted": "",
 "events": [
  {"v": 1, "type": "hello", "t": 0.0, "mode": "act", "engine": "fastcu", "source": "demo"},
  {"v": 1, "type": "state", "t": 0.0, "state": "idle", "prev": null},
  {"v": 1, "type": "state", "t": 0.6, "state": "listening", "prev": "idle"},
  {"v": 1, "type": "command", "t": 1.1, "phase": "start"},
  {"v": 1, "type": "word", "t": 1.1, "i": 0, "text": "go", "revised": false},
  {"v": 1, "type": "step", "t": 1.46, "step": 0, "app": "Finder", "candidates": 58, "capture_ms": 360.0, "rescreen": false},
  {"v": 1, "type": "word", "t": 1.5, "i": 1, "text": "back", "revised": false},
  {"v": 1, "type": "state", "t": 1.503, "state": "thinking", "prev": "listening"},
  {"v": 1, "type": "state", "t": 1.769, "state": "listening", "prev": "thinking"},
  {"v": 1, "type": "action", "t": 1.769, "id": 1, "candidate": "el:back-1", "kind": "element", "tier": "change", "label": "Press Back", "past": "Pressed Back", "would": "Would press Back", "app": "Finder", "rect": [330.0, 79.0, 30.0, 28.0], "words": [0, 1], "trigger": 1, "own": true, "end_signal": null, "who": "2b:act", "mode": "act"},
  {"v": 1, "type": "timing", "t": 1.769, "action": 1, "word_to_action_ms": 269.0, "own": true},
  {"v": 1, "type": "state", "t": 1.769, "state": "acting", "prev": "listening"},
  {"v": 1, "type": "result", "t": 1.779, "action": 1, "status": "done", "label": "Pressed Back", "why": "", "reason": "", "ms": 10.0},
  {"v": 1, "type": "state", "t": 1.779, "state": "listening", "prev": "acting"},
  {"v": 1, "type": "command", "t": 2.079, "phase": "end", "utterance": "go back", "stopped": false},
  {"v": 1, "type": "command", "t": 3.679, "phase": "start"},
  {"v": 1, "type": "word", "t": 3.679, "i": 0, "text": "make", "revised": false},
  {"v": 1, "type": "step", "t": 4.039, "step": 0, "app": "Finder", "candidates": 58, "capture_ms": 360.0, "rescreen": false},
  {"v": 1, "type": "word", "t": 4.079, "i": 1, "text": "a", "revised": false},
  {"v": 1, "type": "word", "t": 4.479, "i": 2, "text": "new", "revised": false},
  {"v": 1, "type": "word", "t": 4.879, "i": 3, "text": "folder", "revised": false},
  {"v": 1, "type": "state", "t": 4.882, "state": "thinking", "prev": "listening"},
  {"v": 1, "type": "state", "t": 5.148, "state": "listening", "prev": "thinking"},
  {"v": 1, "type": "action", "t": 5.379, "id": 2, "candidate": "menu:finder.file.new_folder", "kind": "menu", "tier": "change", "label": "Choose File › New Folder", "past": "Chose File › New Folder", "would": "Would choose File › New Folder", "app": "Finder", "rect": null, "words": [0, 1, 2, 3], "trigger": 3, "own": false, "end_signal": "end_of_speech", "who": "2b:end", "mode": "act"},
  {"v": 1, "type": "timing", "t": 5.379, "action": 2, "word_to_action_ms": 500.0, "own": false},
  {"v": 1, "type": "state", "t": 5.379, "state": "acting", "prev": "listening"},
  {"v": 1, "type": "result", "t": 5.384, "action": 2, "status": "done", "label": "Chose File › New Folder", "why": "", "reason": "", "ms": 5.0},
  {"v": 1, "type": "state", "t": 5.384, "state": "listening", "prev": "acting"},
  {"v": 1, "type": "command", "t": 5.684, "phase": "end", "utterance": "make a new folder", "stopped": false},
  {"v": 1, "type": "state", "t": 7.284, "state": "idle", "prev": "listening"}
 ],
 "log": [
  "  [screen] Finder: 58 candidates (capture 170 ms, encode 190 ms)",
  "   1 go             -> wait  (gate)  [gate closed]  small 3 ms",
  "   2 back           -> el:back-1  (2b:act)  [gate open, 2B: el:back-1, ACTED ON ITS OWN]  small 3 ms  big 266 ms",
  "  [done] press button 'Back'  (10 ms)",
  "  [screen] Finder: 58 candidates (capture 170 ms, encode 190 ms)",
  "   1 make           -> wait  (gate)  [gate closed]  small 3 ms",
  "   2 a              -> wait  (gate)  [gate closed]  small 3 ms",
  "   3 new            -> wait  (gate)  [gate closed]  small 3 ms",
  "   4 folder         -> wait  (2b:wait)  [gate open, 2B: menu:finder.file.new_folder]  small 3 ms  big 266 ms",
  "   4 folder         -> menu:finder.file.new_folder  (2b:end) [end_of_speech, for 'make a new folder']  [gate open, 2B: menu:finder.file.new_folder, acted at the end signal (end_of_speech)]",
  "  [done] menu File > New Folder  (5 ms)"
 ]
},
{
 "v": 1,
 "name": "confirm",
 "short": "Confirm",
 "title": "Asks before risky actions",
 "blurb": "Final-tier actions and anything typed into a terminal ask first, in a small card with the full text. The first is confirmed, the second cancelled: the typed command is removed and Return is never pressed.",
 "mode": "act",
 "wps": 2.5,
 "lines": [
  "empty the trash",
  "run git push origin main"
 ],
 "duration": 11.973,
 "recorded": "fastcu.live.session + WhenbigPolicy + Hands on the simulated Mac, scripted model scores, modelled timing (scripts/ui_record_demo.py)",
 "screen": {
  "size": [
   1440,
   900
  ],
  "note": "simulated desktop (a drawing of the test fixture), not a capture of a real Mac",
  "front": "Finder",
  "apps": {
   "Finder": {
    "frame": [
     150,
     66,
     880,
     540
    ],
    "title": "Downloads",
    "running": true,
    "elements": [
     {
      "label": "Back",
      "frame": [
       330,
       79,
       30,
       28
      ]
     },
     {
      "label": "Share",
      "frame": [
       766,
       79,
       30,
       28
      ]
     },
     {
      "label": "Search",
      "frame": [
       808,
       81,
       206,
       24
      ]
     }
    ]
   },
   "TextEdit": {
    "frame": [
     300,
     84,
     760,
     520
    ],
    "title": "Untitled",
    "running": false,
    "elements": []
   },
   "Terminal": {
    "frame": [
     280,
     110,
     720,
     420
    ],
    "title": "Terminal",
    "running": true,
    "elements": []
   },
   "Spotify": {
    "frame": [
     230,
     60,
     960,
     590
    ],
    "title": "Spotify",
    "running": false,
    "elements": []
   }
  }
 },
 "scripted": "",
 "events": [
  {"v": 1, "type": "hello", "t": 0.0, "mode": "act", "engine": "fastcu", "source": "demo"},
  {"v": 1, "type": "state", "t": 0.0, "state": "idle", "prev": null},
  {"v": 1, "type": "state", "t": 0.6, "state": "listening", "prev": "idle"},
  {"v": 1, "type": "command", "t": 1.1, "phase": "start"},
  {"v": 1, "type": "word", "t": 1.1, "i": 0, "text": "empty", "revised": false},
  {"v": 1, "type": "step", "t": 1.46, "step": 0, "app": "Finder", "candidates": 58, "capture_ms": 360.0, "rescreen": false},
  {"v": 1, "type": "word", "t": 1.5, "i": 1, "text": "the", "revised": false},
  {"v": 1, "type": "word", "t": 1.9, "i": 2, "text": "trash", "revised": false},
  {"v": 1, "type": "state", "t": 1.903, "state": "thinking", "prev": "listening"},
  {"v": 1, "type": "state", "t": 2.169, "state": "listening", "prev": "thinking"},
  {"v": 1, "type": "action", "t": 2.4, "id": 1, "candidate": "menu:finder.finder.empty_trash", "kind": "menu", "tier": "final", "label": "Choose Finder › Empty Trash…", "past": "Chose Finder › Empty Trash…", "would": "Would choose Finder › Empty Trash…", "app": "Finder", "rect": null, "words": [0, 1, 2], "trigger": 2, "own": false, "end_signal": "end_of_speech", "who": "2b:end", "mode": "act"},
  {"v": 1, "type": "timing", "t": 2.4, "action": 1, "word_to_action_ms": 500.0, "own": false},
  {"v": 1, "type": "state", "t": 2.4, "state": "acting", "prev": "listening"},
  {"v": 1, "type": "confirm", "t": 2.4, "id": 1, "action": 1, "what": "Choose Finder › Empty Trash…", "text": null, "reason": "This cannot be undone.", "asked": true},
  {"v": 1, "type": "state", "t": 2.4, "state": "confirming", "prev": "acting"},
  {"v": 1, "type": "confirm_result", "t": 3.8, "id": 1, "answer": "yes"},
  {"v": 1, "type": "state", "t": 3.8, "state": "acting", "prev": "confirming"},
  {"v": 1, "type": "result", "t": 3.805, "action": 1, "status": "done", "label": "Chose Finder › Empty Trash…", "why": "", "reason": "", "ms": 5.0},
  {"v": 1, "type": "state", "t": 3.805, "state": "listening", "prev": "acting"},
  {"v": 1, "type": "command", "t": 4.105, "phase": "end", "utterance": "empty the trash", "stopped": false},
  {"v": 1, "type": "command", "t": 5.705, "phase": "start"},
  {"v": 1, "type": "word", "t": 5.705, "i": 0, "text": "run", "revised": false},
  {"v": 1, "type": "step", "t": 6.065, "step": 0, "app": "Terminal", "candidates": 50, "capture_ms": 360.0, "rescreen": false},
  {"v": 1, "type": "word", "t": 6.105, "i": 1, "text": "git", "revised": false},
  {"v": 1, "type": "state", "t": 6.108, "state": "thinking", "prev": "listening"},
  {"v": 1, "type": "state", "t": 6.374, "state": "listening", "prev": "thinking"},
  {"v": 1, "type": "action", "t": 6.374, "id": 2, "candidate": "route:terminal.run", "kind": "route", "tier": "final", "label": "Run in Terminal", "past": "Ran in Terminal", "would": "Would run in Terminal", "app": "Terminal", "rect": null, "words": [0, 1], "trigger": 1, "own": false, "end_signal": null, "who": "2b:hold-text", "mode": "act"},
  {"v": 1, "type": "typing", "t": 6.374, "action": 2, "phase": "start", "text": "", "target": "Terminal: type at the prompt", "enter": true, "live": "type", "removed": 0, "reason": ""},
  {"v": 1, "type": "state", "t": 6.374, "state": "typing", "prev": "listening"},
  {"v": 1, "type": "word", "t": 6.505, "i": 2, "text": "push", "revised": false},
  {"v": 1, "type": "typing", "t": 6.782, "action": 2, "phase": "update", "text": "git", "target": "Terminal: type at the prompt", "enter": true, "live": "type", "removed": 0, "reason": ""},
  {"v": 1, "type": "word", "t": 6.905, "i": 3, "text": "origin", "revised": false},
  {"v": 1, "type": "typing", "t": 7.182, "action": 2, "phase": "update", "text": "git push", "target": "Terminal: type at the prompt", "enter": true, "live": "type", "removed": 0, "reason": ""},
  {"v": 1, "type": "word", "t": 7.305, "i": 4, "text": "main", "revised": false},
  {"v": 1, "type": "typing", "t": 7.582, "action": 2, "phase": "update", "text": "git push origin", "target": "Terminal: type at the prompt", "enter": true, "live": "type", "removed": 0, "reason": ""},
  {"v": 1, "type": "typing", "t": 7.813, "action": 2, "phase": "update", "text": "git push origin main", "target": "Terminal: type at the prompt", "enter": true, "live": "type", "removed": 0, "reason": ""},
  {"v": 1, "type": "timing", "t": 7.813, "action": 2, "word_to_action_ms": 508.0, "own": false},
  {"v": 1, "type": "confirm", "t": 7.813, "id": 2, "action": 2, "what": "Run in Terminal", "text": "git push origin main", "reason": "This cannot be undone.", "asked": true},
  {"v": 1, "type": "state", "t": 7.813, "state": "confirming", "prev": "typing"},
  {"v": 1, "type": "confirm_result", "t": 9.213, "id": 2, "answer": "no"},
  {"v": 1, "type": "state", "t": 9.213, "state": "typing", "prev": "confirming"},
  {"v": 1, "type": "result", "t": 9.213, "action": 2, "status": "declined", "label": "Cancelled: run in Terminal", "why": "you said no", "reason": "", "ms": 0.0},
  {"v": 1, "type": "typing", "t": 9.373, "action": 2, "phase": "cancel", "text": "", "target": "Terminal: type at the prompt", "enter": true, "live": "type", "removed": 20, "reason": ""},
  {"v": 1, "type": "state", "t": 9.373, "state": "listening", "prev": "typing"},
  {"v": 1, "type": "command", "t": 9.373, "phase": "end", "utterance": "run git push origin main", "stopped": false},
  {"v": 1, "type": "state", "t": 10.973, "state": "idle", "prev": "listening"}
 ],
 "log": [
  "  [screen] Finder: 58 candidates (capture 170 ms, encode 190 ms)",
  "   1 empty          -> wait  (gate)  [gate closed]  small 3 ms",
  "   2 the            -> wait  (gate)  [gate closed]  small 3 ms",
  "   3 trash          -> wait  (2b:wait)  [gate open, 2B: menu:finder.finder.empty_trash]  small 3 ms  big 266 ms",
  "   3 trash          -> menu:finder.finder.empty_trash  (2b:end) [end_of_speech, for 'empty the trash']  [gate open, 2B: menu:finder.finder.empty_trash, acted at the end signal (end_of_speech)]",
  "  [done] menu Finder > Empty Trash…  (5 ms)",
  "  [screen] Terminal: 50 candidates (capture 170 ms, encode 190 ms)",
  "   1 run            -> wait  (gate)  [gate closed]  small 3 ms",
  "   2 git            -> wait  (2b:hold-text)  [gate open, 2B: route:terminal.run]  small 3 ms  big 266 ms",
  "  [typing] start: Terminal: type at the prompt",
  "   3 push           -> wait  (2b:hold-text)  [gate open, 2B: route:terminal.run]  small 3 ms  big 266 ms",
  "  [typing] git",
  "   4 origin         -> wait  (2b:hold-text)  [gate open, 2B: route:terminal.run]  small 3 ms  big 266 ms",
  "  [typing] git push",
  "   5 main           -> wait  (2b:hold-text)  [gate open, 2B: route:terminal.run]  small 3 ms  big 266 ms",
  "  [typing] git push origin",
  "   5 main           -> route:terminal.run  (2b:end) [end_of_speech, for 'run git push origin main']  [gate open, 2B: route:terminal.run, acted at the end signal (end_of_speech)]",
  "  [typing] git push origin main",
  "  [declined] the typed text is removed",
  "  [cancel] removed 20 characters (declined)"
 ]
},
{
 "v": 1,
 "name": "failure",
 "short": "Failure",
 "title": "Says why in one line when it cannot",
 "blurb": "Spotify opens, but Do Not Disturb has no public switch; there is no folder called taxes. One line takes the caption's place for a few seconds and goes.",
 "mode": "act",
 "wps": 2.5,
 "lines": [
  "open spotify and turn on do not disturb",
  "go to the taxes folder"
 ],
 "duration": 10.7,
 "recorded": "fastcu.live.session + WhenbigPolicy + Hands on the simulated Mac, scripted model scores, modelled timing (scripts/ui_record_demo.py)",
 "screen": {
  "size": [
   1440,
   900
  ],
  "note": "simulated desktop (a drawing of the test fixture), not a capture of a real Mac",
  "front": "Finder",
  "apps": {
   "Finder": {
    "frame": [
     150,
     66,
     880,
     540
    ],
    "title": "Downloads",
    "running": true,
    "elements": [
     {
      "label": "Back",
      "frame": [
       330,
       79,
       30,
       28
      ]
     },
     {
      "label": "Share",
      "frame": [
       766,
       79,
       30,
       28
      ]
     },
     {
      "label": "Search",
      "frame": [
       808,
       81,
       206,
       24
      ]
     }
    ]
   },
   "TextEdit": {
    "frame": [
     300,
     84,
     760,
     520
    ],
    "title": "Untitled",
    "running": false,
    "elements": []
   },
   "Terminal": {
    "frame": [
     280,
     110,
     720,
     420
    ],
    "title": "Terminal",
    "running": false,
    "elements": []
   },
   "Spotify": {
    "frame": [
     230,
     60,
     960,
     590
    ],
    "title": "Spotify",
    "running": false,
    "elements": []
   }
  }
 },
 "scripted": "",
 "events": [
  {"v": 1, "type": "hello", "t": 0.0, "mode": "act", "engine": "fastcu", "source": "demo"},
  {"v": 1, "type": "state", "t": 0.0, "state": "idle", "prev": null},
  {"v": 1, "type": "state", "t": 0.6, "state": "listening", "prev": "idle"},
  {"v": 1, "type": "command", "t": 1.1, "phase": "start"},
  {"v": 1, "type": "word", "t": 1.1, "i": 0, "text": "open", "revised": false},
  {"v": 1, "type": "step", "t": 1.46, "step": 0, "app": "Finder", "candidates": 58, "capture_ms": 360.0, "rescreen": false},
  {"v": 1, "type": "word", "t": 1.5, "i": 1, "text": "spotify", "revised": false},
  {"v": 1, "type": "action", "t": 1.503, "id": 1, "candidate": "app:Spotify", "kind": "app", "tier": "look", "label": "Open Spotify", "past": "Opened Spotify", "would": "Would open Spotify", "app": "Spotify", "rect": null, "words": [0, 1], "trigger": 1, "own": true, "end_signal": null, "who": "rule:app", "mode": "act"},
  {"v": 1, "type": "timing", "t": 1.503, "action": 1, "word_to_action_ms": 3.0, "own": true},
  {"v": 1, "type": "state", "t": 1.503, "state": "acting", "prev": "listening"},
  {"v": 1, "type": "result", "t": 2.283, "action": 1, "status": "done", "label": "Opened Spotify", "why": "", "reason": "", "ms": 480.0},
  {"v": 1, "type": "state", "t": 2.283, "state": "listening", "prev": "acting"},
  {"v": 1, "type": "word", "t": 2.583, "i": 2, "text": "and", "revised": false},
  {"v": 1, "type": "step", "t": 2.943, "step": 1, "app": "Spotify", "candidates": 51, "capture_ms": 360.0, "rescreen": false},
  {"v": 1, "type": "word", "t": 2.946, "i": 3, "text": "turn", "revised": false},
  {"v": 1, "type": "word", "t": 2.949, "i": 4, "text": "on", "revised": false},
  {"v": 1, "type": "word", "t": 3.1, "i": 5, "text": "do", "revised": false},
  {"v": 1, "type": "word", "t": 3.5, "i": 6, "text": "not", "revised": false},
  {"v": 1, "type": "word", "t": 3.9, "i": 7, "text": "disturb", "revised": false},
  {"v": 1, "type": "state", "t": 3.903, "state": "thinking", "prev": "listening"},
  {"v": 1, "type": "state", "t": 4.169, "state": "listening", "prev": "thinking"},
  {"v": 1, "type": "action", "t": 4.4, "id": 2, "candidate": "sys:do_not_disturb", "kind": "system", "tier": "change", "label": "Turn Do Not Disturb on or off", "past": "Turned Do Not Disturb on or off", "would": "Would turn Do Not Disturb on or off", "app": "Spotify", "rect": null, "words": [2, 3, 4, 5, 6, 7], "trigger": 7, "own": false, "end_signal": "end_of_speech", "who": "2b:end", "mode": "act"},
  {"v": 1, "type": "timing", "t": 4.4, "action": 2, "word_to_action_ms": 500.0, "own": false},
  {"v": 1, "type": "state", "t": 4.4, "state": "acting", "prev": "listening"},
  {"v": 1, "type": "result", "t": 4.4, "action": 2, "status": "unsupported", "label": "Can’t turn Do Not Disturb on or off yet", "why": "no public API", "reason": "no public API; a Shortcuts shortcut could do it (owner's choice)", "ms": 0.0},
  {"v": 1, "type": "state", "t": 4.4, "state": "listening", "prev": "acting"},
  {"v": 1, "type": "command", "t": 4.4, "phase": "end", "utterance": "open spotify and turn on do not disturb", "stopped": false},
  {"v": 1, "type": "command", "t": 6.0, "phase": "start"},
  {"v": 1, "type": "word", "t": 6.0, "i": 0, "text": "go", "revised": false},
  {"v": 1, "type": "step", "t": 6.36, "step": 0, "app": "Finder", "candidates": 58, "capture_ms": 360.0, "rescreen": false},
  {"v": 1, "type": "word", "t": 6.4, "i": 1, "text": "to", "revised": false},
  {"v": 1, "type": "word", "t": 6.8, "i": 2, "text": "the", "revised": false},
  {"v": 1, "type": "word", "t": 7.2, "i": 3, "text": "taxes", "revised": false},
  {"v": 1, "type": "word", "t": 7.6, "i": 4, "text": "folder", "revised": false},
  {"v": 1, "type": "state", "t": 7.603, "state": "thinking", "prev": "listening"},
  {"v": 1, "type": "state", "t": 7.869, "state": "listening", "prev": "thinking"},
  {"v": 1, "type": "action", "t": 8.1, "id": 3, "candidate": "route:finder.go_to_folder", "kind": "route", "tier": "look", "label": "Go to taxes folder", "past": "Went to taxes folder", "would": "Would go to taxes folder", "app": "Finder", "rect": null, "words": [0, 1, 2, 3, 4], "trigger": 4, "own": false, "end_signal": "end_of_speech", "who": "2b:end", "mode": "act"},
  {"v": 1, "type": "timing", "t": 8.1, "action": 3, "word_to_action_ms": 500.0, "own": false},
  {"v": 1, "type": "state", "t": 8.1, "state": "acting", "prev": "listening"},
  {"v": 1, "type": "result", "t": 8.1, "action": 3, "status": "failed", "label": "Couldn’t go to taxes folder", "why": "no folder named 'taxes folder' in the home folder", "reason": "no folder named 'taxes folder' in the home folder", "ms": 0.0},
  {"v": 1, "type": "state", "t": 8.1, "state": "listening", "prev": "acting"},
  {"v": 1, "type": "command", "t": 8.1, "phase": "end", "utterance": "go to the taxes folder", "stopped": false},
  {"v": 1, "type": "state", "t": 9.7, "state": "idle", "prev": "listening"}
 ],
 "log": [
  "  [screen] Finder: 58 candidates (capture 170 ms, encode 190 ms)",
  "   1 open           -> wait  (gate)  [gate closed]  small 3 ms",
  "   2 spotify        -> app:Spotify  (rule:app)  [gate closed, ACTED ON ITS OWN]  small 3 ms",
  "  [done] open -a /Applications/Spotify.app [front app is 'Spotify']  (480 ms)",
  "  [screen] Spotify: 51 candidates (capture 170 ms, encode 190 ms)",
  "   1 and            -> wait  (gate)  [gate closed]  small 3 ms",
  "   2 turn           -> wait  (gate)  [gate closed]  small 3 ms",
  "   3 on             -> wait  (gate)  [gate closed]  small 3 ms",
  "   4 do             -> wait  (gate)  [gate closed]  small 3 ms",
  "   5 not            -> wait  (gate)  [gate closed]  small 3 ms",
  "   6 disturb        -> wait  (2b:wait)  [gate open, 2B: sys:do_not_disturb]  small 3 ms  big 266 ms",
  "   6 disturb        -> sys:do_not_disturb  (2b:end) [end_of_speech, for 'and turn on do not disturb']  [gate open, 2B: sys:do_not_disturb, acted at the end signal (end_of_speech)]",
  "  [unsupported] Turn Do Not Disturb on or off: no public API; a Shortcuts shortcut could do it (owner's choice)  (0 ms)",
  "  [screen] Finder: 58 candidates (capture 170 ms, encode 190 ms)",
  "   1 go             -> wait  (gate)  [gate closed]  small 3 ms",
  "   2 to             -> wait  (gate)  [gate closed]  small 3 ms",
  "   3 the            -> wait  (gate)  [gate closed]  small 3 ms",
  "   4 taxes          -> wait  (gate)  [gate closed]  small 3 ms",
  "   5 folder         -> wait  (2b:wait)  [gate open, 2B: route:finder.go_to_folder]  small 3 ms  big 266 ms",
  "   5 folder         -> route:finder.go_to_folder  (2b:end) [end_of_speech, for 'go to the taxes folder']  [gate open, 2B: route:finder.go_to_folder, acted at the end signal (end_of_speech)]",
  "  [slots] {'path': 'taxes folder'} (heuristic)",
  "  [failed] open the folder 'taxes folder' in Finder: no folder named 'taxes folder' in the home folder  (0 ms)"
 ]
},
{
 "v": 1,
 "name": "wrong-start",
 "short": "Taken back",
 "title": "A wrong start, taken back",
 "blurb": "Typing starts at “type out a”; by the end it is clear this needs reasoning, so the typed text is removed from the document and the request is handed off (Local only: nothing is sent).",
 "mode": "act",
 "wps": 2.5,
 "lines": [
  "type out a reply to the last email"
 ],
 "duration": 7.184,
 "recorded": "fastcu.live.session + WhenbigPolicy + Hands on the simulated Mac, scripted model scores, modelled timing (scripts/ui_record_demo.py)",
 "screen": {
  "size": [
   1440,
   900
  ],
  "note": "simulated desktop (a drawing of the test fixture), not a capture of a real Mac",
  "front": "TextEdit",
  "apps": {
   "Finder": {
    "frame": [
     150,
     66,
     880,
     540
    ],
    "title": "Downloads",
    "running": true,
    "elements": [
     {
      "label": "Back",
      "frame": [
       330,
       79,
       30,
       28
      ]
     },
     {
      "label": "Share",
      "frame": [
       766,
       79,
       30,
       28
      ]
     },
     {
      "label": "Search",
      "frame": [
       808,
       81,
       206,
       24
      ]
     }
    ]
   },
   "TextEdit": {
    "frame": [
     300,
     84,
     760,
     520
    ],
    "title": "Untitled",
    "running": true,
    "elements": []
   },
   "Terminal": {
    "frame": [
     280,
     110,
     720,
     420
    ],
    "title": "Terminal",
    "running": false,
    "elements": []
   },
   "Spotify": {
    "frame": [
     230,
     60,
     960,
     590
    ],
    "title": "Spotify",
    "running": false,
    "elements": []
   }
  }
 },
 "scripted": "",
 "events": [
  {"v": 1, "type": "hello", "t": 0.0, "mode": "act", "engine": "fastcu", "source": "demo"},
  {"v": 1, "type": "state", "t": 0.0, "state": "idle", "prev": null},
  {"v": 1, "type": "state", "t": 0.6, "state": "listening", "prev": "idle"},
  {"v": 1, "type": "command", "t": 1.1, "phase": "start"},
  {"v": 1, "type": "word", "t": 1.1, "i": 0, "text": "type", "revised": false},
  {"v": 1, "type": "step", "t": 1.46, "step": 0, "app": "TextEdit", "candidates": 50, "capture_ms": 360.0, "rescreen": false},
  {"v": 1, "type": "word", "t": 1.5, "i": 1, "text": "out", "revised": false},
  {"v": 1, "type": "state", "t": 1.503, "state": "thinking", "prev": "listening"},
  {"v": 1, "type": "state", "t": 1.769, "state": "listening", "prev": "thinking"},
  {"v": 1, "type": "action", "t": 1.769, "id": 1, "candidate": "route:type", "kind": "route", "tier": "change", "label": "Type text", "past": "Typed the text", "would": "Would type text", "app": "TextEdit", "rect": null, "words": [0, 1], "trigger": 1, "own": false, "end_signal": null, "who": "2b:hold-text", "mode": "act"},
  {"v": 1, "type": "typing", "t": 1.769, "action": 1, "phase": "start", "text": "", "target": "type into the focused field of TextEdit", "enter": false, "live": "type", "removed": 0, "reason": ""},
  {"v": 1, "type": "state", "t": 1.769, "state": "typing", "prev": "listening"},
  {"v": 1, "type": "word", "t": 1.9, "i": 2, "text": "a", "revised": false},
  {"v": 1, "type": "typing", "t": 2.177, "action": 1, "phase": "update", "text": "out", "target": "type into the focused field of TextEdit", "enter": false, "live": "type", "removed": 0, "reason": ""},
  {"v": 1, "type": "word", "t": 2.3, "i": 3, "text": "reply", "revised": false},
  {"v": 1, "type": "typing", "t": 2.577, "action": 1, "phase": "update", "text": "out a", "target": "type into the focused field of TextEdit", "enter": false, "live": "type", "removed": 0, "reason": ""},
  {"v": 1, "type": "word", "t": 2.7, "i": 4, "text": "to", "revised": false},
  {"v": 1, "type": "typing", "t": 2.977, "action": 1, "phase": "update", "text": "out a reply", "target": "type into the focused field of TextEdit", "enter": false, "live": "type", "removed": 0, "reason": ""},
  {"v": 1, "type": "word", "t": 3.1, "i": 5, "text": "the", "revised": false},
  {"v": 1, "type": "typing", "t": 3.377, "action": 1, "phase": "update", "text": "out a reply to", "target": "type into the focused field of TextEdit", "enter": false, "live": "type", "removed": 0, "reason": ""},
  {"v": 1, "type": "word", "t": 3.5, "i": 6, "text": "last", "revised": false},
  {"v": 1, "type": "typing", "t": 3.777, "action": 1, "phase": "update", "text": "out a reply to the", "target": "type into the focused field of TextEdit", "enter": false, "live": "type", "removed": 0, "reason": ""},
  {"v": 1, "type": "word", "t": 3.9, "i": 7, "text": "email", "revised": false},
  {"v": 1, "type": "typing", "t": 4.177, "action": 1, "phase": "update", "text": "out a reply to the last", "target": "type into the focused field of TextEdit", "enter": false, "live": "type", "removed": 0, "reason": ""},
  {"v": 1, "type": "typing", "t": 4.584, "action": 1, "phase": "cancel", "text": "", "target": "type into the focused field of TextEdit", "enter": false, "live": "type", "removed": 23, "reason": ""},
  {"v": 1, "type": "state", "t": 4.584, "state": "handed_off", "prev": "typing"},
  {"v": 1, "type": "handoff", "t": 4.584, "text": "type out a reply to the last email", "connected": false, "route": "local", "note": "Needs the online agent. Local only is on."},
  {"v": 1, "type": "command", "t": 4.584, "phase": "end", "utterance": "type out a reply to the last email", "stopped": false},
  {"v": 1, "type": "state", "t": 4.584, "state": "listening", "prev": "handed_off"},
  {"v": 1, "type": "state", "t": 6.184, "state": "idle", "prev": "listening"}
 ],
 "log": [
  "  [screen] TextEdit: 50 candidates (capture 170 ms, encode 190 ms)",
  "   1 type           -> wait  (gate)  [gate closed]  small 3 ms",
  "   2 out            -> wait  (2b:hold-text)  [gate open, 2B: route:type]  small 3 ms  big 266 ms",
  "  [typing] start: type into the focused field of TextEdit",
  "   3 a              -> wait  (2b:hold-text)  [gate open, 2B: route:type]  small 3 ms  big 266 ms",
  "  [typing] out",
  "   4 reply          -> wait  (2b:hold-text)  [gate open, 2B: route:type]  small 3 ms  big 266 ms",
  "  [typing] out a",
  "   5 to             -> wait  (2b:hold-text)  [gate open, 2B: route:type]  small 3 ms  big 266 ms",
  "  [typing] out a reply",
  "   6 the            -> wait  (2b:hold-text)  [gate open, 2B: route:type]  small 3 ms  big 266 ms",
  "  [typing] out a reply to",
  "   7 last           -> wait  (2b:hold-text)  [gate open, 2B: route:type]  small 3 ms  big 266 ms",
  "  [typing] out a reply to the",
  "   8 email          -> wait  (2b:abstain-wait)  [gate open, 2B: wait]  small 3 ms  big 266 ms",
  "  [typing] out a reply to the last",
  "   8 email          -> @handoff  (2b:end) [end_of_speech, for 'type out a reply to the last email']  [gate open, 2B: wait, @handoff at the end signal (end_of_speech)]",
  "  [cancel] removed 23 characters (the step ended with @handoff)",
  "  [hand-off] needs reasoning: the rest of the command goes to the agent",
  "  [hand-off] the reasoning agent would get: 'type out a reply to the last email' (not integrated yet)"
 ]
},
{
 "v": 1,
 "name": "show-me",
 "short": "Show me",
 "title": "Show me: points, does nothing",
 "blurb": "The dry-run mode (a tag in the capsule): the ring stays on what it would press, with a label; actions with nothing to point at are said in one line. A risky one says it would ask first.",
 "mode": "show",
 "wps": 2.5,
 "lines": [
  "go back",
  "open spotify",
  "empty the trash"
 ],
 "duration": 10.0,
 "recorded": "fastcu.live.session + WhenbigPolicy + Hands on the simulated Mac, scripted model scores, modelled timing (scripts/ui_record_demo.py)",
 "screen": {
  "size": [
   1440,
   900
  ],
  "note": "simulated desktop (a drawing of the test fixture), not a capture of a real Mac",
  "front": "Finder",
  "apps": {
   "Finder": {
    "frame": [
     150,
     66,
     880,
     540
    ],
    "title": "Downloads",
    "running": true,
    "elements": [
     {
      "label": "Back",
      "frame": [
       330,
       79,
       30,
       28
      ]
     },
     {
      "label": "Share",
      "frame": [
       766,
       79,
       30,
       28
      ]
     },
     {
      "label": "Search",
      "frame": [
       808,
       81,
       206,
       24
      ]
     }
    ]
   },
   "TextEdit": {
    "frame": [
     300,
     84,
     760,
     520
    ],
    "title": "Untitled",
    "running": false,
    "elements": []
   },
   "Terminal": {
    "frame": [
     280,
     110,
     720,
     420
    ],
    "title": "Terminal",
    "running": false,
    "elements": []
   },
   "Spotify": {
    "frame": [
     230,
     60,
     960,
     590
    ],
    "title": "Spotify",
    "running": false,
    "elements": []
   }
  }
 },
 "scripted": "",
 "events": [
  {"v": 1, "type": "hello", "t": 0.0, "mode": "show", "engine": "fastcu", "source": "demo"},
  {"v": 1, "type": "state", "t": 0.0, "state": "idle", "prev": null},
  {"v": 1, "type": "state", "t": 0.6, "state": "listening", "prev": "idle"},
  {"v": 1, "type": "command", "t": 1.1, "phase": "start"},
  {"v": 1, "type": "word", "t": 1.1, "i": 0, "text": "go", "revised": false},
  {"v": 1, "type": "step", "t": 1.46, "step": 0, "app": "Finder", "candidates": 58, "capture_ms": 360.0, "rescreen": false},
  {"v": 1, "type": "word", "t": 1.5, "i": 1, "text": "back", "revised": false},
  {"v": 1, "type": "state", "t": 1.503, "state": "thinking", "prev": "listening"},
  {"v": 1, "type": "state", "t": 1.769, "state": "listening", "prev": "thinking"},
  {"v": 1, "type": "action", "t": 1.769, "id": 1, "candidate": "el:back-1", "kind": "element", "tier": "change", "label": "Press Back", "past": "Pressed Back", "would": "Would press Back", "app": "Finder", "rect": [330.0, 79.0, 30.0, 28.0], "words": [0, 1], "trigger": 1, "own": true, "end_signal": null, "who": "2b:act", "mode": "show"},
  {"v": 1, "type": "timing", "t": 1.769, "action": 1, "word_to_action_ms": 269.0, "own": true},
  {"v": 1, "type": "state", "t": 1.769, "state": "acting", "prev": "listening"},
  {"v": 1, "type": "result", "t": 1.769, "action": 1, "status": "dry_run", "label": "Would press Back", "why": "", "reason": "", "ms": 0.0},
  {"v": 1, "type": "state", "t": 1.769, "state": "listening", "prev": "acting"},
  {"v": 1, "type": "command", "t": 2.0, "phase": "end", "utterance": "go back", "stopped": false},
  {"v": 1, "type": "command", "t": 3.6, "phase": "start"},
  {"v": 1, "type": "word", "t": 3.6, "i": 0, "text": "open", "revised": false},
  {"v": 1, "type": "step", "t": 3.96, "step": 0, "app": "Finder", "candidates": 58, "capture_ms": 360.0, "rescreen": false},
  {"v": 1, "type": "word", "t": 4.0, "i": 1, "text": "spotify", "revised": false},
  {"v": 1, "type": "action", "t": 4.003, "id": 2, "candidate": "app:Spotify", "kind": "app", "tier": "look", "label": "Open Spotify", "past": "Opened Spotify", "would": "Would open Spotify", "app": "Spotify", "rect": null, "words": [0, 1], "trigger": 1, "own": true, "end_signal": null, "who": "rule:app", "mode": "show"},
  {"v": 1, "type": "timing", "t": 4.003, "action": 2, "word_to_action_ms": 3.0, "own": true},
  {"v": 1, "type": "state", "t": 4.003, "state": "acting", "prev": "listening"},
  {"v": 1, "type": "result", "t": 4.003, "action": 2, "status": "dry_run", "label": "Would open Spotify", "why": "", "reason": "", "ms": 0.0},
  {"v": 1, "type": "state", "t": 4.003, "state": "listening", "prev": "acting"},
  {"v": 1, "type": "command", "t": 4.5, "phase": "end", "utterance": "open spotify", "stopped": false},
  {"v": 1, "type": "command", "t": 6.1, "phase": "start"},
  {"v": 1, "type": "word", "t": 6.1, "i": 0, "text": "empty", "revised": false},
  {"v": 1, "type": "step", "t": 6.46, "step": 0, "app": "Finder", "candidates": 58, "capture_ms": 360.0, "rescreen": false},
  {"v": 1, "type": "word", "t": 6.5, "i": 1, "text": "the", "revised": false},
  {"v": 1, "type": "word", "t": 6.9, "i": 2, "text": "trash", "revised": false},
  {"v": 1, "type": "state", "t": 6.903, "state": "thinking", "prev": "listening"},
  {"v": 1, "type": "state", "t": 7.169, "state": "listening", "prev": "thinking"},
  {"v": 1, "type": "action", "t": 7.4, "id": 3, "candidate": "menu:finder.finder.empty_trash", "kind": "menu", "tier": "final", "label": "Choose Finder › Empty Trash…", "past": "Chose Finder › Empty Trash…", "would": "Would choose Finder › Empty Trash…", "app": "Finder", "rect": null, "words": [0, 1, 2], "trigger": 2, "own": false, "end_signal": "end_of_speech", "who": "2b:end", "mode": "show"},
  {"v": 1, "type": "timing", "t": 7.4, "action": 3, "word_to_action_ms": 500.0, "own": false},
  {"v": 1, "type": "state", "t": 7.4, "state": "acting", "prev": "listening"},
  {"v": 1, "type": "confirm", "t": 7.4, "id": 1, "action": 3, "what": "Choose Finder › Empty Trash…", "text": null, "reason": "This cannot be undone.", "asked": false},
  {"v": 1, "type": "result", "t": 7.4, "action": 3, "status": "dry_run", "label": "Would choose Finder › Empty Trash…", "why": "", "reason": "", "ms": 0.0},
  {"v": 1, "type": "state", "t": 7.4, "state": "listening", "prev": "acting"},
  {"v": 1, "type": "command", "t": 7.4, "phase": "end", "utterance": "empty the trash", "stopped": false},
  {"v": 1, "type": "state", "t": 9.0, "state": "idle", "prev": "listening"}
 ],
 "log": [
  "  [screen] Finder: 58 candidates (capture 170 ms, encode 190 ms)",
  "   1 go             -> wait  (gate)  [gate closed]  small 3 ms",
  "   2 back           -> el:back-1  (2b:act)  [gate open, 2B: el:back-1, ACTED ON ITS OWN]  small 3 ms  big 266 ms",
  "  [dry_run] press button 'Back'  (0 ms)",
  "  [screen] Finder: 58 candidates (capture 170 ms, encode 190 ms)",
  "   1 open           -> wait  (gate)  [gate closed]  small 3 ms",
  "   2 spotify        -> app:Spotify  (rule:app)  [gate closed, ACTED ON ITS OWN]  small 3 ms",
  "  [dry_run] open -a /Applications/Spotify.app  (0 ms)",
  "  [screen] Finder: 58 candidates (capture 170 ms, encode 190 ms)",
  "   1 empty          -> wait  (gate)  [gate closed]  small 3 ms",
  "   2 the            -> wait  (gate)  [gate closed]  small 3 ms",
  "   3 trash          -> wait  (2b:wait)  [gate open, 2B: menu:finder.finder.empty_trash]  small 3 ms  big 266 ms",
  "   3 trash          -> menu:finder.finder.empty_trash  (2b:end) [end_of_speech, for 'empty the trash']  [gate open, 2B: menu:finder.finder.empty_trash, acted at the end signal (end_of_speech)]",
  "  confirm: menu Finder > Empty Trash… -- irreversible (final tier)?  (dry run: not asked)",
  "  [dry_run] menu Finder > Empty Trash…  (0 ms)"
 ]
},
{
 "v": 1,
 "name": "handoff",
 "short": "Hand-off",
 "title": "Hands off what needs reasoning",
 "blurb": "“plan my week” is not one step on the screen: it needs the online agent. Local only is on (the default), so nothing is sent anywhere and one line says so.",
 "mode": "act",
 "wps": 2.5,
 "lines": [
  "plan my week and book dinner on friday"
 ],
 "duration": 7.0,
 "recorded": "fastcu.live.session + WhenbigPolicy + Hands on the simulated Mac, scripted model scores, modelled timing (scripts/ui_record_demo.py)",
 "screen": {
  "size": [
   1440,
   900
  ],
  "note": "simulated desktop (a drawing of the test fixture), not a capture of a real Mac",
  "front": "Finder",
  "apps": {
   "Finder": {
    "frame": [
     150,
     66,
     880,
     540
    ],
    "title": "Downloads",
    "running": true,
    "elements": [
     {
      "label": "Back",
      "frame": [
       330,
       79,
       30,
       28
      ]
     },
     {
      "label": "Share",
      "frame": [
       766,
       79,
       30,
       28
      ]
     },
     {
      "label": "Search",
      "frame": [
       808,
       81,
       206,
       24
      ]
     }
    ]
   },
   "TextEdit": {
    "frame": [
     300,
     84,
     760,
     520
    ],
    "title": "Untitled",
    "running": false,
    "elements": []
   },
   "Terminal": {
    "frame": [
     280,
     110,
     720,
     420
    ],
    "title": "Terminal",
    "running": false,
    "elements": []
   },
   "Spotify": {
    "frame": [
     230,
     60,
     960,
     590
    ],
    "title": "Spotify",
    "running": false,
    "elements": []
   }
  }
 },
 "scripted": "",
 "events": [
  {"v": 1, "type": "hello", "t": 0.0, "mode": "act", "engine": "fastcu", "source": "demo"},
  {"v": 1, "type": "state", "t": 0.0, "state": "idle", "prev": null},
  {"v": 1, "type": "handoff_mode", "t": 0.0, "mode": "local", "available": true, "label": "claude-opus-5-5 · Anthropic API", "why": ""},
  {"v": 1, "type": "state", "t": 0.6, "state": "listening", "prev": "idle"},
  {"v": 1, "type": "command", "t": 1.1, "phase": "start"},
  {"v": 1, "type": "word", "t": 1.1, "i": 0, "text": "plan", "revised": false},
  {"v": 1, "type": "step", "t": 1.46, "step": 0, "app": "Finder", "candidates": 58, "capture_ms": 360.0, "rescreen": false},
  {"v": 1, "type": "word", "t": 1.5, "i": 1, "text": "my", "revised": false},
  {"v": 1, "type": "word", "t": 1.9, "i": 2, "text": "week", "revised": false},
  {"v": 1, "type": "word", "t": 2.3, "i": 3, "text": "and", "revised": false},
  {"v": 1, "type": "state", "t": 2.3, "state": "thinking", "prev": "listening"},
  {"v": 1, "type": "state", "t": 2.566, "state": "listening", "prev": "thinking"},
  {"v": 1, "type": "state", "t": 2.566, "state": "handed_off", "prev": "listening"},
  {"v": 1, "type": "word", "t": 2.7, "i": 4, "text": "book", "revised": false},
  {"v": 1, "type": "word", "t": 3.1, "i": 5, "text": "dinner", "revised": false},
  {"v": 1, "type": "word", "t": 3.5, "i": 6, "text": "on", "revised": false},
  {"v": 1, "type": "word", "t": 3.9, "i": 7, "text": "friday", "revised": false},
  {"v": 1, "type": "handoff", "t": 4.4, "text": "plan my week and book dinner on friday", "connected": false, "route": "local", "note": "Needs the online agent. Local only is on."},
  {"v": 1, "type": "command", "t": 4.4, "phase": "end", "utterance": "plan my week and book dinner on friday", "stopped": false},
  {"v": 1, "type": "state", "t": 4.4, "state": "listening", "prev": "handed_off"},
  {"v": 1, "type": "state", "t": 6.0, "state": "idle", "prev": "listening"}
 ],
 "log": [
  "  [screen] Finder: 58 candidates (capture 170 ms, encode 190 ms)",
  "   1 plan           -> wait  (gate)  [gate closed]  small 3 ms",
  "   2 my             -> wait  (gate)  [gate closed]  small 3 ms",
  "   3 week           -> wait  (gate)  [gate closed]  small 3 ms",
  "   3 week           -> @handoff  (2b:end) [connective, for 'plan my week']  [gate closed, 2B: wait, @handoff at the end signal (connective)]  big 266 ms",
  "  [hand-off] needs reasoning: the rest of the command goes to the agent",
  "  [hand-off] needs the online agent; local only is on, nothing was sent: 'plan my week and book dinner on friday'"
 ]
},
{
 "v": 1,
 "name": "handoff-act",
 "short": "Online",
 "title": "Online hand-off (scripted model)",
 "blurb": "With the online hand-off on, the request goes to the online model with a screenshot. The capsule shows “Online” and the current step; the work is seen in Finder. Cmd-Delete always asks first, whatever the model does. Here it is confirmed.",
 "mode": "act",
 "wps": 2.5,
 "lines": [
  "clean up the screenshots in this folder"
 ],
 "duration": 20.434,
 "recorded": "fastcu.live.session + WhenbigPolicy + Hands on the simulated Mac, scripted model scores, modelled timing (scripts/ui_record_demo.py)",
 "screen": {
  "size": [
   1440,
   900
  ],
  "note": "simulated desktop (a drawing of the test fixture), not a capture of a real Mac",
  "front": "Finder",
  "apps": {
   "Finder": {
    "frame": [
     150,
     66,
     880,
     540
    ],
    "title": "Downloads",
    "running": true,
    "elements": [
     {
      "label": "Back",
      "frame": [
       330,
       79,
       30,
       28
      ]
     },
     {
      "label": "Share",
      "frame": [
       766,
       79,
       30,
       28
      ]
     },
     {
      "label": "Search",
      "frame": [
       808,
       81,
       206,
       24
      ]
     }
    ]
   },
   "TextEdit": {
    "frame": [
     300,
     84,
     760,
     520
    ],
    "title": "Untitled",
    "running": false,
    "elements": []
   },
   "Terminal": {
    "frame": [
     280,
     110,
     720,
     420
    ],
    "title": "Terminal",
    "running": false,
    "elements": []
   },
   "Spotify": {
    "frame": [
     230,
     60,
     960,
     590
    ],
    "title": "Spotify",
    "running": false,
    "elements": []
   }
  }
 },
 "scripted": "Scripted: the online model here is a fake client answering with fixed turns (no request is made); the agent loop, its gates and the HUD are real.",
 "events": [
  {"v": 1, "type": "hello", "t": 0.0, "mode": "act", "engine": "fastcu", "source": "demo"},
  {"v": 1, "type": "state", "t": 0.0, "state": "idle", "prev": null},
  {"v": 1, "type": "handoff_mode", "t": 0.0, "mode": "online", "available": true, "label": "claude-opus-5-5 · Anthropic API", "why": ""},
  {"v": 1, "type": "state", "t": 0.6, "state": "listening", "prev": "idle"},
  {"v": 1, "type": "command", "t": 1.1, "phase": "start"},
  {"v": 1, "type": "word", "t": 1.1, "i": 0, "text": "clean", "revised": false},
  {"v": 1, "type": "step", "t": 1.46, "step": 0, "app": "Finder", "candidates": 58, "capture_ms": 360.0, "rescreen": false},
  {"v": 1, "type": "word", "t": 1.5, "i": 1, "text": "up", "revised": false},
  {"v": 1, "type": "word", "t": 1.9, "i": 2, "text": "the", "revised": false},
  {"v": 1, "type": "word", "t": 2.3, "i": 3, "text": "screenshots", "revised": false},
  {"v": 1, "type": "word", "t": 2.7, "i": 4, "text": "in", "revised": false},
  {"v": 1, "type": "word", "t": 3.1, "i": 5, "text": "this", "revised": false},
  {"v": 1, "type": "word", "t": 3.5, "i": 6, "text": "folder", "revised": false},
  {"v": 1, "type": "state", "t": 4.0, "state": "thinking", "prev": "listening"},
  {"v": 1, "type": "state", "t": 4.266, "state": "listening", "prev": "thinking"},
  {"v": 1, "type": "state", "t": 4.266, "state": "handed_off", "prev": "listening"},
  {"v": 1, "type": "handoff", "t": 4.266, "text": "clean up the screenshots in this folder", "connected": true, "route": "online", "note": ""},
  {"v": 1, "type": "agent", "t": 4.266, "phase": "start", "label": "claude-opus-5-5 · Anthropic API", "mode": "act", "text": "", "status": null, "steps": 0, "calls": 0, "input_tokens": 0, "output_tokens": 0},
  {"v": 1, "type": "state", "t": 4.266, "state": "acting", "prev": "handed_off"},
  {"v": 1, "type": "agent", "t": 6.666, "phase": "plan", "label": "claude-opus-5-5 · Anthropic API", "mode": "act", "text": "I'll search this folder for screenshots, select them all and move them to the Trash.", "status": null, "steps": 0, "calls": 0, "input_tokens": 0, "output_tokens": 0},
  {"v": 1, "type": "action", "t": 6.666, "id": 1, "candidate": "agent:1", "kind": "agent", "tier": null, "label": "Click in Finder", "past": "Clicked in Finder", "would": "Would click in Finder", "app": "Finder", "rect": [897.0, 79.0, 28.0, 28.0], "words": [], "trigger": null, "own": false, "end_signal": null, "who": "agent", "mode": "act"},
  {"v": 1, "type": "result", "t": 6.706, "action": 1, "status": "done", "label": "Clicked in Finder", "why": "", "reason": "", "ms": 40.0},
  {"v": 1, "type": "action", "t": 9.106, "id": 2, "candidate": "agent:2", "kind": "agent", "tier": null, "label": "Type “Screenshot”", "past": "Typed “Screenshot”", "would": "Would type “Screenshot”", "app": "Finder", "rect": null, "words": [], "trigger": null, "own": false, "end_signal": null, "who": "agent", "mode": "act"},
  {"v": 1, "type": "result", "t": 9.114, "action": 2, "status": "done", "label": "Typed “Screenshot”", "why": "", "reason": "", "ms": 8.0},
  {"v": 1, "type": "action", "t": 9.114, "id": 3, "candidate": "agent:3", "kind": "agent", "tier": null, "label": "Press Return", "past": "Pressed Return", "would": "Would press Return", "app": "Finder", "rect": null, "words": [], "trigger": null, "own": false, "end_signal": null, "who": "agent", "mode": "act"},
  {"v": 1, "type": "result", "t": 9.154, "action": 3, "status": "done", "label": "Pressed Return", "why": "", "reason": "", "ms": 40.0},
  {"v": 1, "type": "action", "t": 11.554, "id": 4, "candidate": "agent:4", "kind": "agent", "tier": null, "label": "Press Cmd+A", "past": "Pressed Cmd+A", "would": "Would press Cmd+A", "app": "Finder", "rect": null, "words": [], "trigger": null, "own": false, "end_signal": null, "who": "agent", "mode": "act"},
  {"v": 1, "type": "result", "t": 11.594, "action": 4, "status": "done", "label": "Pressed Cmd+A", "why": "", "reason": "", "ms": 40.0},
  {"v": 1, "type": "action", "t": 13.994, "id": 5, "candidate": "agent:5", "kind": "agent", "tier": null, "label": "Press Cmd+Delete", "past": "Pressed Cmd+Delete", "would": "Would press Cmd+Delete", "app": "Finder", "rect": null, "words": [], "trigger": null, "own": false, "end_signal": null, "who": "agent", "mode": "act"},
  {"v": 1, "type": "confirm", "t": 13.994, "id": 1, "action": 5, "what": "Press Cmd+Delete", "text": null, "reason": "Cmd-Delete moves the selection to the Trash, or deletes in some apps.", "asked": true},
  {"v": 1, "type": "state", "t": 13.994, "state": "confirming", "prev": "acting"},
  {"v": 1, "type": "confirm_result", "t": 15.394, "id": 1, "answer": "yes"},
  {"v": 1, "type": "state", "t": 15.394, "state": "acting", "prev": "confirming"},
  {"v": 1, "type": "result", "t": 15.434, "action": 5, "status": "done", "label": "Pressed Cmd+Delete", "why": "", "reason": "", "ms": 40.0},
  {"v": 1, "type": "agent", "t": 17.834, "phase": "end", "label": "claude-opus-5-5 · Anthropic API", "mode": "act", "text": "Moved the screenshots in Downloads to the Trash.", "status": "done", "steps": 5, "calls": 5, "input_tokens": 18000, "output_tokens": 450},
  {"v": 1, "type": "state", "t": 17.834, "state": "handed_off", "prev": "acting"},
  {"v": 1, "type": "command", "t": 17.834, "phase": "end", "utterance": "clean up the screenshots in this folder", "stopped": false},
  {"v": 1, "type": "state", "t": 17.834, "state": "listening", "prev": "handed_off"},
  {"v": 1, "type": "state", "t": 19.434, "state": "idle", "prev": "listening"}
 ],
 "log": [
  "  [screen] Finder: 58 candidates (capture 170 ms, encode 190 ms)",
  "   1 clean          -> wait  (gate)  [gate closed]  small 3 ms",
  "   2 up             -> wait  (gate)  [gate closed]  small 3 ms",
  "   3 the            -> wait  (gate)  [gate closed]  small 3 ms",
  "   4 screenshots    -> wait  (gate)  [gate closed]  small 3 ms",
  "   5 in             -> wait  (gate)  [gate closed]  small 3 ms",
  "   6 this           -> wait  (gate)  [gate closed]  small 3 ms",
  "   7 folder         -> wait  (gate)  [gate closed]  small 3 ms",
  "   7 folder         -> @handoff  (2b:end) [end_of_speech, for 'clean up the screenshots in this folder']  [gate closed, 2B: wait, @handoff at the end signal (end_of_speech)]  big 266 ms",
  "  [hand-off] needs reasoning: the rest of the command goes to the agent",
  "  [hand-off] to the online agent (claude-opus-5-5 · Anthropic API; Act): 'clean up the screenshots in this folder'",
  "  [online] claude-opus-5-5 · Anthropic API: Act",
  "  [online] plan: I'll search this folder for screenshots, select them all and move them to the Trash.",
  "  [online] done: Moved the screenshots in Downloads to the Trash.  (5 steps, 5 model calls, tokens in 18000 / out 450)"
 ]
},
{
 "v": 1,
 "name": "handoff-show",
 "short": "Online: Show me",
 "title": "Online hand-off in Show me (scripted model)",
 "blurb": "In Show me the online model's first action is pointed at and nothing is done.",
 "mode": "show",
 "wps": 2.5,
 "lines": [
  "clean up the screenshots in this folder"
 ],
 "duration": 9.266,
 "recorded": "fastcu.live.session + WhenbigPolicy + Hands on the simulated Mac, scripted model scores, modelled timing (scripts/ui_record_demo.py)",
 "screen": {
  "size": [
   1440,
   900
  ],
  "note": "simulated desktop (a drawing of the test fixture), not a capture of a real Mac",
  "front": "Finder",
  "apps": {
   "Finder": {
    "frame": [
     150,
     66,
     880,
     540
    ],
    "title": "Downloads",
    "running": true,
    "elements": [
     {
      "label": "Back",
      "frame": [
       330,
       79,
       30,
       28
      ]
     },
     {
      "label": "Share",
      "frame": [
       766,
       79,
       30,
       28
      ]
     },
     {
      "label": "Search",
      "frame": [
       808,
       81,
       206,
       24
      ]
     }
    ]
   },
   "TextEdit": {
    "frame": [
     300,
     84,
     760,
     520
    ],
    "title": "Untitled",
    "running": false,
    "elements": []
   },
   "Terminal": {
    "frame": [
     280,
     110,
     720,
     420
    ],
    "title": "Terminal",
    "running": false,
    "elements": []
   },
   "Spotify": {
    "frame": [
     230,
     60,
     960,
     590
    ],
    "title": "Spotify",
    "running": false,
    "elements": []
   }
  }
 },
 "scripted": "Scripted: the online model here is a fake client answering with fixed turns (no request is made); the agent loop, its gates and the HUD are real.",
 "events": [
  {"v": 1, "type": "hello", "t": 0.0, "mode": "show", "engine": "fastcu", "source": "demo"},
  {"v": 1, "type": "state", "t": 0.0, "state": "idle", "prev": null},
  {"v": 1, "type": "handoff_mode", "t": 0.0, "mode": "online", "available": true, "label": "claude-opus-5-5 · Anthropic API", "why": ""},
  {"v": 1, "type": "state", "t": 0.6, "state": "listening", "prev": "idle"},
  {"v": 1, "type": "command", "t": 1.1, "phase": "start"},
  {"v": 1, "type": "word", "t": 1.1, "i": 0, "text": "clean", "revised": false},
  {"v": 1, "type": "step", "t": 1.46, "step": 0, "app": "Finder", "candidates": 58, "capture_ms": 360.0, "rescreen": false},
  {"v": 1, "type": "word", "t": 1.5, "i": 1, "text": "up", "revised": false},
  {"v": 1, "type": "word", "t": 1.9, "i": 2, "text": "the", "revised": false},
  {"v": 1, "type": "word", "t": 2.3, "i": 3, "text": "screenshots", "revised": false},
  {"v": 1, "type": "word", "t": 2.7, "i": 4, "text": "in", "revised": false},
  {"v": 1, "type": "word", "t": 3.1, "i": 5, "text": "this", "revised": false},
  {"v": 1, "type": "word", "t": 3.5, "i": 6, "text": "folder", "revised": false},
  {"v": 1, "type": "state", "t": 4.0, "state": "thinking", "prev": "listening"},
  {"v": 1, "type": "state", "t": 4.266, "state": "listening", "prev": "thinking"},
  {"v": 1, "type": "state", "t": 4.266, "state": "handed_off", "prev": "listening"},
  {"v": 1, "type": "handoff", "t": 4.266, "text": "clean up the screenshots in this folder", "connected": true, "route": "online", "note": ""},
  {"v": 1, "type": "agent", "t": 4.266, "phase": "start", "label": "claude-opus-5-5 · Anthropic API", "mode": "show", "text": "", "status": null, "steps": 0, "calls": 0, "input_tokens": 0, "output_tokens": 0},
  {"v": 1, "type": "state", "t": 4.266, "state": "thinking", "prev": "handed_off"},
  {"v": 1, "type": "agent", "t": 6.666, "phase": "plan", "label": "claude-opus-5-5 · Anthropic API", "mode": "show", "text": "I'll search this folder for screenshots, select them all and move them to the Trash.", "status": null, "steps": 0, "calls": 0, "input_tokens": 0, "output_tokens": 0},
  {"v": 1, "type": "action", "t": 6.666, "id": 1, "candidate": "agent:1", "kind": "agent", "tier": null, "label": "Click in Finder", "past": "Clicked in Finder", "would": "Would click in Finder", "app": "Finder", "rect": [897.0, 79.0, 28.0, 28.0], "words": [], "trigger": null, "own": false, "end_signal": null, "who": "agent", "mode": "show"},
  {"v": 1, "type": "state", "t": 6.666, "state": "acting", "prev": "thinking"},
  {"v": 1, "type": "result", "t": 6.666, "action": 1, "status": "dry_run", "label": "Would click in Finder", "why": "", "reason": "", "ms": 0.0},
  {"v": 1, "type": "state", "t": 6.666, "state": "thinking", "prev": "acting"},
  {"v": 1, "type": "agent", "t": 6.666, "phase": "end", "label": "claude-opus-5-5 · Anthropic API", "mode": "show", "text": "Nothing was done. Act lets it run", "status": "shown", "steps": 1, "calls": 1, "input_tokens": 2400, "output_tokens": 90},
  {"v": 1, "type": "state", "t": 6.666, "state": "handed_off", "prev": "thinking"},
  {"v": 1, "type": "command", "t": 6.666, "phase": "end", "utterance": "clean up the screenshots in this folder", "stopped": false},
  {"v": 1, "type": "state", "t": 6.666, "state": "listening", "prev": "handed_off"},
  {"v": 1, "type": "state", "t": 8.266, "state": "idle", "prev": "listening"}
 ],
 "log": [
  "  [screen] Finder: 58 candidates (capture 170 ms, encode 190 ms)",
  "   1 clean          -> wait  (gate)  [gate closed]  small 3 ms",
  "   2 up             -> wait  (gate)  [gate closed]  small 3 ms",
  "   3 the            -> wait  (gate)  [gate closed]  small 3 ms",
  "   4 screenshots    -> wait  (gate)  [gate closed]  small 3 ms",
  "   5 in             -> wait  (gate)  [gate closed]  small 3 ms",
  "   6 this           -> wait  (gate)  [gate closed]  small 3 ms",
  "   7 folder         -> wait  (gate)  [gate closed]  small 3 ms",
  "   7 folder         -> @handoff  (2b:end) [end_of_speech, for 'clean up the screenshots in this folder']  [gate closed, 2B: wait, @handoff at the end signal (end_of_speech)]  big 266 ms",
  "  [hand-off] needs reasoning: the rest of the command goes to the agent",
  "  [hand-off] to the online agent (claude-opus-5-5 · Anthropic API; Show me): 'clean up the screenshots in this folder'",
  "  [online] claude-opus-5-5 · Anthropic API: Show me (plan and first action only)",
  "  [online] plan: I'll search this folder for screenshots, select them all and move them to the Trash.",
  "  [online] shown: Nothing was done. Act lets it run  (1 step, 1 model call, tokens in 2400 / out 90)"
 ]
}
];
