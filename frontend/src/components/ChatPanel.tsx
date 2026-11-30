import { useRef, useState } from 'react'
import type { FormEvent, KeyboardEvent } from 'react'
import { ArrowUp, Check, ChevronDown, LoaderCircle, Sparkles } from 'lucide-react'
import { streamChat } from '../api/client'
import type { AgentChart, AgentStep, ChatResult } from '../types/analytics'
import {
  CartesianGrid,
  Line,
  LineChart,
  Bar,
  BarChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'

interface Message {
  id: string
  role: 'user' | 'assistant'
  content: string
  result?: Omit<ChatResult, 'conversation_token'>
  steps?: AgentStep[]
  pending?: boolean
}

const suggestedQuestions = [
  'Why did campaign ROAS change this week?',
  'Which products drove the most revenue?',
  'Compare this month with last month.',
]

function AgentChartView({ chart }: { chart: AgentChart }) {
  const Chart = chart.type === 'bar' ? BarChart : LineChart
  const Mark = chart.type === 'bar' ? Bar : Line
  return (
    <div className="chat-chart" role="img" aria-label={chart.title}>
      <h3>{chart.title}</h3>
      <ResponsiveContainer width="100%" height={176}>
        <Chart data={chart.data} margin={{ top: 8, right: 8, bottom: 0, left: -12 }}>
          <CartesianGrid vertical={false} stroke="var(--color-rule)" />
          <XAxis
            dataKey={chart.x_key}
            interval={0}
            minTickGap={0}
            angle={-28}
            textAnchor="end"
            height={48}
            tickFormatter={(value: string | number) => {
              const label = String(value)
              return label.length > 18 ? `${label.slice(0, 16)}…` : label
            }}
            tick={{ fill: 'var(--color-muted)', fontSize: 11 }}
            tickLine={false}
            axisLine={false}
            label={{ value: chart.x_axis_label, position: 'insideBottom', fill: 'var(--color-muted)', fontSize: 10 }}
          />
          <YAxis
            tickFormatter={(value: number) => chart.value_format === 'currency' ? `$${Math.round(value).toLocaleString()}` : chart.value_format === 'ratio' ? `${value.toFixed(1)}×` : value.toLocaleString()}
            tick={{ fill: 'var(--color-muted)', fontSize: 11 }}
            tickLine={false}
            axisLine={false}
            label={{ value: chart.y_axis_label, angle: -90, position: 'insideLeft', fill: 'var(--color-muted)', fontSize: 10 }}
          />
          <Tooltip
            contentStyle={{
              background: 'var(--color-paper-2)',
              border: '1px solid var(--color-rule)',
              borderRadius: 'var(--radius-card)',
              color: 'var(--color-ink)',
            }}
          />
          {chart.series.map((series) => (
            <Mark
              key={series.key}
              dataKey={series.key}
              name={series.name}
              type="monotone"
              stroke="var(--color-accent)"
              fill="var(--color-accent)"
              strokeWidth={2}
              dot={false}
              maxBarSize={24}
            />
          ))}
        </Chart>
      </ResponsiveContainer>
    </div>
  )
}

function AgentSteps({ steps, pending }: { steps: AgentStep[]; pending: boolean }) {
  if (!steps.length) return null
  return (
    <ol className="agent-steps" aria-label="Analyst progress" aria-live="polite">
      {steps.map((step, index) => {
        const active = pending && index === steps.length - 1
        return (
          <li key={`${step.name}-${index}`} className={active ? 'step-active' : ''}>
            {active ? <LoaderCircle size={14} className="step-spinner" aria-hidden="true" /> : <Check size={14} aria-hidden="true" />}
            <span>{step.message}</span>
          </li>
        )
      })}
    </ol>
  )
}

export function ChatPanel() {
  const [messages, setMessages] = useState<Message[]>([])
  const [question, setQuestion] = useState('')
  const [conversationId, setConversationId] = useState<string | null>(null)
  const [conversationToken, setConversationToken] = useState<string | null>(null)
  const [sending, setSending] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const scrollRef = useRef<HTMLDivElement>(null)

  const submit = async (value: string) => {
    const trimmed = value.trim()
    if (!trimmed || sending) return
    const userId = crypto.randomUUID()
    const assistantId = crypto.randomUUID()
    setQuestion('')
    setError(null)
    setSending(true)
    setMessages((current) => [
      ...current,
      { id: userId, role: 'user', content: trimmed },
      { id: assistantId, role: 'assistant', content: '', steps: [], pending: true },
    ])

    try {
      const result = await streamChat(trimmed, conversationId, conversationToken, (step) => {
        setMessages((current) => current.map((message) =>
          message.id === assistantId
            ? { ...message, steps: [...(message.steps ?? []), step] }
            : message,
        ))
      })
      setConversationId(result.conversation_id)
      const { conversation_token, ...visibleResult } = result
      setConversationToken(conversation_token)
      setMessages((current) => current.map((message) =>
        message.id === assistantId
          ? { ...message, content: result.answer, result: visibleResult, pending: false }
          : message,
      ))
    } catch (requestError) {
      const message = requestError instanceof Error ? requestError.message : 'The analyst could not complete this request.'
      setError(message)
      setMessages((current) => current.map((item) =>
        item.id === assistantId
          ? { ...item, content: 'I could not complete that analysis. Check the connection and try again.', pending: false }
          : item,
      ))
    } finally {
      setSending(false)
      requestAnimationFrame(() => scrollRef.current?.scrollTo({ top: scrollRef.current.scrollHeight, behavior: 'smooth' }))
    }
  }

  const onSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    void submit(question)
  }

  const onKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === 'Enter' && !event.shiftKey) {
      event.preventDefault()
      void submit(question)
    }
  }

  return (
    <section className="chat-panel" aria-labelledby="analyst-title">
      <header className="chat-heading">
        <div className="chat-title-icon"><Sparkles size={17} aria-hidden="true" /></div>
        <div>
          <h2 id="analyst-title">Ask the analyst</h2>
          <p>Retail data, with the working shown</p>
        </div>
        <span className="chat-mode">Analyst</span>
      </header>

      <div className="chat-messages" ref={scrollRef} aria-live="polite">
        {messages.length === 0 && (
          <div className="chat-empty">
            <p>Ask a question about revenue, products, or campaigns.</p>
            <div className="suggested-questions">
              {suggestedQuestions.map((suggestion) => (
                <button key={suggestion} type="button" onClick={() => void submit(suggestion)}>
                  {suggestion}
                </button>
              ))}
            </div>
          </div>
        )}
        {messages.map((message) => (
          <article className={`chat-message message-${message.role}`} key={message.id}>
            {message.role === 'assistant' && <span className="message-label">Analyst</span>}
            <p className="message-content">{message.content || (message.pending ? 'Working through the query…' : '')}</p>
            {message.result?.llm_fallback_used && (
              <p className="query-interpretation" role="status">
                The model provider was unavailable; this answer used the configured mock fallback.
              </p>
            )}
            {message.result?.token_usage ? (
              <p className="query-interpretation">
                Model usage: {message.result.token_usage} tokens. Estimated cost: $
                {(message.result.estimated_cost_usd ?? 0).toFixed(6)}.
              </p>
            ) : null}
            {message.result?.interpretation && <p className="query-interpretation">{message.result.interpretation}</p>}
            {message.result?.truncated && (
              <p className="query-interpretation">Results were shortened to fit the response limit.</p>
            )}
            {message.result?.plan?.notes.map((note) => (
              <p className="query-interpretation" key={note}>{note}</p>
            ))}
            {message.result?.suggestions && message.result.suggestions.length > 0 && (
              <ul className="clarification-suggestions">
                {message.result.suggestions.map((suggestion) => <li key={suggestion}>{suggestion}</li>)}
              </ul>
            )}
            {message.steps && <AgentSteps steps={message.steps} pending={message.pending ?? false} />}
            {message.result?.chart && <AgentChartView chart={message.result.chart} />}
            {message.result?.sql && (
              <details className="sql-details">
                <summary>View query <ChevronDown size={14} aria-hidden="true" /></summary>
                <pre><code>{message.result.sql}</code></pre>
              </details>
            )}
          </article>
        ))}
      </div>

      {error && <p className="chat-error" role="alert">{error}</p>}

      <form className="chat-composer" onSubmit={onSubmit}>
        <label className="visually-hidden" htmlFor="analyst-question">Ask a business question</label>
        <textarea
          id="analyst-question"
          name="question"
          value={question}
          onChange={(event) => setQuestion(event.target.value)}
          onKeyDown={onKeyDown}
          placeholder="Ask about your retail data"
          rows={2}
          required
          aria-describedby="chat-hint"
        />
        <div className="composer-bottom">
          <span id="chat-hint">Enter to send, Shift + Enter for a new line</span>
          <button type="submit" className="send-button" disabled={sending || !question.trim()} aria-label={sending ? 'Analyst is working' : 'Send question'}>
            {sending ? <LoaderCircle size={17} className="step-spinner" aria-hidden="true" /> : <ArrowUp size={17} aria-hidden="true" />}
          </button>
        </div>
      </form>
    </section>
  )
}
