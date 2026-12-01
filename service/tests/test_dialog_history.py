"""T9: история диалога в промпте, анафора и независимость бюджета знаний."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Iterator
from unittest.mock import MagicMock

from ostis_ui_assistant.agents import worker as worker_module
from ostis_ui_assistant.agents.worker import DialogJob, DialogWorker
from ostis_ui_assistant.config import Settings
from ostis_ui_assistant.knowledge.history import messages_since, prepare_history
from ostis_ui_assistant.knowledge.render import (
    FEW_SHOT,
    HISTORY_INSTRUCTION,
    HISTORY_TOKEN_BUDGET,
    HISTORY_TRUNCATION_MARKER,
    build_messages,
    fit_history,
)
from ostis_ui_assistant.knowledge.service import KnowledgeService
from ostis_ui_assistant.llm.base import LLMStats


class CapturingBackend:
    model = "dummy"

    def __init__(self) -> None:
        self.messages: list[dict[str, str]] = []

    def chat(
        self, messages: list[dict[str, str]], *, max_tokens: int | None = None
    ) -> Iterator[str]:
        self.messages = [dict(message) for message in messages]
        has_referent = any(
            message["content"] == "что такое concept_ui_text_field?"
            for message in messages
        )
        answer = (
            "Свойства concept_ui_text_field: text_value."
            if has_referent
            else "Не могу определить, о чём речь."
        )
        yield answer

    @property
    def last_stats(self) -> LLMStats:
        return LLMStats()

    def health(self) -> bool:
        return True


def _message(index: int, *, role: str = "user") -> dict[str, str]:
    return {
        "id": f"m{index}",
        "role": role,
        "text": f"сообщение {index}",
        "state": "done",
        "code": "ok",
    }


def test_prepare_history_limits_and_excludes_current_and_pending() -> None:
    messages = [
        _message(index, role="user" if index % 2 else "assistant")
        for index in range(8)
    ]
    messages.append(
        {
            "id": "pending",
            "role": "assistant",
            "text": "ещё генерируется",
            "state": "done",
            "code": "pending",
        }
    )
    messages.append({**_message(99), "state": "error", "code": "internal"})
    current = {**_message(100), "text": "текущий вопрос"}

    result = prepare_history(
        [*messages, current], 6, exclude_ids={current["id"]}
    )

    assert [item["content"] for item in result] == [
        f"сообщение {index}" for index in range(2, 8)
    ]
    assert all(item["content"] != current["text"] for item in result)
    assert prepare_history(messages, 0) == []


def test_prepare_history_accepts_already_prepared_turns() -> None:
    """Воркер готовит историю, сервис готовит её повторно — она не должна исчезать."""
    raw = [_message(1), _message(2, role="assistant")]
    prepared = prepare_history(raw, 6)

    assert prepared == [
        {"role": "user", "content": "сообщение 1"},
        {"role": "assistant", "content": "сообщение 2"},
    ]
    assert prepare_history(prepared, 6) == prepared


def test_prepared_history_reaches_prompt(settings: Settings) -> None:
    backend = CapturingBackend()
    service = KnowledgeService(
        settings.model_copy(update={"knowledge_source": "fallback"}), backend=backend
    )
    prepared = prepare_history(
        [
            {**_message(1), "text": "что такое concept_ui_text_field?"},
            {
                **_message(2, role="assistant"),
                "text": "concept_ui_text_field — поле ввода текста.",
            },
        ],
        6,
    )
    try:
        result = service.answer("какие у него свойства?", history=prepared)
    finally:
        service.close()

    assert result.history_messages == 2
    assert "concept_ui_text_field" in result.text


def test_worker_history_reaches_real_service(
    settings: Settings, monkeypatch
) -> None:
    """Реальный путь воркер → сервис: подготовленная история не теряется."""
    backend = CapturingBackend()
    service = KnowledgeService(
        settings.model_copy(update={"knowledge_source": "fallback"}), backend=backend
    )
    raw_history = [
        {
            "scAddr": 1,
            "role": "user",
            "text": "что такое concept_ui_text_field?",
            "state": "done",
            "code": "ok",
            "createdAt": "2999-01-01T00:00:00Z",
        },
        {
            "scAddr": 2,
            "role": "assistant",
            "text": "concept_ui_text_field — поле ввода текста.",
            "state": "done",
            "code": "ok",
            "createdAt": "2999-01-01T00:00:01Z",
        },
        {
            "scAddr": 3,
            "role": "user",
            "text": "какие у него свойства?",
            "state": "done",
            "code": "ok",
            "createdAt": "2999-01-01T00:00:02Z",
        },
    ]
    monkeypatch.setattr(
        worker_module.dialog_store, "read_history", lambda _: raw_history
    )
    monkeypatch.setattr(
        worker_module.dialog_store, "read_last_context", lambda *args, **kwargs: None
    )
    monkeypatch.setattr(
        worker_module.dialog_store, "is_action_finished", lambda _: False
    )
    complete = MagicMock()
    monkeypatch.setattr(
        worker_module.dialog_store, "complete_assistant_message", complete
    )
    monkeypatch.setattr(worker_module, "finish_action_with_status", MagicMock())
    # Основания в БЗ не нужны: тест проверяет только путь истории в промпт.
    monkeypatch.setattr(DialogWorker, "_source_addrs", lambda self, sources, instance: [])
    job = DialogJob(
        action=MagicMock(value=201),
        dialog=MagicMock(value=202),
        question="какие у него свойства?",
        message=MagicMock(value=3),
    )
    job.question_addr = MagicMock(value=3)
    worker_settings = SimpleNamespace(
        dialog_worker_threads=1,
        dialog_queue_size=2,
        dialog_history_turns=6,
        llm_warmup_timeout_s=1,
    )
    try:
        DialogWorker(service, worker_settings)._process(job)
    finally:
        service.close()

    contents = [message["content"] for message in backend.messages]
    assert "что такое concept_ui_text_field?" in contents
    assert "какие у него свойства?" in contents
    assert "concept_ui_text_field" in complete.call_args.args[1]


def test_messages_since_drops_previous_service_session() -> None:
    messages = [
        {
            "id": "old",
            "role": "user",
            "text": "старый вопрос",
            "createdAt": "2026-12-01T15:00:00Z",
        },
        {
            "id": "new",
            "role": "user",
            "text": "новый вопрос",
            "createdAt": "2026-12-01T16:00:05+00:00",
        },
        {"id": "no-time", "role": "user", "text": "без времени"},
    ]

    assert [item["id"] for item in messages_since(messages, None)] == [
        "old",
        "new",
        "no-time",
    ]
    assert [item["id"] for item in messages_since(messages, "2026-12-01T16:00:00Z")] == [
        "new"
    ]


def test_two_turns_resolve_anaphora(settings: Settings) -> None:
    backend = CapturingBackend()
    service = KnowledgeService(
        settings.model_copy(update={"knowledge_source": "fallback"}), backend=backend
    )
    try:
        result = service.answer(
            "какие у него свойства?",
            history=[
                {**_message(1), "text": "что такое concept_ui_text_field?"},
                {
                    **_message(2, role="assistant"),
                    "text": "concept_ui_text_field — поле ввода текста.",
                },
            ],
        )
    finally:
        service.close()

    assert "concept_ui_text_field" in result.text
    assert result.history_messages == 2
    assert result.history_tokens > 0
    contents = [message["content"] for message in backend.messages]
    assert "что такое concept_ui_text_field?" in contents
    assert "concept_ui_text_field — поле ввода текста." in contents
    assert contents[-1] == "какие у него свойства?"
    assert contents.index("что такое concept_ui_text_field?") < len(contents) - 1


def test_disabled_history_does_not_reach_prompt(settings: Settings) -> None:
    backend = CapturingBackend()
    service = KnowledgeService(
        settings.model_copy(
            update={"knowledge_source": "fallback", "dialog_history_turns": 0}
        ),
        backend=backend,
    )
    try:
        service.answer(
            "какие у него свойства?",
            history=[{**_message(1), "text": "что такое concept_ui_text_field?"}],
        )
    finally:
        service.close()

    assert "что такое concept_ui_text_field?" not in [
        message["content"] for message in backend.messages
    ]


def test_history_after_few_shot_does_not_shrink_knowledge(
    pack: dict, template: str
) -> None:
    history = [
        {"role": "user", "content": f"сообщение {index} " * 100}
        for index in range(20)
    ]
    without = build_messages("вопрос", pack, template)
    with_history = build_messages("вопрос", pack, template, history=history)

    assert with_history.knowledge_tokens == without.knowledge_tokens
    assert with_history.system_prompt == without.system_prompt
    assert with_history.messages[0] == without.messages[0]
    assert with_history.messages[1 : 1 + len(FEW_SHOT)] == FEW_SHOT
    kept, _ = fit_history(history)
    assert with_history.messages[1 + len(FEW_SHOT)] == {
        "role": "system",
        "content": HISTORY_INSTRUCTION + "\n" + HISTORY_TRUNCATION_MARKER,
    }
    assert with_history.messages[2 + len(FEW_SHOT) : -1] == kept
    assert len(kept) < len(history)
    assert with_history.messages[-1] == {"role": "user", "content": "вопрос"}
    assert 0 < with_history.history_tokens <= HISTORY_TOKEN_BUDGET
    assert with_history.history_truncated is True


def test_history_instruction_is_added_only_with_history(
    pack: dict, template: str
) -> None:
    without = build_messages("вопрос", pack, template)
    with_history = build_messages(
        "вопрос", pack, template, history=[{"role": "user", "content": "привет"}]
    )
    assert HISTORY_INSTRUCTION not in [item["content"] for item in without.messages]
    assert {"role": "system", "content": HISTORY_INSTRUCTION} in with_history.messages
    assert with_history.history_truncated is False
