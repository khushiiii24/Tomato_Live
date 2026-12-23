"""CPU-only, on-demand Qwen tool selection. No order data leaves the service."""

import hashlib
import logging
import os
import re
import tempfile
import threading
import time
from pathlib import Path

import httpx

MODEL = "Qwen2.5-0.5B-Instruct Q4_0"
URL = (
    "https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF/resolve/"
    "9217f5db79a29953eb74d5343926648285ec7e67/qwen2.5-0.5b-instruct-q4_0.gguf"
)
SHA = "7671c0c304e6ce5a7fc577bcb12aba01e2c155cc2efd29b2213c95b18edaf6ed"
SIZE = 428730208
_lock = threading.Lock()
_engine = None
_retry = 0.0
PROMPT = """Classify a delivery support message into one topic. Use a single word:
tracking (questions about location, ETA, where or when)
delay (late, slow, stuck or asking why)
payment (payment, status, billing and anything else)"""
LABELS = {"tracking": "get_tracking", "delay": "classify_delay", "payment": "get_order"}


def validate_choice(question, proposed):
    """Resolve explicit domain terms when the small model confuses adjacent tools."""
    words = set(re.findall("[a-z]+", question.lower()))
    if words & {
        "paid",
        "pay",
        "payment",
        "paymentstatus",
        "refund",
        "receipt",
        "charged",
        "bill",
    }:
        return "get_order"
    if words & {"late", "delay", "delayed", "overdue", "stuck", "slow", "taking"}:
        return "classify_delay"
    if words & {
        "eta",
        "where",
        "location",
        "map",
        "track",
        "tracking",
        "arrival",
        "arrive",
        "arrives",
        "when",
        "distance",
    }:
        return "get_tracking"
    if "status" in words:
        return "get_order"
    return proposed


def weights():
    folder = Path(tempfile.gettempdir()) / ("tomato-" + SHA[:16])
    folder.mkdir(mode=0o700, exist_ok=True)
    target = folder / "model.gguf"
    if target.is_file() and target.stat().st_size == SIZE:
        return target
    tmp = folder / f"{os.getpid()}.part"
    digest = hashlib.sha256()
    try:
        with httpx.stream("GET", URL, follow_redirects=True, timeout=25) as response:
            response.raise_for_status()
            with tmp.open("wb") as out:
                for chunk in response.iter_bytes(1024 * 1024):
                    if out.tell() + len(chunk) > SIZE:
                        raise ValueError("Unexpected model size")
                    digest.update(chunk)
                    out.write(chunk)
        if digest.hexdigest() != SHA:
            raise ValueError("Unexpected model digest")
        tmp.replace(target)
        return target
    finally:
        tmp.unlink(missing_ok=True)


def select_tool(question):
    global _engine, _retry
    if not _lock.acquire(timeout=8):
        return None
    try:
        if time.monotonic() < _retry:
            return None
        from llama_cpp import Llama, LlamaGrammar

        if _engine is None:
            _engine = Llama(
                model_path=str(weights()),
                n_ctx=1024,
                n_threads=1,
                n_batch=128,
                verbose=False,
            )
        safe = question.replace("<|", "").replace("|>", "")
        prompt = (
            f"<|im_start|>system\n{PROMPT}<|im_end|>\n"
            "<|im_start|>user\nMessage: Has my card been charged?\nTopic:<|im_end|>\n<|im_start|>assistant\npayment<|im_end|>\n"
            "<|im_start|>user\nMessage: My pizza is late, what happened?\nTopic:<|im_end|>\n<|im_start|>assistant\ndelay<|im_end|>\n"
            "<|im_start|>user\nMessage: Where is the delivery guy?\nTopic:<|im_end|>\n<|im_start|>assistant\ntracking<|im_end|>\n"
            f"<|im_start|>user\nMessage: {safe}\nTopic:<|im_end|>\n<|im_start|>assistant\n"
        )
        result = _engine(
            prompt,
            temperature=0,
            max_tokens=8,
            grammar=LlamaGrammar.from_string(
                'root ::= "tracking" | "delay" | "payment"', verbose=False
            ),
        )
        return LABELS[result["choices"][0]["text"].strip()]
    except (
        httpx.HTTPError,
        ImportError,
        RuntimeError,
        ValueError,
        OSError,
        KeyError,
        IndexError,
        TypeError,
        AssertionError,
    ) as exc:
        _retry = time.monotonic() + 60
        logging.getLogger(__name__).warning(
            "Qwen unavailable: %s %s",
            type(exc).__name__,
            getattr(getattr(exc, "response", None), "status_code", ""),
        )
        return None
    finally:
        _lock.release()
