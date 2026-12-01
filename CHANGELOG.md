# Changelog

## Unreleased

### Чтение экземпляра из БЗ

- Исправлен read-путь свойств: в БЗ редактора свойство — отдельный узел
  экземпляра класса `concept_ui_<key>`, соединённый с компонентом perm-pos
  дугой, а значение лежит в sc-link `nrel_ui_value`. Ранее поиск ждал
  прямой common arc компонент → link с атрибуцией дуги, из-за чего свойства
  прочитывались пустыми и ответы об экземплярах строились без реальных значений.

### Прогрев модели при старте

- `OllamaBackend.warmup()` загружает модель в память через `/api/generate`
  (пустой prompt, `keep_alive`, `num_ctx`) до первого вопроса; если модель уже
  в памяти (`/api/ps`), запрос не отправляется. У OpenAI-совместимого бэкенда
  прогрева нет — возвращается `skipped`.
- `KnowledgeService.start_warmup()/wait_warmup()/ensure_warm()` и узел
  состояния сервиса получили `warmup_state`, `model_loaded`, `warmup_ms`,
  `warmup_error`. Прогрев идёт в фоне; воркер диалога и direct-http `/ask`
  ждут его завершения перед генерацией, поэтому действие не теряется и
  холодный старт не входит в `llm_timeout_s`. Если Ollama выгрузила модель
  после `LLM_KEEP_ALIVE`, `ensure_warm()` загружает её повторно до начала
  генерации.
- `/health` и `AssistantHealth` отдают `warmup`, `loaded`, `warmupMs`,
  `modelLoading`. Панель показывает «модель загружается…», блокирует отправку
  до готовности и обновляет health без F5.
- Новые настройки `LLM_WARMUP_ENABLED=true`, `LLM_WARMUP_TIMEOUT_S=120`;
  холодная загрузка не входит в `LLM_TIMEOUT_S`, поэтому первый вопрос больше
  не обрывается по интерактивному таймауту. Обновлены контракт, документация
  оценки, `.env.example` и тесты бэкенда/health/парсинга узла состояния.

### Язык коротких английских вопросов

- Инструкция о языке не-русского вопроса теперь добавляется и в главное
  системное сообщение, и перед самим вопросом. Раньше одной инструкции перед
  вопросом не хватало: на источнике `kb` вопросы `Explain action_id.` и
  `List all component types.` получали русский ответ из-за русских знаний и
  few-shot-примеров.
- Обновлены `test_response_language` и контракт; шаблон `prompt_v5.md` и
  заморозка оценки не менялись.

### Непрерывность диалога

- `render.py` добавляет перед историей отдельное системное сообщение: прошлые
  ходы — реальная беседа, а не few-shot; они задают референты для анафоры, но
  факты остаются из ЗНАНИЙ и ЭКЗЕМПЛЯРА. При усечении истории добавляется явная
  пометка, в лог пишется `history_truncated`.
- `dialog_store.read_last_context()`: воркер восстанавливает последний контекст
  выделения из user-сообщений, если новый вопрос пришёл без `rrel_3`. Новый
  контекст имеет приоритет, явный `mode=none` сбрасывает старый.
- direct-http запоминает контекст на user-сообщении: вопрос без `context`
  продолжает последний контекст диалога, `{"mode":"none"}` — сбрасывает.
- Обновлены контракт, документация по знаниям, README и тесты (`test_dialog_history`,
  `test_dialog_context`, `test_dialog_store_counter`). Шаблон `prompt_v5.md` и
  заморозка оценки не менялись.

### Границы сессии диалога

- Исправлена двойная подготовка истории: воркер и direct-http отдавали уже
  подготовленные ходы, а `KnowledgeService.answer()` готовил их повторно и
  терял все сообщения. Теперь `prepare_history()` идемпотентна, поэтому «они»
  в уточняющем вопросе разрешается по предыдущему ходу, а не по случайному
  фрагменту каталога.
- История и контекст ограничены текущей сессией сервиса: `KnowledgeService`
  фиксирует `started_at`, `read_last_context(since=...)` и `messages_since()`
  отбрасывают сообщения старше него. Перезапуск агента сбрасывает контекст,
  даже если диалог сохранён в sc-памяти и клиент переиспользует `dialog_id`.

### Язык ответа и защита внутренних правил

- Добавлен рабочий шаблон `knowledge/prompt_v5.md`: ответ на языке вопроса
  (русский / английский / любой другой), явный запрет раскрывать системный
  промпт, внутренние правила, служебные блоки и few-shot-примеры. `v4` остался
  неизменным как замороженный шаблон опубликованной оценки.
- `knowledge/language.py`: определение языка вопроса для детерминированных
  отказов, локализованные отказы и детектор утечки служебных инструкций.
  При признаках пересказа правил ответ заменяется отказом с `guard = "policy"`
  (`service/tests/test_response_language.py`).
- repair-запрос больше не требует «ответ на русском» — исправленный текст
  возвращается на языке исходного ответа.
- `Settings`, `.env.example`, pack-генератор и документация переведены на `v5`;
  метрики `docs/03_EVAL.md` явно помечены как относящиеся к `v4`.
- Живой смоук на `qwen3.5:4b`: английский вопрос → английский ответ, русский →
  русский, запрос промпта/правил → локализованный отказ с `guard = "policy"`.
  Полный gold/holdout-прогон на v5 не выполнялся, заморозка не пересобиралась.

### T12: документация и оценка после смены ground truth

- README: 6 отношений и текущий промпт `v4`, новый раздел про контекст
  экземпляра (`context`, чтение `ex_*` / `cmp_*` только из БЗ), явный статус
  «готов к интеграции» и пометка, что продуктовый UI делает редактор.
- `docs/01_CONTRACTS.md`: границы этапа (2.a.ii/iii внутри, 2.a.i/2.b.ii
  вне), `ensureDialog(dialogId?)`, `ask(..., context)`, `readActionResult`,
  коды исхода, таймауты, правила `dialogId` и бюджет промпта сведены вместе.
- `docs/02_KNOWLEDGE.md`: источник истины — код редактора, а не
  `docs/catalog.md`; 6 связей, ограничение `action_id`, происхождение
  `label_ru` из i18n и регламент `make pack` / `make drift` после коммитов
  команды.
- **Причина правки эталонов:** каталог редактора от 24.11 изменил ground truth
  (6 отношений, `action_id` только у `button`/`select`/`menu_item`). Проверки
  `q003`, `q014`, `q020`, `h024` пересмотрены и добавлены вопросы про связи,
  источники/цели, `action_id` у не-источника и экземпляры (`ex_login`,
  `cmp_*`); пороги и хэш `prompt_v4.md` не менялись.
- Новая заморозка записана до прогонов (`eval/frozen.json`, dev 52 / holdout 34
  вопроса, `tainted: false`). Holdout прогнан один раз, проверки после него не
  правились. `q003` и `h024` переразмечены вручную по новой истине.
- `tools/run_eval.py`: batch-оценка больше не падает на инварианте
  «клиентский таймаут > LLM» — клиентский лимит выводится из batch-таймаута.
- Опубликованные метрики на HEAD:dev 92.3% авто / 96.2% factual, holdout
  88.2% / 97.1%; сводно factual 83/86 = 96.5%. Не достигнуты: holdout
  refusal 70% и injection 60% (порог 90%), `incorrect_count = 1` (цель 0,
  `q022`). Цифры и FAIL оставлены без «допрогонов до зелёного».

### T11: актуальное написание типа неролевых отношений

- Все 15 объявлений в `kb/ui_assistant/ui_dialog.scs` переведены с
  `sc_node_norole_relation` на `sc_node_non_role_relation`; тест
  `test_scs_uses_current_relation_spelling` следит за написанием в наших `.scs`.
  Сборка sc-builder не выдаёт deprecation-предупреждений по нашим файлам.
- Замечание для Георгия: `external/ostis-ui-editor/docs/abstract_ui_model.scs`
  (read-only) всё ещё использует старое имя; warnings при сборке исходят только
  от него, на совместимость не влияют.

### T10: транспорт как отдельный артефакт без React

- `npm run build:transport` собирает `panel/dist-transport/` с публичным entry
  `src/transport/index.ts`: `ScMemoryTransport`, `DirectHttpTransport`, типы
  (`AssistantTransport`, `AssistantMessage`, `AssistantHealth`, `OutcomeCode`,
  ошибки), `DEFAULT_SC_URL`, `dialogId`-утилиты и `CONTRACT_VERSION`. React и CSS
  в пакет не попадают, `ts-sc-client` — единственная peerDependency.
- `AssistantPanel` остаётся только эталонным dev-стендом; в README явно помечен
  как «не продуктовый UI». Продуктовый чат собирает редактор на транспорте.
- Версия контракта вынесена в корневой `VERSION` (сейчас `0.2.0`): сервис пишет
  её в узел состояния и в `nrel_ui_prompt_version` (`v4|contract:0.2.0|pack:…`),
  транспорт сверяет `health.contractVersion`. Добавление полей — minor, смена
  смысла — major.
- `docs/04_INTEGRATION.md`: полная TypeScript-последовательность
  `health → ensureDialog(savedId) → history → ask(context) → readActionResult/
  cancel`, все коды исхода и таймауты, матрица совместимости версий.
- `make integration-check` и `tools/integration-check.ts`: внешний минимальный
  TS-клиент без React получает ответ из БЗ; флаг `--build-only` проверяет только
  собранный пакет. Сборка нормализует CJS/ESM-импорт `ts-sc-client`.

### T9: история диалога в промпте

- Последние `DIALOG_HISTORY_TURNS` завершённых сообщений (по умолчанию 6)
  передаются в сервис и добавляются после few-shot обычными turns
  `user`/`assistant`; текущий вопрос, pending и ошибки исключаются.
- Бюджет истории 800 токенов, усечение с начала; знания и блок экземпляра
  сохраняют свои бюджеты. Контракт и README прямо описывают историю как
  контекст последних ходов, а не долговременную память.

### T7: контекст экземпляра интерфейса в запросе

- `action_answer_ui_development_question` принимает `rrel_3` — узел
  `concept_ui_dialog_context` с `nrel_ui_context_mode` (`none|selection|whole`),
  `nrel_ui_context_interface` и повторяющимся `nrel_ui_context_component`;
  user-сообщение связывается с контекстом через `nrel_ui_dialog_context`.
- Транспорт панели принимает `ask(dialogId, question, options?)`, где
  `options.context` задаёт режим/интерфейс/компоненты; плоские
  `onDelta`/`signal` сохранены для совместимости. Direct-http принимает
  `context` в `/ask`.
- Агент читает экземпляр только на чтение (`ScKeynodes.get`, шаблоны поиска):
  интерфейс по `nrel_ui_id`, состав по `nrel_ui_has_component`, вложенность по
  `nrel_ui_contains`, связи по `nrel_ui_input_target`/`nrel_ui_output_target`,
  свойства по `concept_ui_<key>` + `nrel_ui_value`.
- Блок `ЭКЗЕМПЛЯР` добавляется отдельным system-сообщением только при
  `mode != none`; `prompt_v4.md` и gold-заморозка не менялись. Бюджеты: знания
  3500, история 800, экземпляр 1500, резерв вывода 512; усечение помечается
  `[модель интерфейса усечена: показано N из M компонентов]`.
- Тесты: чтение экземпляра без `generate_*`, формат/усечение 200 компонентов,
  приоритет selection, none-регрессия промпта, прокидывание контекста через
  агент/воркер/direct-http и нормализация AskOptions в панели.

### T8: идентификаторы экземпляра в валидаторе и основаниях

- Второй класс идентификаторов (`ex_*`, `*_cmp_*`) проверяется не по whitelist,
  а по id, прочитанным из БЗ в этом запросе. `ex_*` из вопроса сохраняется как
  цитата, но без чтения из БЗ не становится основанием; `cmp_*` без экземпляра
  вырезается с пометкой.
- `answer.sources` включает узлы интерфейса и компонентов, если их id попал в
  финальный текст; воркер разрешает такие узлы через `nrel_ui_id` прочитанного
  экземпляра и пишет `nrel_ui_answer_source`.
- В отчёте eval добавлены раздельные `unknown_catalog_in_final_rate` и
  `unknown_instance_in_final_rate`. Пороги и заморозка gold не менялись.

### T6: типизированные исходы ожидания и дочитка позднего результата

- Введены `AssistantTimeout` (с `actionId`/`dialogId`), `AssistantCancelled`,
  `AssistantSchemaMissing`, `AssistantDialogNotFound`, `AssistantBusy` вместо
  строковых `Error`; коды зафиксированы в `contract/identifiers.json`.
- Новый `AssistantTransport.readActionResult(actionId)` читает готовый результат
  по actions в sc-памяти и по истории в direct-http, не отправляя вопрос повторно.
- При таймауте панель оставляет одно pending-сообщение, показывает «Ответ ещё
  готовится» и кнопку «Проверить»; найденный результат заменяет это сообщение.
- Мягкая отмена не создаёт второй ход; покрыто тестами `test_late_result_recoverable`
  и проверкой one-turn в direct-http. Клиентский таймаут настроен через конфигурацию.

### T5: машиночитаемые коды исхода и флаг повтора

- Агент пишет `nrel_ui_message_code` для каждого assistant-сообщения: pending →
  `pending`, успех → `ok`, ошибки → `llm_unavailable`, `llm_timeout`, `busy`,
  `invalid_request`, `cancelled`, `agent_restarted`, `internal`. Полный перечень,
  включая `schema_missing`, `schema_mismatch`, `dialog_not_found`, зафиксирован
  в `docs/01_CONTRACTS.md` и новом `contract/identifiers.json`.
- `AssistantMessage` получил обязательные `code` и `retryable`; transports
  читают код из БЗ/SSE, старые сообщения без link получают `ok`. `retryable`
  вычисляется из кода, редактор показывает «Повторить» только по флагу.
- `ScMemoryTransport.readMessage()` поддерживает отсутствующий relation code
  как обратную совместимость с прежней БЗ.
- Тесты: все коды из контракта, `llm_unavailable`/`llm_timeout`/`busy`/
  `agent_restarted`, код `ok` для успеха и SSE-события direct-http.

### T4: health из узла состояния сервиса и гейт показа чата

- `KnowledgeService.health()` принимает `ServiceState` и возвращает
  `schemaLoaded`, `agentAlive` (heartbeat свежее `service_lease_ttl_s`), `state`,
  `model`, `packVersion`, `promptVersion`, `knowledgeSource`, `queueDepth`,
  `contractVersion`; поля `llm`/`kb` сохранены для обратной совместимости.
  В узле состояния добавлено состояние `busy`.
- `ScMemoryTransport.health()` читает снимок из `nrel_ui_service_state` и не
  зависит от истории сообщений; fallback по истории остаётся только при
  недоступном узле. `DirectHttpTransport` передаёт новые поля в панель.
- `AssistantHealth` расширен новыми полями (опциональными) — миграции не требуется.
  Панель скрывает чат без схемы, а при неживом агенте показывает баннер и блокирует ввод.
- `docs/01_CONTRACTS.md`: правило для редактора; `docs/04_INTEGRATION.md`: пример gating.
- Тесты: `test_health_from_service_node`, протухший heartbeat/остановка агента,
  разбор снимка и проверка аренды в панели.

### T3: таймауты из конфигурации, клиент ждёт дольше LLM

- В `Settings` добавлен `dialog_client_timeout_s: float = 35.0` с валидатором:
  при `dialog_client_timeout_s <= llm_timeout_s` сервер падает при старте с
  понятным сообщением (`test_timeout_order_validation`).
- Клиентский таймаут убран из констант: `ACTION_TIMEOUT_MS = 30_000` удалён из
  `scMemory.ts`. `ScMemoryTransport` и `DirectHttpTransport` получают
  `clientTimeoutMs` из конструктора (по умолчанию из
  `import.meta.env.VITE_DIALOG_CLIENT_TIMEOUT_S`, fallback 35 000 мс).
- `LLM_TIMEOUT_S_BATCH` используется только в eval; в интерактиве — `LLM_TIMEOUT_S`.
- `/health` и отчёт eval показывают фактические `llm_timeout_s` и
  `dialog_client_timeout_s`.
- `.env.example`, `docs/04_INTEGRATION.md`, `docs/01_CONTRACTS.md`: согласованная
  тройка `LLM_TIMEOUT_S=25`, `DIALOG_CLIENT_TIMEOUT_S=35`,
  `VITE_DIALOG_CLIENT_TIMEOUT_S=35000`; правило «клиент ждёт дольше, чем
  генерирует LLM»; предупреждение про 30 с предпросмотра редактора.

### T2: диалог восстанавливается после F5 и не создаётся молча

- Контракт `AssistantTransport` изменён: `ensureDialog(dialogId?: string): Promise<string>`.
  Без id — создать новый диалог; с id — открыть существующий (`nrel_ui_id`);
  невалидный/ненайденный id — `DialogNotFoundError` (`dialog_not_found`), создание
  нового диалога не выполняется молча.
- `ask(dialogId, …)` больше не подменяет диалог: неизвестный id — типизированная
  ошибка `DialogNotFoundError`; ошибка уходит в UI как «диалог не найден».
- Сервис direct-http: добавлен `GET /dialog/{dialog_id}` (`exists`); `POST /ask`
  с неизвестным `dialog_id` отвечает `404 dialog_not_found`. Без `dialog_id` —
  как раньше, создаётся новый диалог.
- Панель: `AssistantPanel` при монтировании вызывает `transport.ensureDialog(dialogIdProp)`
  — с id редактора восстанавливает диалог, без id создаёт новый; история
  читается после успешного `ensureDialog`.
- Контракт и `docs/04_INTEGRATION.md` фиксируют разделение ответственности:
  id хранит редактор (`sessionStorage`, ключ `dialogId:<interfaceId>`), модуль —
  только БЗ; стартовая последовательность: `health()` → `ensureDialog(savedId)` →
  `history(savedId)`.

### T1: знания актуализированы под каталог редактора от 24.11.2026

**Причина смены ground truth:** в `ostis-ui-editor@6fbb2e6` (`4a791c1`)
`catalog.ts` исключил `action_id` у всех типов, кроме `button`, `select`,
`menu_item`; в `970b994` добавлены `nrel_ui_input_target` /
`nrel_ui_output_target`. Прежнее правило «набор из 27 свойств одинаков у всех
типов» и few-shot про divider/action_id учили неверному. Проверки и эталоны
меняются вслед за кодом, а не под ответ модели.

- `EXISTING_RELATIONS` дополнены `nrel_ui_input_target` и
  `nrel_ui_output_target`; в pack теперь 6 отношений с источниками и целями.
- В pack добавлен per-type `allowed_props` из `catalog.ts`; в текстах типов
  явно указано `свойств: 27 (с action_id)` или `26 (без action_id)`.
- Промпт `v4`: правило 5 заменено на «набор свойств зависит от типа;
  `action_id` только у трёх источников действий»; правило 6 описывает
  `input_target`/`output_target`; few-shot переписаны и дополнены примерами
  допустимой и недопустимой связи.
- Русские подписи типов берутся из i18n редактора (`type.<typeId>`); источник
  зафиксирован в `provenance.json` (`catalog_labels`).
- Из `ENVIRONMENT_IDENTIFIERS` и текстов знаний удалены
  `nrel_html_template`, `nrel_html_parameter_id`, `nrel_sc_template`,
  `rrel_specific_realisation`; остались `action_translate_sc_to_html`,
  `concept_current_ostis_ui_model`, `nrel_html_representation`.
- Добавлен `tools/check_upstream_drift.py` и `make drift`; проверка входит в
  `make test`, сравнивает код редактора/транслятора с pack и пинами, а
  расхождение `docs/catalog.md` выводит отдельным WARN.
- Пины `external/` обновлены: `ostis-ui-editor@6fbb2e6`,
  `ostis-ui@cff70b1`; pack и `ui_catalog_knowledge.scs` пересобраны.
- Знания сжаты, чтобы блок ЗНАНИЙ остался в бюджете 3500 токенов (3497).
- Добавлены тесты `test_action_id_only_for_action_sources`,
  `test_no_stale_environment_identifiers`, проверки отношений и few-shot.
- Хэш `prompt_v4.md` в `eval/frozen.json` обновлён до прогонов; gold/holdout
  не менялись. Пересмотр `q003`/`q014` и новая заморозка — в T12.
