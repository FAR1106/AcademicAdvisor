"""Cleaning and checking of model output.

Qwen3 is a reasoning model. With think=True Ollama returns the reasoning in a separate
field, but the filters here also remove inline <think> blocks so reasoning can never
reach the student whichever way it arrives.
"""
from __future__ import annotations

import html
import re

from shared.utilities import code_key, find_course_codes

_OPEN, _CLOSE = "<think>", "</think>"
_THINK_BLOCK_RE = re.compile(r"<think>.*?</think>", re.S | re.I)
_CONTINUATION_RE = re.compile(r"\n\s*\n(?:Q:|Question:|User:|Student:|Human:|<\|im_start\|>).*", re.S)
_LEADING_LABEL_RE = re.compile(r"^(?:\*\*)?(?:final answer|answer|response|assistant)(?:\*\*)?\s*[:\-]\s*", re.I)


class ThinkFilter:
    """Streaming filter: feed raw content chunks, get back only text outside <think> blocks."""

    def __init__(self) -> None:
        self._buf = ""
        self._in_think = False
        self._started = False

    def feed(self, chunk: str) -> str:
        self._buf += chunk
        out = []
        while self._buf:
            if self._in_think:
                idx = self._buf.lower().find(_CLOSE)
                if idx == -1:
                    # keep a tail that could be the start of the closing tag
                    self._buf = self._buf[-(len(_CLOSE) - 1):]
                    break
                self._buf = self._buf[idx + len(_CLOSE):]
                self._in_think = False
            else:
                low = self._buf.lower()
                idx = low.find(_OPEN)
                if idx != -1:
                    out.append(self._buf[:idx])
                    self._buf = self._buf[idx + len(_OPEN):]
                    self._in_think = True
                    continue
                stray = low.find(_CLOSE)
                if stray != -1:
                    # closing tag without an opening one: everything before it was reasoning
                    out.clear()
                    self._started = False
                    self._buf = self._buf[stray + len(_CLOSE):]
                    continue
                # hold back a possible partial tag at the end
                keep = 0
                for n in range(min(len(_CLOSE) - 1, len(self._buf)), 0, -1):
                    tail = low[-n:]
                    if _OPEN.startswith(tail) or _CLOSE.startswith(tail):
                        keep = n
                        break
                out.append(self._buf[: len(self._buf) - keep])
                self._buf = self._buf[len(self._buf) - keep:]
                break
        text = "".join(out)
        if not self._started:
            text = text.lstrip()
            self._started = bool(text)
        return text

    def flush(self) -> str:
        if self._in_think:
            return ""
        rest, self._buf = self._buf, ""
        return rest if self._started else rest.lstrip()


def clean_answer(text: str | None) -> str:
    """Final answer text: no reasoning blocks, stray tags, role labels or runaway continuations."""
    if not text:
        return ""
    text = _THINK_BLOCK_RE.sub("", text)
    if _CLOSE in text.lower():
        text = re.split(r"</think>", text, flags=re.I)[-1]
    if _OPEN in text.lower():  # unterminated reasoning: nothing after it is an answer
        text = re.split(r"<think>", text, flags=re.I)[0]
    text = text.replace("<|im_end|>", "").replace("<|im_start|>", "")
    text = _CONTINUATION_RE.sub("", text)
    text = _LEADING_LABEL_RE.sub("", text.strip())
    if "&" in text and ";" in text:
        text = html.unescape(text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def check_answer(text: str, done_reason: str | None) -> tuple[bool, str | None, list[str]]:
    """Returns (usable, error, warnings). An unusable answer must be shown as an error, not as text."""
    warnings: list[str] = []
    if not text.strip():
        if done_reason == "length":
            return False, "The model used its whole token budget before giving an answer. Please try again or rephrase.", warnings
        return False, "The model returned an empty response.", warnings
    if done_reason == "length":
        warnings.append("The answer reached the token limit and may be cut off.")
    return True, None, warnings


def ungrounded_codes(answer: str, allowed_keys: set[str]) -> list[str]:
    """Course codes mentioned in the answer that are not among the allowed keys."""
    return [c for c in find_course_codes(answer) if code_key(c) not in allowed_keys]
