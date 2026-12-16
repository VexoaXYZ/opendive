"""Pickers under test. Register new ones in REGISTRY as "name": "module:Class"."""
import importlib

REGISTRY = {
    "rules": "fastcu.models.rules:RulesPicker",
    "embed-minilm": "fastcu.models.embed:EmbedPicker",
    # --- off-the-shelf models for step 1 (untrained on our data). See docs/models.md.
    # cross-encoder rerankers: one score per (heard words, option) pair
    "ce-minilm-l6": "fastcu.models.ce_minilm:CEMiniLMPicker",
    "gte-reranker-modernbert": "fastcu.models.gte_modernbert:GTEModernBertPicker",
    "bge-reranker-v2-m3": "fastcu.models.bge_v2_m3:BGEv2M3Picker",
    # decision models: read the whole option list, softmax over the options
    "laya": "fastcu.models.laya:LayaPicker",
    "d1-omni-600m": "fastcu.models.d1_omni:D1OmniPicker",              # whole list in one pass
    "d1-omni-600m-c16": "fastcu.models.d1_omni:D1OmniChunkedPicker",   # 16 options per pass, merged
    # GPU-only (FASTCU_DEVICE=mps|cuda): wired, never run on the CPU box
    "d1-3b": "fastcu.models.d1_3b:D1ThreeBPicker",
    "d1-3b-c26": "fastcu.models.d1_3b:D1ThreeBChunkedPicker",
    "d1-2b": "fastcu.models.d1_2b:D1TwoBPicker",
    # instruct LLMs, zero-shot letter readout (the untrained start of the "Jeff" recipe)
    "qwen3-0.6b-letters": "fastcu.models.qwen3_06b:Qwen3_06BPicker",
    "qwen3.5-0.8b-letters": "fastcu.models.qwen35_08b:Qwen35_08BPicker",
    "qwen3.5-4b-letters": "fastcu.models.qwen35_4b:Qwen35_4BPicker",   # GPU-only, never run on the CPU box
}


# Trained checkpoints: "<family>@<run or checkpoint folder>", e.g. "stream@runs/stream-minilm".
# The families live in fastcu/train (imported only when such a name is used).
TRAINED_FAMILIES = ("stream", "bienc", "crossenc")
# Post-trained decision models: "<base>@<run or adapter folder>", e.g. "d1-2b@runs/pt-d1-2b-k32":
# the untrained adapter of <base> with a LoRA adapter from fastcu.posttrain (docs/posttrain.md).
# d1-tiny is the random stand-in of the unit tests.
POSTTRAINED_BASES = ("d1-2b", "d1-omni-600m", "d1-tiny")


def is_posttrained(name: str) -> bool:
    base, at, path = name.partition("@")
    return bool(at) and base in POSTTRAINED_BASES and bool(path)


def is_trained(name: str) -> bool:
    """A trained checkpoint: a fastcu.train family or a fastcu.posttrain adapter."""
    fam, at, path = name.partition("@")
    return bool(at) and bool(path) and (fam in TRAINED_FAMILIES or fam in POSTTRAINED_BASES)


def valid_name(name: str) -> bool:
    return name in REGISTRY or is_trained(name)


def result_stem(name: str) -> str:
    """File-name-safe label for result files (registry names are returned unchanged)."""
    if not is_trained(name):
        return name
    fam, _, path = name.partition("@")
    if is_posttrained(name):
        from fastcu.posttrain.model import label as pt_label
        return pt_label(fam, path)
    from fastcu.train.pickers import label
    return label(fam, path)


def make(name: str, **kw):
    if is_posttrained(name):
        from fastcu.posttrain.model import load_posttrained_picker
        base, _, path = name.partition("@")
        return load_posttrained_picker(base, path, **kw)
    if is_trained(name):
        from fastcu.train.pickers import load_picker
        fam, _, path = name.partition("@")
        return load_picker(fam, path, **kw)
    mod, cls = REGISTRY[name].split(":")
    return getattr(importlib.import_module(mod), cls)(**kw)
