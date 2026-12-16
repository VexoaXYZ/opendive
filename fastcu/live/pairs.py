"""Model pairs for the whenbig policy: a small model (gate + shortlist) and the 2B adapter trained
behind it, with the saved rows and the dev-fitted settings that belong to them.

Each pair names: the training set whose DEV split its thresholds are fitted on, the checkpoints, the
saved decision rows (dev: for fitting; real-v1 test: scored only), the settings file written by
scripts/whenbig_live_settings.py and the cache of leftover-word rows for the end-to-end replay.
"""
from __future__ import annotations

import os

DEFAULT_PAIR = "v3a"          # the pair the live harness uses (owner's choice 2026-12-14, with eagerness "eager")
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_S3 = os.environ.get("FASTCU_S3", "s3://YOUR-BUCKET/fastcu")   # only for uploading new weights

_V3A = "results/v3-train/v3a"
_V3B = "results/v3-train/v3b"
PAIRS: dict[str, dict] = {
    # the first whenbig pair (trained on pilot-v2, 3 dense apps); the live default until 2026-12-14
    "v2": {
        "train": "data/train/pilot-v2",
        "small_ckpt": "runs/rc-v2-bienc-s13",
        "adapter": "results/whenbig-v1/wb-d1-2b-v1/run/best",
        "small_dev": "results/pilot-v2-check/runs/rc-v2-bienc-s13/rc-v2-bienc-s13.dev.decisions.jsonl",
        "small_test": "results/pilot-v2-check/runs/rc-v2-bienc-s13/bienc-rc-v2-bienc-s13-test.decisions.jsonl",
        "big_dev": {32: "results/whenbig-v1/wb-d1-2b-v1/dev-v2/d1-2b-wb-d1-2b-v1-dev.decisions.jsonl",
                    16: "results/whenfast-v1/wf-omni-v1/2b-dev-k16/d1-2b-run-dev.decisions.jsonl"},
        "big_test": {32: "results/whenbig-v1/wb-d1-2b-v1/test-v2/d1-2b-wb-d1-2b-v1-test.decisions.jsonl",
                     16: "results/whenfast-v1/wf-omni-v1/2b-test-k16/d1-2b-run-test.decisions.jsonl"},
        "settings": "fastcu/live/whenbig_settings.json",
        "live_text": None,          # no live-text settings: --live-text only with --text-start hold
        "small_s3": f"{_S3}/small/rc-v2-bienc-s13/best/",
        "adapter_s3": f"{_S3}/adapters/whenbig-v1/20261208-160634-c1c9/best/",
        # weight files that are not in git -> sha256 (fastcu/live/weights.py fetches and checks them)
        "weights": {
            "runs/rc-v2-bienc-s13/best/model.pt": "77f8c8a97cf07ebae691ff0a41b45ec6d79ac058e5731a3154835e1ba4f8a21d",
            "runs/rc-v2-bienc-s13/best/config.yaml": "02a32b73f0a88a96f6e4426947f5bb9c54dfff852a2318eec5c0ad145b44328c",
            "runs/rc-v2-bienc-s13/best/meta.json": "ddd5215812a28ff7490f74f2920bfd6cfd50562e23331b536ed98d4ea3f11306",
            "results/whenbig-v1/wb-d1-2b-v1/run/best/adapter_model.safetensors":
                "c9729a102fe33a8c18e44df6047b5079f6451a6279c4ae78f62991c09b6583bc",
        },
        "leftovers": "results/live-leftovers-v1",
    },
    # pilot-v3 (all 8 screens dense, colloquial wordings, filler-none): scripts/aws_jobs/v3.sh v3a
    "v3a": {
        "train": "data/train/pilot-v3",
        "small_ckpt": "runs/rc-v3-bienc-s13",
        "adapter": f"{_V3A}/run/best",
        "small_dev": f"{_V3A}/small/bienc-rc-v3-bienc-s13-dev.decisions.jsonl",
        "small_test": f"{_V3A}/small/bienc-rc-v3-bienc-s13-test.decisions.jsonl",
        "big_dev": {32: f"{_V3A}/2b-dev-k32/d1-2b-v3a-dev.decisions.jsonl",
                    16: f"{_V3A}/2b-dev-k16/d1-2b-v3a-dev.decisions.jsonl"},
        "big_test": {32: f"{_V3A}/2b-test-k32/d1-2b-v3a-test.decisions.jsonl",
                     16: f"{_V3A}/2b-test-k16/d1-2b-v3a-test.decisions.jsonl"},
        "settings": "fastcu/live/whenbig_settings-v3a.json",
        # live text START thresholds etc. (scripts/live_text_settings.py, pilot-v3 dev); v2 has none
        "live_text": "fastcu/live/livetext_settings-v3a.json",
        "small_s3": f"{_S3}/small/rc-v3-bienc-s13/best/",
        "adapter_s3": f"{_S3}/adapters/v3-train/20261214-004238-2b03/best/",
        "weights": {
            "runs/rc-v3-bienc-s13/best/model.pt": "97c0c180f67a2d809b442cb79858f0920f54733dbeb8fd897b63819138ec34cd",
            "runs/rc-v3-bienc-s13/best/config.yaml": "d814f916582440ee59a5a4dd17d9103044fdae8c32c4aa6b9333e09c23febfd7",
            "runs/rc-v3-bienc-s13/best/meta.json": "160acfa83cc553cc02a1602081fff3ab2551ad44ec1624edcc0ef5f0dfd80788",
            "results/v3-train/v3a/run/best/adapter_model.safetensors":
                "46dbee66034252de6867eb5800e8a28a9930c0433a2096a63ad1680d663a7dbf",
        },
        "leftovers": "results/live-leftovers-v3a",
    },
    # pilot-v3 + pilot-v3t (long dictation, connectives inside text, text then a command, Send message vs Type
    # text; scripts/typing_merge.py -> data/train/pilot-v3b): scripts/aws_jobs/v3.sh v3b, job 20261214-233431-f642.
    # Registered 2026-12-15, NOT the default (results/v3-train/README-v3b.md). Switching = DEFAULT_PAIR = "v3b".
    "v3b": {
        "train": "data/train/pilot-v3b",
        "small_ckpt": "runs/rc-v3b-bienc-s13",
        "adapter": f"{_V3B}/run/best",
        "small_dev": f"{_V3B}/small/bienc-rc-v3b-bienc-s13-dev.decisions.jsonl",
        "small_test": f"{_V3B}/small/bienc-rc-v3b-bienc-s13-test.decisions.jsonl",
        "big_dev": {32: f"{_V3B}/2b-dev-k32/d1-2b-v3b-dev.decisions.jsonl",
                    16: f"{_V3B}/2b-dev-k16/d1-2b-v3b-dev.decisions.jsonl"},
        "big_test": {32: f"{_V3B}/2b-test-k32/d1-2b-v3b-test.decisions.jsonl",
                     16: f"{_V3B}/2b-test-k16/d1-2b-v3b-test.decisions.jsonl"},
        "settings": "fastcu/live/whenbig_settings-v3b.json",
        "live_text": "fastcu/live/livetext_settings-v3b.json",
        "small_s3": f"{_S3}/small/rc-v3b-bienc-s13/best/",
        "adapter_s3": f"{_S3}/adapters/v3-train/20261214-233431-f642/best/",
        "weights": {
            "runs/rc-v3b-bienc-s13/best/model.pt": "4ab1e11a3941eda09a16f4b7f24493a4921d38142e30ec36b6c8f0cdb3cca473",
            "runs/rc-v3b-bienc-s13/best/config.yaml": "92594df0a0be91af9b3b25637be555785d706f6933b16d2d2f4b376484cc083c",
            "runs/rc-v3b-bienc-s13/best/meta.json": "86596904bc4a9cdf84528e5ab95a8703168b9f0d726d510d83e896166b49d088",
            "results/v3-train/v3b/run/best/adapter_model.safetensors":
                "e2094af9cdecc4793a752731a0a21c1c9e27067da1474e9c8f2503a6c264c0c4",
        },
        "leftovers": "results/live-leftovers-v3b",
        "blind_eval": "results/blind-eval/be2",     # its own blind-v1 job (be1 scored v2 and v3a)
    },
}


# Learned slot fillers (fastcu/slots span models): fetched and checked by fastcu/live/weights.py like the pairs.
# Every file of the checkpoint folder is listed (none is in git). DEFAULT_SLOTS is the one fastcu/live/slots.py
# DEFAULT_LEARNED points at; the others are fetched on request (python -m fastcu.live.weights --slots slots-v1).
DEFAULT_SLOTS = "slots-v2"
SLOT_FILLERS: dict[str, dict] = {
    # MiniLM-L6 span model, results/slots-v1 (pilot-v1 + pilot-v2 + synth); the default until 2026-12-14
    "slots-v1": {
        "path": "runs/slots-v1/final",
        "s3": f"{_S3}/slots/slots-v1/",
        "weights": {
            "runs/slots-v1/final/encoder/model.safetensors":
                "c7fe69f302a50e728a79e5d0dcb8d47918ca2d0dd56ff2a25d2a244c60f909aa",
            "runs/slots-v1/final/encoder/tokenizer.json":
                "2fc687b11de0bc1b3d8348f92e3b49ef1089a621506c7661fbf3248fcd54947e",
            "runs/slots-v1/final/encoder/config.json":
                "a943dbd2802d532f014aebb2712d94f45cfe3193146d62bb6ac5218db72ea096",
            "runs/slots-v1/final/encoder/tokenizer_config.json":
                "872b6936be955bc3aea75ed599264d865626d68feede7e58b01e378e6332bd74",
            "runs/slots-v1/final/head.pt": "a0c4fd5908e28ba7af12cc3644448ed1e861a8a869037b352e5bf7e2fa084e1b",
            "runs/slots-v1/final/meta.json": "84feca8755659cf011db3d3f8d97a58fe4c077a8e52eac1b40fb21e5dab54ce1",
            "runs/slots-v1/final/selected.json": "95dfbdb521815892f81bbeab2ed49dfce8a74447fbcac941d49a9d450fb5e9ef",
        },
    },
    # + pilot-v3 + pilot-v3t (results/typing-data-v1, "t3-swap-s29"); the default since 2026-12-14
    "slots-v2": {
        "path": "runs/slots-v2/final",
        "s3": f"{_S3}/slots/slots-v2/",
        "weights": {
            "runs/slots-v2/final/encoder/model.safetensors":
                "7f5e235375259ac4ee458ddd927e0b46b20ca55d4b78ff5401a0ebbda7d6e299",
            "runs/slots-v2/final/encoder/tokenizer.json":
                "2fc687b11de0bc1b3d8348f92e3b49ef1089a621506c7661fbf3248fcd54947e",
            "runs/slots-v2/final/encoder/config.json":
                "a943dbd2802d532f014aebb2712d94f45cfe3193146d62bb6ac5218db72ea096",
            "runs/slots-v2/final/encoder/tokenizer_config.json":
                "872b6936be955bc3aea75ed599264d865626d68feede7e58b01e378e6332bd74",
            "runs/slots-v2/final/head.pt": "290176419ace9fc38710e45382ea29fd9a5babbbb38f21b35e5f382f3073ba10",
            "runs/slots-v2/final/meta.json": "dc9a66e92438e6f392f8bd9502d8e04cd91207b34e351bb5e9ae2d34cf5f72c2",
            "runs/slots-v2/final/selected.json": "3018d9ec368fbfaf1a898cbe530e26068ecabf51d6557dcf41bff2491f39cd65",
            "runs/slots-v2/final/train_done.json": "df97403edaa81c452b712122994c1c9446f7487cdd9bd4ab45e32b38a7ef5d12",
        },
    },
}


def slot_filler(name: str = DEFAULT_SLOTS) -> dict:
    if name not in SLOT_FILLERS:
        raise ValueError(f"unknown slot filler {name!r}; known: {sorted(SLOT_FILLERS)}")
    return SLOT_FILLERS[name]


def slot_filler_for_path(path: str | None) -> str | None:
    """The registered slot filler whose checkpoint folder is `path` (relative to the repo or absolute), or None."""
    if not path or path == "none":
        return None
    p = os.path.normpath(os.path.join(ROOT, path))
    return next((n for n, s in SLOT_FILLERS.items() if os.path.normpath(os.path.join(ROOT, s["path"])) == p), None)


def pair(name: str = DEFAULT_PAIR) -> dict:
    if name not in PAIRS:
        raise ValueError(f"unknown model pair {name!r}; known: {sorted(PAIRS)}")
    return PAIRS[name]


TEST_SETS = {"real-v1": "data/golden/real-v1", "blind-v1": "data/golden/blind-v1"}
BLIND_EVAL = "results/blind-eval/be1"          # scripts/aws_jobs/blind_eval.sh: v2 and v3a on blind-v1 (a pair's "blind_eval": its own job)


def test_rows(name: str = DEFAULT_PAIR, test_set: str = "real-v1", options: int = 16) -> dict:
    """Where a pair's saved rows on a test set are: {"test", "small", "big", "leftovers"}."""
    p = pair(name)
    if test_set not in TEST_SETS:
        raise ValueError(f"unknown test set {test_set!r}; known: {sorted(TEST_SETS)}")
    if test_set == "real-v1":
        return {"test": TEST_SETS[test_set], "small": p["small_test"], "big": p["big_test"][options],
                "leftovers": p["leftovers"]}
    small = os.path.basename(p["small_ckpt"])
    be = p.get("blind_eval", BLIND_EVAL)
    return {"test": TEST_SETS[test_set],
            "small": f"{be}/{name}/small/bienc-{small}-test.decisions.jsonl",
            "big": f"{be}/{name}/2b-k{options}/d1-2b-run-test.decisions.jsonl",
            "leftovers": f"results/live-leftovers-{test_set}-{name}"}


def settings_path(name: str = DEFAULT_PAIR) -> str:
    """The pair's dev-fitted settings file (absolute: it ships inside the package)."""
    return os.path.join(ROOT, pair(name)["settings"])


def live_text_settings_path(name: str = DEFAULT_PAIR) -> str | None:
    """The pair's dev-fitted live-text settings file (fastcu.livetext), or None: a pair without one cannot
    use --live-text with the fitted START (only with the hold-point start, --text-start hold)."""
    p = pair(name).get("live_text")
    return os.path.join(ROOT, p) if p else None
