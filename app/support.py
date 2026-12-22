import os

import httpx


def provider():
    selected = os.getenv("AI_PROVIDER", "auto").strip().lower()
    if selected == "auto":
        return (
            "ollama"
            if os.getenv("TOMATO_OLLAMA")
            else "openai"
            if os.getenv("OPENAI_API_KEY")
            else "local"
        )
    if selected not in ("ollama", "openai", "local", "classifier", "qwen"):
        raise RuntimeError(
            "Choose AI_PROVIDER=auto, ollama, openai, classifier, qwen or local"
        )
    if selected == "openai" and not os.getenv("OPENAI_API_KEY"):
        raise RuntimeError("AI_PROVIDER=openai requires OPENAI_API_KEY")
    return selected


def classify_delay(data):
    if data["stale"]:
        return "stale_location"
    if not data["paid"] and data["status"] == "PLACED":
        return "awaiting_payment"
    if data["status"] == "ACCEPTED":
        return "restaurant_preparation"
    if data["status"] == "READY" and not data["rider"]:
        return "awaiting_rider"
    return "unknown"


def answer(question, data, refresh=None):
    tools = {
        "get_order": lambda: {"status": data["status"], "paid": data["paid"]},
        "get_tracking": lambda: {
            "eta_minutes": data["eta_minutes"],
            "stale": data["stale"],
        },
        "classify_delay": lambda: classify_delay(data),
    }
    mode = "local"
    intent = (
        "delay"
        if any(w in question.lower() for w in ("late", "delay", "why", "slow"))
        else "tracking"
    )
    selected = provider()
    key = os.getenv("OPENAI_API_KEY") if selected == "openai" else None
    local_model = (
        (os.getenv("TOMATO_OLLAMA") or "qwen2.5:7b") if selected == "ollama" else None
    )
    calls = {}
    proposed = None
    if selected in ("classifier", "qwen"):
        from .intent import choose
        from .qwen import MODEL, select_tool, validate_choice

        proposed = select_tool(question) if selected == "qwen" else None
        name = validate_choice(question, proposed) if proposed else None
        mode = "qwen" if name else "classifier"
        name = name or choose(question)
        calls[name] = tools[name]()
        intent = {
            "classify_delay": "delay",
            "get_tracking": "tracking",
            "get_order": "status",
        }[name]
    elif local_model:
        try:
            response = httpx.post(
                os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434").rstrip("/")
                + "/api/chat",
                timeout=60,
                trust_env=False,
                json={
                    "model": local_model,
                    "stream": False,
                    "keep_alive": "10m",
                    "options": {"temperature": 0, "num_ctx": 2048, "num_predict": 80},
                    "messages": [
                        {
                            "role": "system",
                            "content": "Always call exactly one tool. Use get_tracking for arrival time, rider and location. Use classify_delay for delays or why. Use get_order for payment or status. Never write an answer.",
                        },
                        {"role": "user", "content": question},
                    ],
                    "tools": [
                        {
                            "type": "function",
                            "function": {
                                "name": name,
                                "description": description,
                                "parameters": {
                                    "type": "object",
                                    "properties": {},
                                    "required": [],
                                },
                            },
                        }
                        for name, description in zip(
                            tools,
                            [
                                "Read order stage and payment",
                                "Read rider and estimated arrival",
                                "Explain a possible delay from order evidence",
                            ],
                            strict=True,
                        )
                    ],
                },
            )
            name = response.raise_for_status().json()["message"]["tool_calls"][0][
                "function"
            ]["name"]
            calls[name] = tools[name]()
            intent = {
                "get_tracking": "tracking",
                "classify_delay": "delay",
                "get_order": "status",
            }[name]
            mode = "ollama"
        except (httpx.HTTPError, KeyError, IndexError, ValueError, TypeError):
            mode = "fallback"
    elif key:
        try:
            response = httpx.post(
                "https://api.openai.com/v1/chat/completions",
                headers={"Authorization": "Bearer " + key},
                timeout=6,
                json={
                    "model": os.getenv("AI_MODEL", "gpt-4.1-mini"),
                    "messages": [
                        {
                            "role": "system",
                            "content": "Call classify_delay for delay questions, get_tracking for location or ETA, otherwise get_order.",
                        },
                        {"role": "user", "content": question},
                    ],
                    "tools": [
                        {
                            "type": "function",
                            "function": {
                                "name": name,
                                "parameters": {
                                    "type": "object",
                                    "properties": {},
                                    "additionalProperties": False,
                                },
                            },
                        }
                        for name in tools
                    ],
                    "tool_choice": "required",
                },
            )
            name = response.raise_for_status().json()["choices"][0]["message"][
                "tool_calls"
            ][0]["function"]["name"]
            calls[name] = tools[name]()
            intent = {
                "classify_delay": "delay",
                "get_tracking": "tracking",
                "get_order": "status",
            }[name]
            mode = "model"
        except (httpx.HTTPError, KeyError, IndexError, ValueError, TypeError):
            mode = "fallback"
    # A delivery can advance while a local model loads. Render only current facts.
    if refresh is not None:
        data = refresh()
    for name, tool in tools.items():
        calls[name] = tool()
    reason = calls["classify_delay"]
    details = {
        "awaiting_payment": "Payment is still pending.",
        "restaurant_preparation": "The restaurant has accepted your order and has not marked it ready.",
        "stale_location": "The rider's latest position is unavailable.",
        "awaiting_rider": "Your food is ready and a rider has yet to accept.",
        "unknown": "There is no verified delay reason.",
    }
    text = "Order status is " + calls["get_order"]["status"] + "."
    if reason != "awaiting_payment" and (
        intent == "status" or "pay" in question.lower()
    ):
        text += (
            " Payment verified." if data["paid"] else " Payment has not been verified."
        )
    if data.get("remaining_meters") == 0 and data["status"] == "PICKED_UP":
        text += " The rider has reached the drop-off. Delivery confirmation is pending."
    elif (
        intent == "tracking"
        and data["rider"]
        and data["status"] in ("PICKED_UP", "READY")
    ):
        text += (
            " Your rider is on the way."
            if data["status"] == "PICKED_UP"
            else " Your rider is assigned."
        )
        if data.get("remaining_meters") is not None:
            text += f" About {data['remaining_meters']} m remaining."
    eta = calls["get_tracking"]["eta_minutes"]
    if eta:
        text += f" Estimated arrival in {eta} minute{'s' if eta != 1 else ''}."
    elif (
        intent == "tracking"
        and data["status"] not in ("DELIVERED", "CANCELLED")
        and data.get("remaining_meters") != 0
    ):
        text += " A live ETA is unavailable right now."
    if reason != "unknown" or intent == "delay":
        text += " " + details[reason]
    return {
        "answer": text,
        "delay_reason": reason,
        "mode": mode,
        "model": MODEL
        if mode == "qwen"
        else "Tomato NB"
        if mode == "classifier"
        else local_model
        if mode == "ollama"
        else os.getenv("AI_MODEL", "gpt-4.1-mini")
        if mode == "model"
        else None,
        "tools": list(calls),
        **(
            {"model_tool": proposed, "routing_adjusted": proposed != next(iter(calls))}
            if proposed
            else {}
        ),
        "order": data,
    }
