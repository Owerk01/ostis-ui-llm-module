"""Подготовка истории диалога для промпта.

Это лишь последние N завершённых сообщений, а не долговременная память агента:
старые ходы отбрасываются, pending/ошибочные сообщения в промпт не попадают.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Iterable


def message_key(message: dict[str, Any]) -> str:
    value = message.get("scAddr")
    if value is None:
        value = message.get("id")
    return str(value) if value is not None else ""


def parse_iso(value: Any) -> datetime | None:
    """Разбирает ISO-время из БЗ/API; возвращает aware-UTC или None."""
    if not value:
        return None
    text = str(value).strip()
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def messages_since(
    messages: Iterable[dict[str, Any]], since: str | None
) -> list[dict[str, Any]]:
    """Оставляет только сообщения текущей сессии сервиса.

    `since` — момент старта сервиса. История и контекст, записанные до него,
    не должны переживать перезапуск агента, даже если сам диалог сохранён в
    sc-памяти. Сообщения без времени считаются старыми.
    """
    items = list(messages)
    boundary = parse_iso(since)
    if boundary is None:
        return items
    result: list[dict[str, Any]] = []
    for message in items:
        moment = parse_iso(message.get("createdAt") or message.get("created_at"))
        if moment is not None and moment >= boundary:
            result.append(message)
    return result


def prepare_history(
    messages: Iterable[dict[str, Any]],
    limit: int,
    *,
    exclude_ids: Iterable[Any] = (),
) -> list[dict[str, str]]:
    """Возвращает последние `limit` user/assistant-сообщений в формате LLM.

    Принимает как сырые сообщения из БЗ (поле `text`), так и уже подготовленные
    ходы (`content`): воркер и direct-http готовят историю до вызова сервиса,
    поэтому повторная подготовка не должна обнулять её.
    Исключаются текущий вопрос, pending-сообщения и ходы с пустым текстом.
    При `limit <= 0` история в промпт не добавляется.
    """
    if limit <= 0:
        return []
    excluded = {str(value) for value in exclude_ids}
    result: list[dict[str, str]] = []
    for message in messages:
        key = message_key(message)
        if key and key in excluded:
            continue
        role = message.get("role")
        if role not in ("user", "assistant"):
            continue
        # User-сообщения в БЗ имеют state=done; assistant — только после ответа.
        if str(message.get("state") or "done") != "done":
            continue
        if str(message.get("code") or "") == "pending":
            continue
        text = str(message.get("text") or message.get("content") or "").strip()
        if not text:
            continue
        result.append({"role": role, "content": text})
    return result[-limit:]
