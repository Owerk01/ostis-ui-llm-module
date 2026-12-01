import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'

import { AssistantPanel } from './index'
import { ScClient } from 'ts-sc-client'
import { DEFAULT_SC_URL, ScMemoryTransport } from './transport/scMemory'

const container = document.getElementById('root')
if (!container) throw new Error('Не найден #root')

createRoot(container).render(
  <StrictMode>
    <AssistantPanel transport={new ScMemoryTransport(new ScClient(DEFAULT_SC_URL))} />
  </StrictMode>,
)
