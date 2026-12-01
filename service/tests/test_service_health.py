"""Health из узла состояния сервиса."""

from __future__ import annotations

import threading
from datetime import datetime, timedelta, timezone
from typing import Iterator

from ostis_ui_assistant.config import Settings
from ostis_ui_assistant.knowledge.service import KnowledgeService
from ostis_ui_assistant.llm.base import LLMStats, WarmupResult
from ostis_ui_assistant.sc import service_state
from ostis_ui_assistant.sc.service_state import CONTRACT_VERSION, ServiceState


class DummyBackend:
    model = "dummy"

    def __init__(self) -> None:
        self.calls = 0

    def chat(
        self, messages: list[dict[str, str]], *, max_tokens: int | None = None
    ) -> Iterator[str]:
        self.calls += 1
        yield "Ответ."

    @property
    def last_stats(self) -> LLMStats:
        return LLMStats()

    def health(self) -> bool:
        return True

    def loaded(self) -> bool:
        return True

    def warmup(self) -> WarmupResult:
        return WarmupResult(loaded=True, duration_ms=42.0)


class ColdBackend(DummyBackend):
    def __init__(self) -> None:
        super().__init__()
        self.is_loaded = False
        self.warmups = 0

    def loaded(self) -> bool:
        return self.is_loaded

    def warmup(self) -> WarmupResult:
        self.warmups += 1
        self.is_loaded = True
        return WarmupResult(loaded=True, duration_ms=10.0)


class BlockingWarmupBackend(DummyBackend):
    def __init__(self) -> None:
        super().__init__()
        self.started = threading.Event()
        self.release = threading.Event()

    def warmup(self) -> WarmupResult:
        self.started.set()
        self.release.wait(timeout=2)
        return WarmupResult(loaded=True, duration_ms=5.0)


def _state_with(settings: Settings, state: str, *, knowledge_source: str = "kb") -> ServiceState:
    """Сервисный узел в заданном состоянии (без живого sc-подключения)."""
    instance = ServiceState(settings)
    instance._state = {
        "instance_id": instance.instance_id,
        "state": state,
        "heartbeat_at": service_state.now_iso(),
        "model": "qwen3.5:4b",
        "backend": "ollama",
        "prompt_version": "v4",
        "pack_version": "2026-11-18T00:00:00Z",
        "knowledge_source": knowledge_source,
        "contract_version": CONTRACT_VERSION,
        "queue_capacity": 16,
        "queue_size": 0,
        "active_requests": 0,
        "pid": "0",
        "host": "test",
    }
    return instance


def test_health_from_service_node_ready(settings: Settings) -> None:
    """Агент запущен, сообщений нет: состояние берётся из узла сервиса."""
    state = _state_with(settings, "ready")
    service = KnowledgeService(
        settings.model_copy(update={"knowledge_source": "fallback"}),
        backend=DummyBackend(),
        state=state,
    )

    health = service.health()

    assert health["agentAlive"] is True
    assert health["state"] == "ready"
    assert health["model"] == "qwen3.5:4b"
    assert health["packVersion"] == "2026-11-18T00:00:00Z"
    assert health["promptVersion"] == "v4"
    assert health["knowledgeSource"] == "kb"
    assert health["queueDepth"] == 0
    assert health["contractVersion"] == CONTRACT_VERSION
    assert health["timeouts"]["llmTimeoutS"] == 300.0
    assert health["timeouts"]["dialogClientTimeoutS"] == 350.0


def test_health_agent_stopped_or_heartbeat_stale(settings: Settings) -> None:
    """Остановленный агент или протухший heartbeat → agentAlive=false."""
    stopped = _state_with(settings, "stopped")
    service_stopped = KnowledgeService(
        settings.model_copy(update={"knowledge_source": "fallback"}),
        backend=DummyBackend(),
        state=stopped,
    )
    assert service_stopped.health()["agentAlive"] is False

    stale = _state_with(settings, "ready")
    stale._state["heartbeat_at"] = (
        datetime.now(timezone.utc) - timedelta(seconds=120)
    ).isoformat().replace("+00:00", "Z")
    service_stale = KnowledgeService(
        settings.model_copy(update={"knowledge_source": "fallback"}),
        backend=DummyBackend(),
        state=stale,
    )
    assert service_stale.health()["agentAlive"] is False


def test_health_state_busy_when_queue_overflowed(settings: Settings) -> None:
    busy = _state_with(settings, "busy")
    busy._state["queue_size"] = 16
    service_busy = KnowledgeService(
        settings.model_copy(update={"knowledge_source": "fallback"}),
        backend=DummyBackend(),
        state=busy,
    )
    assert service_busy.health()["state"] == "busy"
    assert service_busy.health()["queueDepth"] == 16


def test_health_without_state_uses_settings_defaults(settings: Settings) -> None:
    service = KnowledgeService(
        settings.model_copy(update={"knowledge_source": "fallback"}),
        backend=DummyBackend(),
        state=None,
    )
    health = service.health()
    assert health["agentAlive"] is False
    assert health["state"] == "starting"
    assert (
        health["timeouts"]["dialogClientTimeoutS"] > health["timeouts"]["llmTimeoutS"]
    )


def test_health_reports_warmup_ready(settings: Settings) -> None:
    service = KnowledgeService(
        settings.model_copy(update={"knowledge_source": "fallback"}),
        backend=DummyBackend(),
        state=None,
    )
    service.start_warmup()
    service.wait_warmup(timeout=1)

    health = service.health()

    assert health["llm"]["warmup"] == "ready"
    assert health["llm"]["loaded"] is True
    assert health["llm"]["warmupMs"] == 42.0
    assert health["modelLoading"] is False


def test_health_reports_model_loading_before_warmup_finishes(settings: Settings) -> None:
    backend = BlockingWarmupBackend()
    service = KnowledgeService(
        settings.model_copy(update={"knowledge_source": "fallback"}),
        backend=backend,
        state=None,
    )
    service.start_warmup()
    assert backend.started.wait(timeout=1)

    loading = service.health()
    assert loading["llm"]["warmup"] == "loading"
    assert loading["llm"]["loaded"] is False
    assert loading["modelLoading"] is True

    backend.release.set()
    service.wait_warmup(timeout=1)
    assert service.health()["llm"]["warmup"] == "ready"


def test_ensure_warm_reloads_model_after_idle_unload(settings: Settings) -> None:
    backend = ColdBackend()
    service = KnowledgeService(
        settings.model_copy(update={"knowledge_source": "fallback"}),
        backend=backend,
        state=None,
    )
    service.start_warmup()
    service.wait_warmup(timeout=1)
    assert backend.warmups == 1

    # Ollama выгрузила модель после LLM_KEEP_ALIVE: следующий вопрос
    # должен прогреть её до старта llm_timeout_s, а не упасть по таймауту.
    backend.is_loaded = False
    status = service.ensure_warm(timeout=1)

    assert backend.warmups == 2
    assert status["state"] == "ready"
    assert status["loaded"] is True


def test_warmup_disabled_is_not_loading(settings: Settings) -> None:
    service = KnowledgeService(
        settings.model_copy(
            update={"knowledge_source": "fallback", "llm_warmup_enabled": False}
        ),
        backend=DummyBackend(),
        state=None,
    )
    service.start_warmup()
    service.wait_warmup(timeout=1)

    health = service.health()
    assert health["llm"]["warmup"] == "disabled"
    assert health["modelLoading"] is False


def test_session_started_at_uses_service_state(settings: Settings) -> None:
    state = ServiceState(settings)
    state._state = {"started_at": "2026-12-01T16:00:00Z"}
    service = KnowledgeService(
        settings.model_copy(update={"knowledge_source": "fallback"}),
        backend=DummyBackend(),
        state=state,
    )
    try:
        assert service.session_started_at == "2026-12-01T16:00:00Z"
    finally:
        service.close()
