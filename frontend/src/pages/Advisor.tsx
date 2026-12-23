import { useEffect, useRef, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { ArrowUp } from 'lucide-react'
import { get, streamAdvisorChat, type AdvisorStatus } from '../api'
import { ErrorText, PageHeader } from '../ui'

interface ChatMessage {
  role: 'user' | 'assistant'
  content: string
  tools: string[] // tool-activity chips shown on assistant messages
  error?: boolean
}

const TOOL_LABELS: Record<string, string> = {
  get_net_worth_summary: 'checking your net worth…',
  get_positions: 'checking your portfolio…',
  get_spending_by_category: 'analyzing your spending…',
  get_monthly_cashflow: 'computing your cashflow…',
  search_transactions: 'searching your transactions…',
  get_quote: 'fetching live prices…',
  get_price_history: 'loading price history…',
  get_market_overview: 'scanning the market…',
  get_instrument_news: 'reading the news…',
}

const EXAMPLES = [
  'How much did I spend on groceries last month?',
  'How is my portfolio doing?',
  'Where could I save money?',
]

/** Minimal markdown-ish rendering: paragraphs, **bold** and lists. */
function renderInline(text: string, key: number) {
  const parts = text.split(/\*\*(.+?)\*\*/g)
  return (
    <span key={key}>
      {parts.map((part, i) => (i % 2 === 1 ? <strong key={i}>{part}</strong> : part))}
    </span>
  )
}

function Markdownish({ text }: { text: string }) {
  const blocks = text.split(/\n{2,}/)
  return (
    <div className="space-y-2">
      {blocks.map((block, bi) => {
        const lines = block.split('\n')
        const isList = lines.every((l) => /^\s*([-*•]|\d+[.)])\s+/.test(l) || l.trim() === '')
        if (isList && lines.some((l) => l.trim() !== '')) {
          return (
            <ul key={bi} className="list-disc space-y-1 pl-5">
              {lines
                .filter((l) => l.trim() !== '')
                .map((l, li) => (
                  <li key={li}>{renderInline(l.replace(/^\s*([-*•]|\d+[.)])\s+/, ''), li)}</li>
                ))}
            </ul>
          )
        }
        return (
          <p key={bi} className="whitespace-pre-wrap">
            {lines.map((l, li) => (
              <span key={li}>
                {li > 0 && <br />}
                {renderInline(l, li)}
              </span>
            ))}
          </p>
        )
      })}
    </div>
  )
}

function SetupCard({ status }: { status: AdvisorStatus }) {
  return (
    <div className="max-w-xl space-y-4">
      <h2>The advisor needs a key first</h2>
      <p className="text-muted">
        No API key was found for {status.provider}. Get one from the provider (Groq has a free
        tier) and add it to backend/.env:
      </p>
      <pre className="overflow-x-auto rounded-lg bg-panel p-4 text-sm">
        {'ADVISOR_PROVIDER=groq\nADVISOR_API_KEY=gsk_...'}
      </pre>
      <p className="text-muted">
        Then restart the backend. The README lists every supported provider under AI Advisor.
      </p>
    </div>
  )
}

export default function Advisor() {
  const status = useQuery({
    queryKey: ['advisor-status'],
    queryFn: () => get<AdvisorStatus>('/api/advisor/status'),
  })

  const [messages, setMessages] = useState<ChatMessage[]>([])
  const [input, setInput] = useState('')
  const [conversationId, setConversationId] = useState<string | undefined>()
  const [busy, setBusy] = useState(false)
  const bottomRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (messages.length > 0) bottomRef.current?.scrollIntoView({ block: 'end' })
  }, [messages])

  const send = async () => {
    const message = input.trim()
    if (!message || busy) return
    setInput('')
    setBusy(true)
    setMessages((prev) => [
      ...prev,
      { role: 'user', content: message, tools: [] },
      { role: 'assistant', content: '', tools: [] },
    ])
    const patchLast = (fn: (m: ChatMessage) => ChatMessage) =>
      setMessages((prev) => [...prev.slice(0, -1), fn(prev[prev.length - 1])])
    try {
      await streamAdvisorChat({ message, conversation_id: conversationId }, (event) => {
        if (event.type === 'tool') {
          patchLast((m) => ({ ...m, tools: [...m.tools, event.name] }))
        } else if (event.type === 'delta') {
          patchLast((m) => ({ ...m, content: m.content + event.text }))
        } else if (event.type === 'done') {
          setConversationId(event.conversation_id)
        } else if (event.type === 'error') {
          patchLast((m) => ({ ...m, content: m.content || event.message, error: true }))
        }
      })
    } catch (err) {
      patchLast((m) => ({ ...m, content: String(err), error: true }))
    } finally {
      setBusy(false)
    }
  }

  const newConversation = () => {
    setMessages([])
    setConversationId(undefined)
  }

  return (
    <div className="flex min-h-[calc(100dvh-8.5rem)] flex-col md:min-h-[calc(100dvh-4rem)]">
      <PageHeader title="Advisor">
        {messages.length > 0 && (
          <button className="btn btn-plain" onClick={newConversation} disabled={busy}>
            New conversation
          </button>
        )}
      </PageHeader>
      <ErrorText error={status.error} />

      {status.data && !status.data.configured ? (
        <SetupCard status={status.data} />
      ) : (
        <>
          <div className="flex-1 space-y-5 pb-6">
            {messages.length === 0 && (
              <div className="text-muted">
                <p className="mb-3">Ask about your own finances, for example:</p>
                <ul>
                  {EXAMPLES.map((example) => (
                    <li key={example}>
                      <button
                        className="row min-h-12 text-ink hover:text-muted"
                        onClick={() => setInput(example)}
                      >
                        {example}
                      </button>
                    </li>
                  ))}
                </ul>
              </div>
            )}
            {messages.map((m, i) => (
              <div key={i} className={m.role === 'user' ? 'flex justify-end' : ''}>
                <div
                  className={
                    m.role === 'user'
                      ? 'max-w-[85%] rounded-2xl bg-raised px-4 py-3 break-words'
                      : `max-w-2xl break-words ${m.error ? 'text-loss' : ''}`
                  }
                >
                  {m.tools.length > 0 && (
                    <ul className="mb-2 text-sm text-muted">
                      {m.tools.map((tool, ti) => (
                        <li key={ti}>{TOOL_LABELS[tool] ?? tool}</li>
                      ))}
                    </ul>
                  )}
                  {m.content ? (
                    <Markdownish text={m.content} />
                  ) : (
                    m.role === 'assistant' && <span className="text-muted">Thinking…</span>
                  )}
                </div>
              </div>
            ))}
            <div ref={bottomRef} className="scroll-mb-40" />
          </div>

          <div className="sticky bottom-[calc(4rem+env(safe-area-inset-bottom))] bg-ground pt-2 pb-3 md:bottom-0">
            <div className="flex gap-2">
              <input
                aria-label="Your question"
                className="field"
                placeholder="Ask a question"
                value={input}
                onChange={(e) => setInput(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' && !e.shiftKey) {
                    e.preventDefault()
                    send()
                  }
                }}
                disabled={busy}
              />
              <button
                aria-label="Send"
                className="btn btn-primary w-11 shrink-0 px-0"
                onClick={send}
                disabled={busy || !input.trim()}
              >
                <ArrowUp size={20} aria-hidden="true" />
              </button>
            </div>
            <p className="mt-2 text-sm text-muted">
              Not financial advice, and it can be wrong. Your question and the figures it looks up
              go to {status.data?.provider ?? 'the AI provider'}.
            </p>
          </div>
        </>
      )}
    </div>
  )
}
