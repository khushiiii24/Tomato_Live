import pytest

from app.support import provider


def test_providers(monkeypatch):
    for name in ("TOMATO_OLLAMA", "OPENAI_API_KEY", "AI_PROVIDER"):
        monkeypatch.delenv(name, raising=False)
    assert provider() == "local"
    monkeypatch.setenv("AI_PROVIDER", "openai")
    with pytest.raises(RuntimeError):
        provider()
    monkeypatch.setenv("OPENAI_API_KEY", "fixture")
    assert provider() == "openai"
    monkeypatch.setenv("AI_PROVIDER", "ollama")
    assert provider() == "ollama"
    monkeypatch.setenv("AI_PROVIDER", "misspelled")
    with pytest.raises(RuntimeError):
        provider()


def test_classifier_tools(monkeypatch):
    from app.support import answer

    monkeypatch.setenv("AI_PROVIDER", "classifier")
    data = {
        "status": "PLACED",
        "paid": True,
        "rider": None,
        "eta_minutes": None,
        "stale": False,
    }
    for q, tool in [
        ("Where is my order?", "get_tracking"),
        ("Why is it late?", "classify_delay"),
        ("Did I pay?", "get_order"),
    ]:
        result = answer(q, data)
        assert result["tools"][0] == tool
        assert result["mode"] == "classifier"
        assert result["delay_reason"] == "unknown"
        assert "PLACED" in result["answer"]


def test_qwen_uses_refreshed_facts_and_falls_back(monkeypatch):
    from app import qwen
    from app.support import answer

    monkeypatch.setenv("AI_PROVIDER", "qwen")
    old = {
        "id": "one",
        "status": "PLACED",
        "paid": False,
        "rider": None,
        "eta_minutes": None,
        "stale": False,
    }
    current = {**old, "paid": True, "status": "ACCEPTED"}
    monkeypatch.setattr(qwen, "select_tool", lambda _: "classify_delay")
    result = answer("Why is it late?", old, lambda: current)
    assert result["mode"] == "qwen" and result["tools"][0] == "classify_delay"
    assert result["delay_reason"] == "restaurant_preparation"
    assert "ACCEPTED" in result["answer"] and "PLACED" not in result["answer"]
    monkeypatch.setattr(qwen, "select_tool", lambda _: None)
    fallback = answer("Where is my order?", old)
    assert fallback["mode"] == "classifier" and fallback["model"] == "Tomato NB"
    assert fallback["tools"][0] == "get_tracking"


def test_corrupt_weights_are_rejected(tmp_path, monkeypatch):
    import contextlib

    from app import qwen

    class BadResponse:
        def raise_for_status(self):
            return None

        def iter_bytes(self, _size):
            yield b"broken"

    monkeypatch.setattr(qwen.tempfile, "gettempdir", lambda: str(tmp_path))
    monkeypatch.setattr(
        qwen.httpx,
        "stream",
        lambda *args, **kwargs: contextlib.nullcontext(BadResponse()),
    )
    with pytest.raises(ValueError, match="digest"):
        qwen.weights()
    assert not list(tmp_path.rglob("*.gguf")) and not list(tmp_path.rglob("*.part"))
