import { useEffect, useRef, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { get, streamAdvisorChat, type AdvisorStatus } from '../api'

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
    <div className="mx-auto max-w-xl rounded-xl bg-white p-8 shadow-sm">
      <div className="mb-3 text-4xl">🤖</div>
      <h2 className="mb-2 text-lg font-semibold">Advisor not configured</h2>
      <p className="mb-4 text-sm text-slate-600">
        No API key found for provider <code className="rounded bg-slate-100 px-1">{status.provider}</code>.
        Get a free key (Groq works out of the box) and set it in <code className="rounded bg-slate-100 px-1">backend/.env</code>:
      </p>
      <pre className="mb-4 rounded-lg bg-slate-900 p-4 text-xs text-slate-100">
        {'ADVISOR_PROVIDER=groq\nADVISOR_API_KEY=gsk_...'}
      </pre>
      <p className="text-sm text-slate-600">
        See the <strong>AI Advisor</strong> section of the README for all supported providers
        (Groq, Gemini, Mistral, OpenRouter, Ollama, Anthropic). Restart the backend after editing.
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
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' })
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
    <div className="flex h-full flex-col space-y-4">
      <div className="flex items-center justify-between">
        <h1 className="text-2xl font-bold">Advisor</h1>
        <div className="flex items-center gap-3 text-sm">
          {status.data?.configured && (
            <span className="text-slate-400">
              {status.data.provider} · {status.data.model}
            </span>
          )}
          <button
            className="rounded-lg bg-slate-200 px-3 py-2 font-medium text-slate-700 hover:bg-slate-300 disabled:opacity-50"
            onClick={newConversation}
            disabled={busy || messages.length === 0}
          >
            ✨ New conversation
          </button>
        </div>
      </div>

      <div className="rounded-lg border border-amber-200 bg-amber-50 px-4 py-2 text-sm text-amber-800">
        ⚠️ Educational analysis, not financial advice. The AI can make mistakes — verify before acting.
      </div>

      {status.data && !status.data.configured ? (
        <SetupCard status={status.data} />
      ) : (
        <>
          <div className="flex-1 space-y-4 overflow-y-auto rounded-xl bg-white p-5 shadow-sm">
            {messages.length === 0 && (
              <div className="py-16 text-center text-sm text-slate-400">
                <div className="mb-2 text-3xl">🤖</div>
                Ask about your finances — e.g. “How is my portfolio doing?”,
                “Quanto ho speso in spesa il mese scorso?”, “What's moving in the market today?”
              </div>
            )}
            {messages.map((m, i) => (
              <div key={i} className={`flex ${m.role === 'user' ? 'justify-end' : 'justify-start'}`}>
                <div
                  className={`max-w-[80%] rounded-2xl px-4 py-3 text-sm ${
                    m.role === 'user'
                      ? 'bg-indigo-600 text-white'
                      : m.error
                        ? 'border border-red-200 bg-red-50 text-red-700'
                        : 'bg-slate-100 text-slate-800'
                  }`}
                >
                  {m.tools.length > 0 && (
                    <div className="mb-2 flex flex-wrap gap-1.5">
                      {m.tools.map((tool, ti) => (
                        <span
                          key={ti}
                          className="rounded-full bg-indigo-100 px-2 py-0.5 text-xs text-indigo-700"
                        >
                          🔍 {TOOL_LABELS[tool] ?? tool}
                        </span>
                      ))}
                    </div>
                  )}
                  {m.content ? (
                    <Markdownish text={m.content} />
                  ) : (
                    m.role === 'assistant' && <span className="animate-pulse text-slate-400">thinking…</span>
                  )}
                </div>
              </div>
            ))}
            <div ref={bottomRef} />
          </div>

          <div className="flex gap-2">
            <input
              className="flex-1 rounded-lg border border-slate-300 px-4 py-3 text-sm focus:border-indigo-500 focus:outline-none"
              placeholder="Ask about your portfolio, spending, or the market… (Enter to send)"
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
              className="rounded-lg bg-indigo-600 px-5 py-3 text-sm font-medium text-white hover:bg-indigo-700 disabled:opacity-50"
              onClick={send}
              disabled={busy || !input.trim()}
            >
              {busy ? '…' : 'Send'}
            </button>
          </div>
        </>
      )}
    </div>
  )
}
