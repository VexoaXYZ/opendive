"""OpenAI models on Amazon Bedrock for the hand-off (handoff.provider = "openai-bedrock").

An adapter, not a second loop: `ConverseClient.messages.create(...)` takes and returns the same Anthropic-shaped
messages that fastcu/agent/loop.py already speaks, and translates them to and from boto3's bedrock-runtime
Converse API. The loop's gates, limits, stop handling, ask_user and executor are shared unchanged.

The model protocol (verified with real calls, 2026-12-15, us-east-1, us.openai.gpt-6.1-sol / gpt-6-luna):
  * plain function tools that fastcu defines (FUNCTIONS): click / double_click / right_click(x, y), type(text),
    key(combo), scroll(x, y, direction, amount), wait(seconds), ask_user(action, reason), done(summary).
    They are mapped onto the loop's computer members (left_click, type, key, ...), so one gate list covers both.
  * no screenshot tool: the loop sends a fresh screenshot after every turn that acted (`screenshot_each_turn`).
    Converse refuses an image inside a toolResult for these models ("doesn't support the image field"), so the
    screenshot goes as an image block in the same user message, after the toolResults.
  * coordinates are pixels of the screenshot that was sent; the loop maps them to screen points (`to_points`).
    Measured (scripts/handoff_sim.py, results/handoff-openai-v1/README.md): these models answer in the space of
    the image stretched to multiples of GRID (32) pixels on each side: at 1440x900 a y comes back x928/900
    (3.1 % low on the screen: a 38 px button is missed), at 1600x1000 x1024/1000, at 1280x800 exact. The
    adapter maps them back (`unstretch`), using the size of the latest screenshot it sent.
  * `additionalModelRequestFields={"reasoning": {"effort": EFFORT}}` (the GPT-6 profiles refuse temperature).
  * the model's own content (text, toolUse, reasoning blocks) goes back unchanged: the raw Converse message is
    kept in a `converse_raw` block that the loop ignores and this adapter restores.
  * `done(summary)` alone ends the run (it becomes a text-only answer); `done` next to actions is not run (the
    model is told) and the actions are.
  * content_filtered / guardrail_intervened -> stop_reason "refusal"; malformed output -> an error.
"""
from __future__ import annotations

import base64
import math

from ..live.macos import png_size

EFFORT = "low"                  # reasoning effort; "medium" was slower with no gain on the simulated tasks
READ_TIMEOUT = 60               # seconds per Converse call (botocore read timeout)
COMPUTER = "computer"
GRID = 32                       # the models' image grid (see the docstring)

_XY = {"x": {"type": "integer", "description": "pixels from the left edge of the latest screenshot"},
       "y": {"type": "integer", "description": "pixels from the top edge of the latest screenshot"}}


def _spec(name: str, description: str, props: dict, required: list[str]) -> dict:
    return {"toolSpec": {"name": name, "description": description, "inputSchema": {"json": {
        "type": "object", "properties": props, "required": required, "additionalProperties": False}}}}


FUNCTIONS = [
    _spec("click", "Left-click at (x, y).", dict(_XY), ["x", "y"]),
    _spec("double_click", "Double-click at (x, y) (opens files and folders in the Finder).", dict(_XY), ["x", "y"]),
    _spec("right_click", "Right-click at (x, y).", dict(_XY), ["x", "y"]),
    _spec("type", "Type text with the keyboard into whatever has focus.",
          {"text": {"type": "string"}}, ["text"]),
    _spec("key", "Press one key or key combination, e.g. 'return', 'escape', 'cmd+c', 'cmd+shift+n'.",
          {"combo": {"type": "string"}}, ["combo"]),
    _spec("scroll", "Scroll at (x, y).",
          {**_XY, "direction": {"type": "string", "enum": ["up", "down", "left", "right"]},
           "amount": {"type": "integer", "description": "wheel clicks, 1 to 10"}}, ["x", "y", "direction"]),
    _spec("wait", "Wait for the screen to settle, then get a new screenshot.",
          {"seconds": {"type": "number", "description": "0.5 to 10"}}, ["seconds"]),
    _spec("ask_user", "Ask the Mac's owner to confirm one action before you do it. Call it before anything that "
          "sends or posts, deletes, buys or pays, signs in, changes system settings, or cannot be undone. "
          "Returns 'yes' or 'no'. If the answer is 'no', do not do it and stop.",
          {"action": {"type": "string", "description": "what you are about to do, in a few words"},
           "reason": {"type": "string", "description": "why it needs a yes"}}, ["action", "reason"]),
    _spec("done", "Finish: the request is done, or it cannot be done. One sentence saying what you did, or "
          "honestly why you could not.", {"summary": {"type": "string"}}, ["summary"]),
]
CLICK_FUNCS = {"click": "left_click", "double_click": "double_click", "right_click": "right_click"}

SYSTEM_EXTRA = """

How the tools work here: they are plain functions. There is no screenshot tool: after every turn in which you \
act, fastcu sends a new screenshot of the screen, so look at it before the next step. Coordinates (x, y) are \
pixels of the latest screenshot, origin at the top left. Do one action per turn unless the next one clearly \
does not depend on the screen. When the request is done, call done with one sentence. If it cannot be done \
(the thing is not on the screen, the app is missing, it needs something you do not have), call done and say \
so honestly; do not pretend. When the owner must choose or confirm, call ask_user."""

DONE_ALONE = "Not executed: call done alone, after the other actions have run and you have seen the result."
REFUSALS = ("content_filtered", "guardrail_intervened")
STOPS = {"tool_use": "tool_use", "end_turn": "end_turn", "stop_sequence": "end_turn", "max_tokens": "max_tokens"}


class ModelOutputError(RuntimeError):
    """The model's answer could not be used (malformed output / tool call, context too long)."""


def _get(obj, name, default=None):
    return obj.get(name, default) if isinstance(obj, dict) else getattr(obj, name, default)


def _image(block) -> dict:
    src = _get(block, "source") or {}
    fmt = (_get(src, "media_type") or "image/png").split("/")[-1]
    return {"image": {"format": "jpeg" if fmt == "jpg" else fmt,
                      "source": {"bytes": base64.standard_b64decode(_get(src, "data") or "")}}}


def _result_text(content) -> str:
    if isinstance(content, str):
        return content
    parts = [_get(c, "text") for c in (content or []) if _get(c, "type") == "text"]
    return " ".join(p for p in parts if p) or "OK"


def unstretch(x, y, size):
    """A model coordinate -> pixels of the screenshot of `size` (w, h) that was sent (see GRID)."""
    if not size or x is None or y is None:
        return x, y
    w, h = size
    try:
        return (round(float(x) * w / (math.ceil(w / GRID) * GRID)),
                round(float(y) * h / (math.ceil(h / GRID) * GRID)))
    except (TypeError, ValueError):
        return x, y


def last_image_size(messages: list):
    """(w, h) of the last image in Converse messages (the screenshot the model is answering), or None."""
    for m in reversed(messages):
        for b in reversed(m.get("content") or []):
            if "image" in b:
                return png_size(b["image"]["source"]["bytes"])
    return None


def to_converse(messages: list) -> list:
    """The loop's Anthropic-shaped messages -> Converse messages (every toolUse gets exactly one toolResult)."""
    out, pending = [], []
    for m in messages:
        role, content = _get(m, "role"), _get(m, "content")
        if isinstance(content, str):
            content = [{"type": "text", "text": content}]
        if role == "assistant":
            raw = next((_get(b, "message") for b in content if _get(b, "type") == "converse_raw"), None)
            if raw is None:                                   # not from this adapter: rebuild what we can
                raw = {"role": "assistant", "content": [{"text": _get(b, "text")} for b in content
                                                        if _get(b, "type") == "text" and _get(b, "text")]}
            out.append({"role": "assistant", "content": list(raw["content"])})
            pending = [b["toolUse"]["toolUseId"] for b in raw["content"] if "toolUse" in b]
            continue
        results, rest = [], []
        for b in content:
            t = _get(b, "type")
            if t == "tool_result":
                inner = _get(b, "content")
                results.append({"toolResult": {"toolUseId": _get(b, "tool_use_id"),
                                               "content": [{"text": _result_text(inner)}],
                                               "status": "error" if _get(b, "is_error") else "success"}})
                rest += [_image(c) for c in (inner if isinstance(inner, list) else []) if _get(c, "type") == "image"]
            elif t == "text" and (_get(b, "text") or "").strip():
                rest.append({"text": _get(b, "text")})
            elif t == "image":
                rest.append(_image(b))
        answered = {r["toolResult"]["toolUseId"] for r in results}
        for i in pending:
            if i not in answered:
                results.append({"toolResult": {"toolUseId": i, "content": [{"text": DONE_ALONE}], "status": "error"}})
        pending = []
        out.append({"role": "user", "content": results + rest})
    return out


def _member(name: str, inp: dict, size=None) -> tuple[str, dict, bool]:
    """A function call -> (the loop's tool name, its input, is a computer member)."""
    def xy():
        x, y = inp.get("x"), inp.get("y")
        return list(unstretch(x, y, size)) if x is not None and y is not None else None
    if name in CLICK_FUNCS:
        return CLICK_FUNCS[name], {"coordinate": xy()} if xy() else {}, True
    if name == "type":
        return "type", {"text": str(inp.get("text") or "")}, True
    if name == "key":
        return "key", {"text": str(inp.get("combo") or inp.get("key") or "")}, True
    if name == "scroll":
        d = {"scroll_direction": str(inp.get("direction") or "down"),
             "scroll_amount": max(1, min(int(inp.get("amount") or 3), 10))}
        if xy():
            d["coordinate"] = xy()
        return "scroll", d, True
    if name == "wait":
        return "wait", {"duration": max(0.5, min(float(inp.get("seconds") or 1.0), 10.0))}, True
    if name == "ask_user":
        return "ask_user", {"action": str(inp.get("action") or inp.get("question") or ""),
                            "reason": str(inp.get("reason") or "")}, False
    return name, inp, False                                   # unknown: the loop refuses it


def from_converse(r: dict, size=None) -> dict:
    """A Converse response -> the loop's response shape (content / stop_reason / usage). `size`: the (w, h) of
    the screenshot the model saw last (its coordinates are mapped back to it)."""
    msg = (r.get("output") or {}).get("message") or {"role": "assistant", "content": []}
    reason = r.get("stopReason") or ""
    content, uses, done = [], [], None
    for b in msg.get("content") or []:
        if "text" in b and b["text"].strip():
            content.append({"type": "text", "text": b["text"]})
        elif "toolUse" in b:
            tu = b["toolUse"]
            if tu.get("name") == "done":
                done = str((tu.get("input") or {}).get("summary") or "Finished.")
                continue
            name, inp, computer = _member(tu.get("name") or "", dict(tu.get("input") or {}), size)
            u = {"type": "tool_use", "id": tu.get("toolUseId"), "name": name, "input": inp}
            if computer:
                u["toolset_name"] = COMPUTER
            uses.append(u)
    u = r.get("usage") or {}
    usage = {"input_tokens": int(u.get("inputTokens") or 0), "output_tokens": int(u.get("outputTokens") or 0),
             "cache_read_input_tokens": int(u.get("cacheReadInputTokens") or 0),
             "cache_creation_input_tokens": int(u.get("cacheWriteInputTokens") or 0)}
    if reason in REFUSALS:
        return {"content": content, "stop_reason": "refusal", "stop_details": {"category": reason}, "usage": usage}
    if reason not in STOPS:
        raise ModelOutputError(f"the model's answer could not be used ({reason or 'no stop reason'})")
    if done is not None and not uses:
        return {"content": content + [{"type": "text", "text": done}], "stop_reason": "end_turn", "usage": usage}
    stop = STOPS[reason] if not uses else "tool_use"
    return {"content": content + uses + [{"type": "converse_raw", "message": msg}], "stop_reason": stop,
            "usage": usage}


class ConverseClient:
    """`client.messages.create(model=, max_tokens=, system=, messages=, ...)` over Bedrock's Converse API.
    The loop's `tools` (Claude's computer toolset) are replaced by FUNCTIONS; output_config, cache_control and
    timeout are Anthropic-only and ignored (the botocore read timeout is READ_TIMEOUT)."""

    screenshot_each_turn = True

    def __init__(self, runtime, effort: str = EFFORT):
        self.runtime, self.effort = runtime, effort
        self.messages = self

    @classmethod
    def connect(cls, region: str, effort: str = EFFORT) -> "ConverseClient":
        import boto3
        from botocore.config import Config
        return cls(boto3.client("bedrock-runtime", region_name=region,
                                config=Config(read_timeout=READ_TIMEOUT, retries={"max_attempts": 2,
                                                                                  "mode": "standard"})), effort)

    def create(self, *, model: str, max_tokens: int, system: str, messages: list, **_ignored) -> dict:
        msgs = to_converse(messages)
        r = self.runtime.converse(
            modelId=model, system=[{"text": system + SYSTEM_EXTRA}], messages=msgs,
            toolConfig={"tools": FUNCTIONS, "toolChoice": {"auto": {}}},
            inferenceConfig={"maxTokens": int(max_tokens)},
            additionalModelRequestFields={"reasoning": {"effort": self.effort}})
        return from_converse(r, last_image_size(msgs))
