import { useEffect, useRef, useState } from 'react'
import { askDemoQuestion } from './api'
import DemoComparison from './DemoComparison'
import { Feedback, Panel, Stats } from './ui'

const questions = [
  'How does caching save compute?',
  'Why does reusing an answer reduce model work?',
  'What does AquaCompute AI do?',
  'How are water and energy figures calculated?',
  'How does AquaCompute estimate energy use and water footprint?',
  'Does AquaCompute apply optimizations automatically?',
]
const emptyCounts = { model: 0, synthetic: 0, avoided: 0 }
const cacheLabels = { exact: 'Exact', normalized: 'Normalized', faq_paraphrase: 'FAQ paraphrase', semantic: 'Semantic hit' }

export default function AIDemo({ application }) {
  const [runId, setRunId] = useState(() => globalThis.crypto.randomUUID())
  const [question, setQuestion] = useState(questions[0])
  const [answer, setAnswer] = useState(null)
  const [counts, setCounts] = useState(emptyCounts)
  const [pending, setPending] = useState(false)
  const [error, setError] = useState('')
  const active = useRef(null)

  useEffect(() => () => active.current?.abort(), [])

  async function submit(event) {
    event.preventDefault()
    if (!application || active.current || !question.trim()) return
    const controller = new AbortController()
    active.current = controller
    setPending(true)
    setError('')
    try {
      const result = await askDemoQuestion(application.id, { run_id: runId, question }, controller.signal)
      setAnswer(result)
      setCounts((previous) => ({
        model: previous.model + result.model_calls,
        synthetic: previous.synthetic + result.synthetic_calls,
        avoided: previous.avoided + Number(result.cache_status === 'hit' && !result.synthetic),
      }))
    } catch (failure) {
      if (!controller.signal.aborted) setError(failure.message)
    } finally {
      active.current = null
      if (!controller.signal.aborted) setPending(false)
    }
  }

  function reset() {
    setRunId(globalThis.crypto.randomUUID())
    setCounts(emptyCounts)
    setAnswer(null)
    setError('')
  }

  return (
    <>
      <Panel title="AquaCompute AI assistant">
        <p>Ask a question, then reword it to see whether the assistant can reuse the saved answer.</p>
        <p>Use a sample question or non-sensitive text. The configured provider may receive it.</p>
        {!application && <Feedback><a href="#/dashboard/connect">Register an application</a> to run the demo.</Feedback>}
        <form className="dash-form dash-experiment-form" onSubmit={submit}>
          <label>Question
            <textarea rows={2} required maxLength={500} value={question} disabled={pending}
              onChange={(event) => setQuestion(event.target.value)} />
          </label>
          <div className="dash-inline">
            {questions.map((sample) => (
              <button type="button" className="dash-button dash-button--outline" key={sample} disabled={pending}
                onClick={() => setQuestion(sample)}>{sample}</button>
            ))}
          </div>
          <div className="dash-inline">
            <button className="dash-button" type="submit" disabled={!application || pending || !question.trim()}>Ask assistant</button>
            <button type="button" className="dash-button dash-button--outline" disabled={pending} onClick={reset}>Start fresh cache</button>
          </div>
        </form>
        {pending && <Feedback tone="loading">Waiting for an answer…</Feedback>}
        {error && <Feedback tone="error">{error}</Feedback>}
      </Panel>
      <Stats items={[
        { label: 'Generation calls this run', value: counts.model },
        { label: 'Generation calls avoided', value: counts.avoided },
        { label: 'Synthetic answers generated', value: counts.synthetic },
        { label: 'Latest cache status', value: answer?.cache_match === 'semantic' ? 'Semantic hit' : answer ? (answer.cache_status === 'hit' ? 'Hit' : 'Miss') : 'Ready' },
      ]} />
      {answer && (
        <Panel title="Answer">
          <p className="dash-source-tag" data-demo={answer.synthetic}>
            {answer.synthetic ? 'Synthetic fallback · Built-in FAQ' : answer.provider + ' · ' + answer.model}
          </p>
          <p>{answer.answer}</p>
          <Feedback tone="success">
            {answer.cache_match === 'semantic' ? 'Semantic hit. No generation call.' :
              answer.cache_status === 'hit' ? `Cache hit · ${cacheLabels[answer.cache_match] ?? 'Cached answer'}. No generation call.` :
              'Cache miss. Model calls for this answer: ' + answer.model_calls + '.'}
          </Feedback>
          {answer.note && <Feedback>{answer.note}</Feedback>}
        </Panel>
      )}
      <DemoComparison key={application?.id} application={application} />
    </>
  )
}
