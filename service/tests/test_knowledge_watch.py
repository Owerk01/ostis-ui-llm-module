"""Подписка на изменения знаний и динамические типы компонентов."""

from __future__ import annotations

import copy
import time
from typing import Iterator

from sc_client.models import ScAddr

from ostis_ui_assistant.config import Settings
from ostis_ui_assistant.knowledge import kb_reader
from ostis_ui_assistant.knowledge import service as service_module
from ostis_ui_assistant.knowledge.kb_reader import KbStatus
from ostis_ui_assistant.knowledge.render import (
    render_component_types,
    sanitize_question,
)
from ostis_ui_assistant.knowledge.service import KnowledgeService
from ostis_ui_assistant.knowledge.watch import KnowledgeWatcher
from ostis_ui_assistant.llm.base import LLMStats


class DummyBackend:
    model = "dummy"

    def chat(
        self, messages: list[dict[str, str]], *, max_tokens: int | None = None
    ) -> Iterator[str]:
        yield "Ответ."

    @property
    def last_stats(self) -> LLMStats:
        return LLMStats()

    def health(self) -> bool:
        return True


def _service(settings: Settings) -> KnowledgeService:
    return KnowledgeService(
        settings.model_copy(
            update={"knowledge_source": "fallback", "knowledge_watch_enabled": False}
        ),
        backend=DummyBackend(),
    )


# --- watcher ------------------------------------------------------------


def test_dirty_events_are_coalesced() -> None:
    watcher = KnowledgeWatcher()
    watcher._mark_dirty("nrel_ui_knowledge_text")
    watcher._mark_dirty("nrel_main_idtf")

    assert watcher.take_dirty() is True
    assert watcher.take_dirty() is False
    assert watcher.stats()["events"] == 2


def test_content_change_marks_dirty_after_delay() -> None:
    """BEFORE_CHANGE_LINK_CONTENT приходит до записи, поэтому нужен повтор."""
    watcher = KnowledgeWatcher(content_delay_s=0.05)
    watcher._on_content_event(ScAddr(1), ScAddr(0), ScAddr(0))

    assert watcher.take_dirty() is False
    time.sleep(0.15)
    assert watcher.take_dirty() is True
    watcher.close()


def test_watch_scope_covers_text_and_inclusion() -> None:
    from ostis_ui_assistant.knowledge import watch

    assert "nrel_ui_knowledge_text" in watch.WATCHED_RELATIONS
    assert "nrel_ui_knowledge_source" in watch.WATCHED_RELATIONS
    assert "nrel_main_idtf" in watch.WATCHED_RELATIONS
    assert watch.COMPONENT_ROOT_CLASS == "concept_ui_object"
    assert watch.INCLUSION_REL == "nrel_inclusion"
    assert "nrel_ui_knowledge_text" in watch.CONTENT_LINK_RELATIONS


# --- новые типы из БЗ ---------------------------------------------------


def test_new_type_from_inclusion_is_added_to_pack(
    monkeypatch, pack: dict
) -> None:
    chart = ScAddr(701)
    monkeypatch.setattr(
        kb_reader,
        "_included_component_types",
        lambda: [chart],
    )
    monkeypatch.setattr(
        kb_reader,
        "get_element_system_identifier",
        lambda addr: "concept_ui_chart" if addr.value == chart.value else None,
    )
    monkeypatch.setattr(
        kb_reader,
        "_title",
        lambda addr: "График" if addr.value == chart.value else None,
    )
    monkeypatch.setattr(
        kb_reader,
        "_text",
        lambda addr, rel: "Диаграмма или график." if addr.value == chart.value else None,
    )

    result = kb_reader._augment_component_types(copy.deepcopy(pack))
    added = [item for item in result["component_types"] if item["sc_class"] == "concept_ui_chart"]

    assert len(added) == 1
    item = added[0]
    assert item["type_id"] == "chart"
    assert item["label_ru"] == "График"
    assert item["kb_text"] == "Диаграмма или график."
    assert item["allowed_props"] is None
    assert item["defaults"] == {}


def test_new_type_reaches_prompt_and_whitelist(pack: dict, settings: Settings) -> None:
    extended = copy.deepcopy(pack)
    extended["component_types"].append(
        {
            "type_id": "chart",
            "sc_class": "concept_ui_chart",
            "label_ru": "График",
            "purpose_ru": "Диаграмма или график.",
            "allowed_props": None,
            "defaults": {},
            "kb_text": "concept_ui_chart | График | назначение: Диаграмма или график.",
        }
    )

    rendered = render_component_types(extended)
    assert "concept_ui_chart" in rendered
    assert f"типов: {len(pack['component_types']) + 1}" in rendered

    service = _service(settings)
    try:
        allowed = service._allowed_identifiers_for(extended)
        assert "concept_ui_chart" in allowed
        assert sanitize_question(
            "Что такое concept_ui_chart?", whitelist=allowed
        ) == "Что такое concept_ui_chart?"
    finally:
        service.close()


# --- reload -------------------------------------------------------------


def test_reload_swaps_pack_and_bumps_revision(
    monkeypatch, pack: dict, settings: Settings
) -> None:
    service = _service(settings)
    extended = copy.deepcopy(pack)
    extended["component_types"].append(
        {
            "type_id": "chart",
            "sc_class": "concept_ui_chart",
            "label_ru": "График",
            "purpose_ru": "Диаграмма или график.",
            "allowed_props": None,
            "defaults": {},
            "kb_text": "concept_ui_chart | График | назначение: Диаграмма или график.",
        }
    )

    def fake_load(base, url, *, allow_fallback=True):
        return copy.deepcopy(extended), KbStatus(
            connected=True, source="kb", partial=False
        )

    monkeypatch.setattr(service_module, "load_pack_from_kb", fake_load)
    try:
        assert service.reload_knowledge() is True
        assert service._knowledge_revision == 1
        assert service.knowledge_version.endswith("+r1")
        assert any(
            item["sc_class"] == "concept_ui_chart"
            for item in service.pack["component_types"]
        )
        assert "concept_ui_chart" in service._allowed_identifiers
    finally:
        service.close()


def test_reload_keeps_snapshot_on_kb_failure(
    monkeypatch, pack: dict, settings: Settings
) -> None:
    service = _service(settings)
    service.knowledge_source = "kb"
    before = service.pack_version
    # _base_pack не должен измениться, даже если load вернул fallback.
    monkeypatch.setattr(
        service_module,
        "load_pack_from_kb",
        lambda base, url, *, allow_fallback=True: (
            copy.deepcopy(pack),
            KbStatus(connected=False, source="fallback"),
        ),
    )
    try:
        assert service.reload_knowledge() is False
        assert service._knowledge_revision == 0
        assert service.pack_version == before
    finally:
        service.close()
