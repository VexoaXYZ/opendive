"""Pytest startup hooks for Windows compatibility.

Pre-imports torch, huggingface_hub, and transformers (including MoonshineStreaming)
on Windows before any macOS/Linux-simulation test monkeypatches sys.platform,
which would otherwise cause platform-gated lazy imports to initialize under a spoofed OS.
"""
import sys

if sys.platform == "win32":
    for _mod in ("torch", "huggingface_hub", "transformers"):
        try:
            __import__(_mod)
        except ImportError:
            pass
    try:
        from transformers import MoonshineStreamingForConditionalGeneration  # noqa: F401
    except Exception:
        pass
