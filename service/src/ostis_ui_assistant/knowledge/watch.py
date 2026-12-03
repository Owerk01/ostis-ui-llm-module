"""Подписка на изменения знаний в живой БЗ.

Наблюдатель не перечитывает знания сам: события только помечают снимок
«грязным», а `KnowledgeService` перечитывает БЗ на границе хода. Так ответ
всегда строится по одному согласованному снимку, а пачка событий от одной
правки схлопывается в один reload.

Подписки:

* `nrel_ui_knowledge_text`, `nrel_ui_knowledge_source`, `nrel_main_idtf` —
  появление, удаление и замена дуг знаний;
* классы знаний (`concept_ui_development_principle` и т.п.) — добавление и
  удаление экземпляров;
* `concept_ui_object` / `nrel_inclusion` — новые типы компонентов;
* каждая найденная ссылка знания — `BEFORE_CHANGE_LINK_CONTENT`, потому что
  события «после изменения содержимого ссылки» в sc-памяти нет.

Пересборка `kb.bin` и перезапуск sc-machine намеренно не отслеживаются:
после такого обновления нужен перезапуск агента.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from typing import Any

from sc_client import client
from sc_client.client import search_by_template
from sc_client.constants import sc_type
from sc_client.constants.common import ScEventType
from sc_client.models import ScAddr, ScEventSubscription, ScEventSubscriptionParams, ScTemplate
from sc_kpm import ScKeynodes

logger = logging.getLogger(__name__)

COMPONENT_ROOT_CLASS = "concept_ui_object"
INCLUSION_REL = "nrel_inclusion"

# Дуги этих отношений несут текст знаний и provenance.
WATCHED_RELATIONS = (
    "nrel_ui_knowledge_text",
    "nrel_ui_knowledge_source",
    "nrel_main_idtf",
)

# Классы, чьи экземпляры дают разделы знаний.
WATCHED_CLASSES = (
    "concept_ui_development_principle",
    "concept_ui_development_stage",
    "concept_ui_environment_note",
    "concept_ui_knowledge",
)

# Ссылки, содержимое которых может меняться на месте.
CONTENT_LINK_RELATIONS = (
    "nrel_ui_knowledge_text",
    "nrel_ui_knowledge_source",
)

# Задержка перед повторной пометкой после BEFORE_CHANGE_LINK_CONTENT: событие
# приходит до записи нового содержимого, поэтому сразу перечитывать рано.
CONTENT_CHANGE_DELAY_S = 0.5


class KnowledgeWatcher:
    """sc-события → флаг «знания изменились»."""

    def __init__(
        self,
        on_dirty: Callable[[], None] | None = None,
        *,
        content_delay_s: float = CONTENT_CHANGE_DELAY_S,
    ) -> None:
        self._on_dirty = on_dirty
        self._content_delay_s = max(0.0, content_delay_s)
        self._lock = threading.RLock()
        self._timers_lock = threading.Lock()
        self._dirty = False
        self._reason = ""
        self._events = 0
        self._last_event_at: float | None = None
        self._enabled = False
        self._element_subscriptions: list[ScEventSubscription] = []
        self._link_subscriptions: list[ScEventSubscription] = []
        self._content_timer: threading.Timer | None = None
        self._component_root: ScAddr | None = None

    # --- состояние ------------------------------------------------------

    @property
    def enabled(self) -> bool:
        with self._lock:
            return self._enabled

    @property
    def dirty(self) -> bool:
        with self._lock:
            return self._dirty

    def take_dirty(self) -> bool:
        """Атомарно снимает флаг: перечитывать будет только один поток."""
        with self._lock:
            if not self._dirty:
                return False
            self._dirty = False
            self._reason = ""
            return True

    def stats(self) -> dict[str, Any]:
        with self._lock:
            return {
                "enabled": self._enabled,
                "dirty": self._dirty,
                "events": self._events,
                "reason": self._reason,
                "elementSubscriptions": len(self._element_subscriptions),
                "linkSubscriptions": len(self._link_subscriptions),
                "lastEventAt": self._last_event_at,
            }

    def _mark_dirty(self, reason: str) -> None:
        with self._lock:
            self._dirty = True
            self._reason = reason
            self._events += 1
            self._last_event_at = time.time()
        callback = self._on_dirty
        if callback is not None:
            try:
                callback()
            except Exception:  # noqa: BLE001 - подписчик не должен ломать событие
                logger.warning("Ошибка обработчика изменения знаний", exc_info=True)

    # --- регистрация ----------------------------------------------------

    def start(self) -> bool:
        """Регистрирует подписки. False — подписка недоступна, сервис работает как раньше."""
        if not client.is_connected():
            logger.warning("Подписка на знания не включена: нет соединения с sc-памятью")
            return False

        self._component_root = ScKeynodes.get(COMPONENT_ROOT_CLASS)
        params: list[ScEventSubscriptionParams] = []
        for idtf in WATCHED_RELATIONS:
            addr = ScKeynodes.get(idtf)
            if not addr.is_valid():
                logger.warning("Нет узла %s: подписка на его дуги пропущена", idtf)
                continue
            params.extend(self._incoming_params(addr, idtf))
        for idtf in WATCHED_CLASSES:
            addr = ScKeynodes.get(idtf)
            if not addr.is_valid():
                logger.warning("Нет класса %s: подписка на его экземпляры пропущена", idtf)
                continue
            params.extend(self._incoming_params(addr, idtf))

        # Новый тип компонента — это исходящая дуга concept_ui_object или
        # входящая дуга nrel_inclusion с источником concept_ui_object.
        if self._component_root is not None and self._component_root.is_valid():
            params.extend(
                [
                    ScEventSubscriptionParams(
                        self._component_root,
                        ScEventType.AFTER_GENERATE_OUTGOING_ARC,
                        self._on_event,
                    ),
                    ScEventSubscriptionParams(
                        self._component_root,
                        ScEventType.BEFORE_ERASE_OUTGOING_ARC,
                        self._on_event,
                    ),
                ]
            )
        inclusion = ScKeynodes.get(INCLUSION_REL)
        if inclusion.is_valid():
            params.extend(
                [
                    ScEventSubscriptionParams(
                        inclusion,
                        ScEventType.AFTER_GENERATE_INCOMING_ARC,
                        self._on_inclusion,
                    ),
                    ScEventSubscriptionParams(
                        inclusion,
                        ScEventType.BEFORE_ERASE_INCOMING_ARC,
                        self._on_inclusion,
                    ),
                ]
            )

        if not params:
            logger.warning("Не найдено ни одного узла для подписки на знания")
            return False

        try:
            subscriptions = client.create_elementary_event_subscriptions(*params)
        except Exception as exc:  # noqa: BLE001 - отсутствие подписки не фатально
            logger.warning("Не удалось подписаться на изменения знаний: %s", exc)
            return False

        with self._lock:
            self._element_subscriptions = list(subscriptions)
            self._enabled = True
        links = self.refresh_link_subscriptions()
        logger.info(
            "Подписка на знания активна: %s подписок на узлы, %s — на ссылки",
            len(subscriptions),
            links,
        )
        return True

    def _incoming_params(
        self, addr: ScAddr, reason: str
    ) -> list[ScEventSubscriptionParams]:
        def callback(
            _element: ScAddr, _connector: ScAddr, _other: ScAddr
        ) -> None:
            # Причина нужна только для диагностики; замыкание помнит имя узла.
            self._mark_dirty(reason)

        return [
            ScEventSubscriptionParams(
                addr, ScEventType.AFTER_GENERATE_INCOMING_ARC, callback
            ),
            ScEventSubscriptionParams(
                addr, ScEventType.BEFORE_ERASE_INCOMING_ARC, callback
            ),
        ]

    # --- обработчики ----------------------------------------------------

    def _on_event(self, _element: ScAddr, _connector: ScAddr, _other: ScAddr) -> None:
        self._mark_dirty("arc")

    def _on_inclusion(
        self, _element: ScAddr, _connector: ScAddr, other: ScAddr
    ) -> None:
        # Событие на nrel_inclusion глобальное: реагируем только на включения
        # из concept_ui_object, иначе чужая онтология будет дёргать reload.
        root = self._component_root
        if root is not None and root.is_valid() and other.value != root.value:
            return
        self._mark_dirty(INCLUSION_REL)

    def _on_content_event(
        self, _element: ScAddr, _connector: ScAddr, _other: ScAddr
    ) -> None:
        # Событие приходит до записи: ставим повторную пометку после коммита.
        with self._timers_lock:
            if self._content_timer is not None:
                self._content_timer.cancel()
            timer = threading.Timer(self._content_delay_s, self._after_content_change)
            timer.daemon = True
            self._content_timer = timer
            timer.start()

    def _after_content_change(self) -> None:
        with self._timers_lock:
            self._content_timer = None
        self._mark_dirty("content")

    # --- ссылки ---------------------------------------------------------

    def refresh_link_subscriptions(self) -> int:
        """Пересоздаёт подписки на ссылки: набор меняется после reload."""
        old = self._take_link_subscriptions()
        if old:
            try:
                client.destroy_elementary_event_subscriptions(*old)
            except Exception as exc:  # noqa: BLE001 - старые подписки не критичны
                logger.debug("Не удалось снять старые подписки на ссылки: %s", exc)

        links = self._knowledge_links()
        if not links:
            return 0
        params = [
            ScEventSubscriptionParams(
                link, ScEventType.BEFORE_CHANGE_LINK_CONTENT, self._on_content_event
            )
            for link in links
        ]
        try:
            subscriptions = list(client.create_elementary_event_subscriptions(*params))
        except Exception as exc:  # noqa: BLE001 - без подписок на ссылки работаем дальше
            logger.warning("Не удалось подписаться на изменение ссылок знаний: %s", exc)
            return 0
        with self._lock:
            self._link_subscriptions = subscriptions
        return len(subscriptions)

    def _take_link_subscriptions(self) -> list[ScEventSubscription]:
        with self._lock:
            old = self._link_subscriptions
            self._link_subscriptions = []
            return old

    def _knowledge_links(self) -> list[ScAddr]:
        """Ссылки знаний: тексты/источники и main idtf их узлов.

        main idtf ограничен узлами знаний, иначе подписка захватила бы всю
        внешнюю онтологию ostis-example-app.
        """
        links: dict[int, ScAddr] = {}
        sources: dict[int, ScAddr] = {}

        for idtf in CONTENT_LINK_RELATIONS:
            relation = ScKeynodes.get(idtf)
            if not relation.is_valid():
                continue
            for source, link in self._links_of_relation(relation):
                sources[int(source.value)] = source
                links[int(link.value)] = link

        # Узлы знаний, у которых текст может появиться позже.
        for idtf in WATCHED_CLASSES:
            class_addr = ScKeynodes.get(idtf)
            if not class_addr.is_valid():
                continue
            templ = ScTemplate()
            templ.triple(
                class_addr,
                sc_type.VAR_PERM_POS_ARC,
                sc_type.VAR_NODE >> "_item",
            )
            for row in search_by_template(templ):
                item = row.get("_item")
                if item is not None and item.is_valid():
                    sources[int(item.value)] = item

        # Типы компонентов (в том числе добавленные в БЗ после старта).
        if self._component_root is not None and self._component_root.is_valid():
            inclusion = ScKeynodes.get(INCLUSION_REL)
            if inclusion.is_valid():
                templ = ScTemplate()
                templ.quintuple(
                    self._component_root,
                    sc_type.VAR_COMMON_ARC,
                    sc_type.VAR_NODE >> "_item",
                    sc_type.VAR_PERM_POS_ARC,
                    inclusion,
                )
                for row in search_by_template(templ):
                    item = row.get("_item")
                    if item is not None and item.is_valid():
                        sources[int(item.value)] = item

        main_idtf = ScKeynodes.get("nrel_main_idtf")
        if main_idtf.is_valid():
            for source in sources.values():
                templ = ScTemplate()
                templ.quintuple(
                    source,
                    sc_type.VAR_COMMON_ARC,
                    sc_type.VAR_NODE_LINK >> "_link",
                    sc_type.VAR_PERM_POS_ARC,
                    main_idtf,
                )
                for row in search_by_template(templ):
                    link = row.get("_link")
                    if link is not None and link.is_valid():
                        links[int(link.value)] = link

        return list(links.values())

    @staticmethod
    def _links_of_relation(relation: ScAddr) -> list[tuple[ScAddr, ScAddr]]:
        templ = ScTemplate()
        templ.quintuple(
            sc_type.VAR_NODE >> "_source",
            sc_type.VAR_COMMON_ARC,
            sc_type.VAR_NODE_LINK >> "_link",
            sc_type.VAR_PERM_POS_ARC,
            relation,
        )
        result: list[tuple[ScAddr, ScAddr]] = []
        for row in search_by_template(templ):
            source = row.get("_source")
            link = row.get("_link")
            if (
                source is not None
                and source.is_valid()
                and link is not None
                and link.is_valid()
            ):
                result.append((source, link))
        return result

    # --- остановка ------------------------------------------------------

    def close(self) -> None:
        with self._timers_lock:
            if self._content_timer is not None:
                self._content_timer.cancel()
                self._content_timer = None
        with self._lock:
            subscriptions = [
                *self._element_subscriptions,
                *self._link_subscriptions,
            ]
            self._element_subscriptions = []
            self._link_subscriptions = []
            self._enabled = False
        if subscriptions:
            try:
                client.destroy_elementary_event_subscriptions(*subscriptions)
            except Exception as exc:  # noqa: BLE001 - остановка не должна падать
                logger.debug("Не удалось снять подписки на знания: %s", exc)
