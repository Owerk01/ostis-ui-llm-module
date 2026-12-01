"""Счётчик сообщений диалога не должен пересчитываться полным поиском."""

from __future__ import annotations

from unittest.mock import MagicMock

from ostis_ui_assistant.sc import dialog_store


def test_message_index_reads_max_from_kb(monkeypatch) -> None:
    """B0-2: следующий номер = max(rrel_N) + 1 из БЗ, а не счётчик процесса."""
    calls = 0

    class FakeAddr:
        def __init__(self, value: int) -> None:
            self.value = value

    class FakeRow:
        def __init__(self, message: int, rrel: int) -> None:
            self.message = FakeAddr(message)
            self.rrel = FakeAddr(rrel)

        def get(self, alias: str):
            return self.message if alias == "_message" else self.rrel

    def fake_search(*args, **kwargs):
        nonlocal calls
        calls += 1
        return [FakeRow(1, 5), FakeRow(2, 12)]

    monkeypatch.setattr(dialog_store, "search_by_template", fake_search)
    monkeypatch.setattr(
        dialog_store,
        "get_element_system_identifier",
        lambda addr: f"rrel_{addr.value}",
    )
    dialog = MagicMock()
    dialog.value = 12345
    dialog.is_valid.return_value = True

    assert dialog_store._message_index(dialog) == 13
    # Повторный вызов не инкрементит процессный счётчик: оба раза данные из БЗ.
    assert dialog_store._message_index(dialog) == 13
    assert calls == 2


def test_read_history_batches_queries(monkeypatch) -> None:
    """Число запросов к БЗ не растёт линейно с числом сообщений."""
    calls = 0

    class FakeAddr:
        def __init__(self, value: int) -> None:
            self.value = value

        def isValid(self) -> bool:
            return True

    class FakeRow:
        def __init__(self, index: int) -> None:
            self.index = index

        def get(self, alias: str):
            base = {
                "_message": 1,
                "_link": 100,
                "_source": 200,
                "_rrel": 300,
            }[alias]
            return FakeAddr(base + self.index)

    def fake_search(*args, **kwargs):
        nonlocal calls
        calls += 1
        return [FakeRow(index) for index in range(10)]

    monkeypatch.setattr(dialog_store, "search_by_template", fake_search)
    monkeypatch.setattr(dialog_store, "get_link_content_data", lambda addr: "значение")
    monkeypatch.setattr(
        dialog_store,
        "get_element_system_identifier",
        lambda addr: f"rrel_{addr.value - 299}" if addr.value >= 300 else "src",
    )
    monkeypatch.setattr(dialog_store, "ScKeynodes", {key: MagicMock() for key in (
        "nrel_ui_dialog_message", "nrel_ui_value", "nrel_ui_message_state",
        "nrel_ui_message_time", "nrel_ui_llm_model", "nrel_ui_prompt_version",
        "nrel_ui_knowledge_source", "nrel_ui_answer_source",
        "nrel_ui_message_code",
        "concept_ui_user_message", "concept_ui_assistant_message",
    )})

    history = dialog_store.read_history(MagicMock(value=42))

    assert len(history) == 10
    assert calls <= 12  # вместо ~10 запросов на каждое сообщение


def test_read_last_context_returns_latest_and_honors_exclusion(monkeypatch) -> None:
    class FakeAddr:
        def __init__(self, value: int) -> None:
            self.value = value

        def is_valid(self) -> bool:
            return True

    rows = [
        {"_message": FakeAddr(10), "_context": FakeAddr(20)},
        {"_message": FakeAddr(11), "_context": FakeAddr(21)},
    ]
    monkeypatch.setattr(dialog_store, "search_by_template", lambda _: rows)
    monkeypatch.setattr(dialog_store, "_bulk_ordinals", lambda _: {10: 1, 11: 2})
    monkeypatch.setattr(
        dialog_store,
        "ScKeynodes",
        {"nrel_ui_dialog_message": MagicMock(), "nrel_ui_dialog_context": MagicMock()},
    )

    dialog = MagicMock(value=99)
    assert dialog_store.read_last_context(dialog).value == 21
    assert dialog_store.read_last_context(dialog, exclude=(11,)).value == 20


def test_read_last_context_ignores_previous_session(monkeypatch) -> None:
    class FakeAddr:
        def __init__(self, value: int) -> None:
            self.value = value

        def is_valid(self) -> bool:
            return True

    rows = [
        {"_message": FakeAddr(10), "_context": FakeAddr(20)},
        {"_message": FakeAddr(11), "_context": FakeAddr(21)},
    ]
    monkeypatch.setattr(dialog_store, "search_by_template", lambda _: rows)
    monkeypatch.setattr(dialog_store, "_bulk_ordinals", lambda _: {10: 1, 11: 2})
    monkeypatch.setattr(
        dialog_store,
        "_bulk_link_values",
        lambda dialog, relation: (
            {10: "2026-12-01T15:00:00Z", 11: "2026-12-01T16:00:00Z"}
            if relation == "nrel_ui_message_time"
            else {}
        ),
    )
    monkeypatch.setattr(
        dialog_store,
        "ScKeynodes",
        {"nrel_ui_dialog_message": MagicMock(), "nrel_ui_dialog_context": MagicMock()},
    )

    dialog = MagicMock(value=99)
    assert (
        dialog_store.read_last_context(dialog, since="2026-12-01T15:30:00Z").value
        == 21
    )
    assert (
        dialog_store.read_last_context(dialog, since="2026-12-01T16:30:00Z")
        is None
    )


def test_roles_above_ten_are_generated(monkeypatch) -> None:
    captured: list[str] = []

    class FakeKeynodes(dict):
        def rrel_index(self, index: int):
            return MagicMock(value=index)

        def resolve(self, idtf: str, node_type):
            captured.append(idtf)
            return MagicMock(value=11)

    monkeypatch.setattr(dialog_store, "ScKeynodes", FakeKeynodes())

    assert dialog_store._rrel(2).is_valid()
    assert dialog_store._rrel(11).is_valid()
    assert captured == ["rrel_11"]
