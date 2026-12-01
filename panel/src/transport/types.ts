/**
 * Контракт транспорта панели.
 *
 * Панель не знает, откуда приходит ответ: из sc-памяти (боевой режим)
 * или по HTTP (отладочный). Оба транспорта обязаны реализовать этот интерфейс.
 */

import { AssistantDialogNotFound } from './errors.ts'
import type { OutcomeCode } from './outcome.ts'

export type AssistantRole = 'user' | 'assistant'
export type MessageState = 'pending' | 'streaming' | 'done' | 'error' | 'cancelled'

export type { OutcomeCode } from './outcome.ts'

export interface SourceRef {
  idtf: string
  labelRu?: string
  scAddr?: number
}

export type KnowledgeSource = 'kb' | 'fallback' | 'unknown'

export interface AssistantMessage {
  id: string
  role: AssistantRole
  text: string
  state: MessageState
  createdAt: string // ISO-8601
  /**
   * Код исхода. У assistant всегда заполнен: `pending` до ответа, один из
   * OUTCOME_CODES после; у старых сообщений без link — `ok`. У user — `ok`.
   */
  code: OutcomeCode
  /** Вычислено транспортом из `code`; редактор не знает список кодов. */
  retryable: boolean
  model?: string | null
  promptVersion?: string
  knowledgeSource?: KnowledgeSource
  sources?: SourceRef[]
  error?: string
  scAddr?: number
}

export type DialogContextMode = 'none' | 'selection' | 'whole'

/** Контекст экземпляра интерфейса (rrel_3 в sc-memory, `context` в /ask). */
export interface DialogContextOptions {
  mode: DialogContextMode
  interfaceId?: string
  componentIds?: string[]
}

export interface AskOptions {
  context?: DialogContextOptions
  onDelta?: (chunk: string) => void
  signal?: AbortSignal
}

/** Плоская форма вызова сохраняется для совместимости с редактором. */
export type AskOptionsArg = AskOptions | ((chunk: string) => void) | undefined

export interface AssistantHealth {
  llm: {
    backend: string
    model: string | null
    reachable: boolean
    /** Модель реально в памяти провайдера (Ollama `/api/ps`). */
    loaded?: boolean | null
    /** pending | loading | ready | failed | disabled. */
    warmup?: string
    warmupMs?: number
  }
  kb: { connected: boolean; knowledgeSource: KnowledgeSource; packVersion: string }
  /** Источник и состояние сервиса из узла состояния (sc-memory). */
  schemaLoaded?: boolean
  agentAlive?: boolean
  state?: string
  /** Сервис ещё загружает модель; ввод лучше блокировать. */
  modelLoading?: boolean
  model?: string | null
  promptVersion?: string
  knowledgeSource?: KnowledgeSource
  packVersion?: string
  queueDepth?: number
  contractVersion?: string
  /** Фактические значения таймаутов: клиент ждёт дольше LLM. */
  timeouts?: { llmTimeoutS: number; dialogClientTimeoutS: number }
}

export interface AssistantTransport {
  readonly kind: 'direct-http' | 'sc-memory'
  health(): Promise<AssistantHealth>
  /**
   * Без аргумента создаёт новый диалог; с `dialogId` открывает существующий
   * (по `nrel_ui_id`). Невалидный/ненайденный id — типизированная ошибка
   * `DialogNotFoundError`, новый диалог не создаётся молча.
   */
  ensureDialog(dialogId?: string): Promise<string>
  history(dialogId: string): Promise<AssistantMessage[]>
  /**
   * `options.context` включает чтение экземпляра; плоские `onDelta`/`signal`
   * принимаются как третий/четвёртый аргумент ради обратной совместимости.
   */
  ask(
    dialogId: string,
    question: string,
    options?: AskOptionsArg,
    signal?: AbortSignal,
  ): Promise<AssistantMessage>
  cancel(messageId: string): Promise<void>
  /**
   * Дочитывает уже завершённое действие по `actionId` из `AssistantTimeout`.
   * Ни при каких условиях не отправляет вопрос повторно; `null`, если действие
   * ещё не завершено/результат не оформлен.
   */
  readActionResult(actionId: string): Promise<AssistantMessage | null>
}

/** Код ошибки: диалог с переданным id не найден в БЗ. */
export const DIALOG_NOT_FOUND_ERROR = 'dialog_not_found'

/**
 * Обратная совместимость: прежнее имя ошибки неизвестного диалога.
 * Теперь это `AssistantDialogNotFound` — один из типизированных исходов.
 */
export class DialogNotFoundError extends AssistantDialogNotFound {
  override readonly code = DIALOG_NOT_FOUND_ERROR

  constructor(dialogId: string) {
    super(dialogId)
    this.name = 'DialogNotFoundError'
  }
}
