import type { AssistantHealth } from '../transport/types'
import { formatElapsed } from '../utils/formatElapsed'
import styles from './StatusBar.module.css'

export type RequestState = 'idle' | 'pending' | 'error'

interface StatusBarProps {
  health: AssistantHealth | null
  healthError: string | null
  state: RequestState
  elapsedMs: number
  onCancel?: () => void
}

export function StatusBar({
  health,
  healthError,
  state,
  elapsedMs,
  onCancel,
}: StatusBarProps) {
  const reachable = health?.llm.reachable ?? false
  const source = health?.kb.knowledgeSource ?? 'unknown'
  const scMode = health?.llm.backend === 'sc-memory'
  const model = health?.llm.model
  const warmup = health?.llm.warmup
  // «Загружается» — только пока прогрев идёт и модель ещё не в памяти.
  const loading =
    health?.modelLoading === true ||
    warmup === 'loading' ||
    (warmup !== 'disabled' &&
      warmup !== 'failed' &&
      health?.llm.loaded === false &&
      reachable)
  const dotClass = loading
    ? styles['oaa-dot-warn']
    : reachable
      ? styles['oaa-dot-ok']
      : styles['oaa-dot-bad']

  return (
    <div className={styles['oaa-status']} role="status">
      <span
        className={`${styles['oaa-dot']} ${dotClass}`}
        aria-hidden="true"
      />
      <span className={styles['oaa-item']}>
        {health ? (
          scMode ? (
            <>
              LLM:{' '}
              <span className={styles['oaa-strong']}>
                {model ?? 'через sc-агент'}
              </span>
              {loading
                ? ' — модель загружается…'
                : !reachable
                  ? ' — БЗ недоступна'
                  : ''}
            </>
          ) : (
            <>
              LLM: <span className={styles['oaa-strong']}>{model ?? 'неизвестна'}</span>
              {loading
                ? ' — модель загружается…'
                : !reachable
                  ? ' — недоступна'
                  : ''}
            </>
          )
        ) : healthError ? (
          'Сервис недоступен'
        ) : (
          'Проверка сервиса…'
        )}
      </span>

      <span className={styles['oaa-sep']} aria-hidden="true">
        ·
      </span>
      <span className={styles['oaa-item']}>
        {source === 'unknown'
          ? 'Источник знаний: уточняется'
          : source === 'kb'
            ? 'Знания из БЗ'
            : 'Знания из локальной копии'}
      </span>

      {health && health.kb.packVersion ? (
        <>
          <span className={styles['oaa-sep']} aria-hidden="true">
            ·
          </span>
          <span className={`${styles['oaa-item']} ${styles['oaa-mono']}`}>
            pack {health.kb.packVersion}
          </span>
        </>
      ) : null}

      {state === 'pending' ? (
        <span className={styles['oaa-pending']}>
          <span className={styles['oaa-timer']} aria-label="Время обработки запроса">
            {formatElapsed(elapsedMs)}
          </span>
          <button type="button" className={styles['oaa-cancel']} onClick={onCancel}>
            Отмена
          </button>
        </span>
      ) : null}
    </div>
  )
}
