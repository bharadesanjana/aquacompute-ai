import { useEffect, useId, useRef, useState } from 'react'
import { loadDemoCapabilities, runDemoComparison } from './api'
import { Feedback, Panel } from './ui'
import { useApiData } from './useApiData'

const hitLabels = {
  semantic: 'Semantic hit',
  faq_paraphrase: 'FAQ paraphrase hit',
  exact: 'Exact hit',
  normalized: 'Normalized hit',
}
const duration = (ms) => (ms / 1000).toFixed(2) + ' s'
function energy(wh) {
  const amount = wh !== 0 && Math.abs(wh) < 0.000001 ? wh.toExponential(3) : wh.toFixed(6)
  return amount + ' Wh'
}

const timing = (ms) => Number.isFinite(ms) ? duration(ms) : 'Unavailable'

function QuestionComparison({ off, on }) {
  const [expanded, setExpanded] = useState(false)
  const answersId = useId()
  return (
    <>
      <tr>
        <th scope="row">
          <button type="button" className="demo-question-toggle" aria-expanded={expanded} aria-controls={answersId}
            onClick={() => setExpanded(!expanded)}>{off.question}</button>
        </th>
        {[off, on].map((row, index) => (
          <td key={index}>
            <strong>{row.cache_status === 'hit' ? hitLabels[row.cache_match] : 'Generated'}</strong>
            <span>{duration(row.elapsed_ms)}</span>
          </td>
        ))}
      </tr>
      <tr id={answersId} hidden={!expanded}>
        <td colSpan={3}>
          <div className="demo-comparison-grid demo-comparison-answers">
            <div><h4>Caching off answer</h4><p>{off.answer}</p></div>
            <div><h4>Caching on answer</h4><p>{on.answer}</p></div>
          </div>
        </td>
      </tr>
    </>
  )
}

function watts(value) {
  const number = Number(value)
  return value.trim() && Number.isFinite(number) && number >= 0 ? number : null
}

function estimate(pass, generationWatts, lookupWatts) {
  if (!pass || generationWatts === null || lookupWatts === null ||
      !Number.isFinite(pass.generation_ms) || !Number.isFinite(pass.embedding_and_cache_ms)) return null
  const wh = (generationWatts * pass.generation_ms + lookupWatts * pass.embedding_and_cache_ms) / 3_600_000
  return Number.isFinite(wh) ? wh : null
}

export default function DemoComparison({ application }) {
  const [input, setInput] = useState('')
  const [pending, setPending] = useState(false)
  const [result, setResult] = useState(null)
  const [error, setError] = useState('')
  const [generationPower, setGenerationPower] = useState('')
  const [lookupPower, setLookupPower] = useState('')
  const generationWatts = watts(generationPower)
  const lookupWatts = watts(lookupPower)
  const offEnergy = estimate(result?.off, generationWatts, lookupWatts)
  const onEnergy = estimate(result?.on, generationWatts, lookupWatts)
  const difference = onEnergy === null || offEnergy === null ? null : onEnergy - offEnergy
  const active = useRef(null)
  const assumptions = useRef(null)
  const capabilities = useApiData(loadDemoCapabilities, application?.id ?? null)
  useEffect(() => () => active.current?.abort(), [])

  function editPowerAssumptions() {
    assumptions.current.open = true
    assumptions.current.querySelector('input')?.focus()
  }

  async function submit(event) {
    event.preventDefault()
    if (!capabilities.data?.comparison_enabled || active.current) return
    const questions = input.split('\n').map((line) => line.trim()).filter(Boolean)
    setResult(null)
    if (questions.length < 2 || questions.length > 6 || questions.some((question) => question.length > 500)) {
      setError('Enter 2–6 questions, one per line, with up to 500 characters per question.')
      return
    }
    const controller = new AbortController()
    active.current = controller
    setPending(true)
    setError('')
    try {
      setResult(await runDemoComparison(application.id, questions, controller.signal))
    } catch (failure) {
      if (!controller.signal.aborted) setError(failure.message)
    } finally {
      active.current = null
      if (!controller.signal.aborted) setPending(false)
    }
  }

  return (
    <>
      <Panel title="Caching off vs. on">
        {capabilities.loading && <Feedback tone="loading">Checking comparison availability…</Feedback>}
        {capabilities.error && <Feedback tone="error">{capabilities.error}</Feedback>}
        {capabilities.data?.comparison_disabled_reason && <Feedback>{capabilities.data.comparison_disabled_reason}</Feedback>}
        {capabilities.data?.comparison_enabled && <>
        <form className="dash-form dash-experiment-form" onSubmit={submit}>
          <label>Comparison questions
            <textarea rows={4} maxLength={3006} required disabled={pending} value={input}
              onChange={(event) => setInput(event.target.value)} />
          </label>
          <p>Enter 2–6 questions, one per line. Both runs use the same local Ollama model. The caching run starts with a fresh cache.</p>
          <div><button className="dash-button" type="submit" disabled={!application || pending}>Run comparison</button></div>
        </form>
        <details className="demo-energy-assumptions" ref={assumptions}>
          <summary>Energy assumptions</summary>
          <div className="dash-form">
            <label>Average generation power (W)
              <input type="number" min="0" step="any" value={generationPower}
                onChange={(event) => setGenerationPower(event.target.value)} />
            </label>
            <label>Average embedding and cache lookup power (W)
              <input type="number" min="0" step="any" value={lookupPower}
                onChange={(event) => setLookupPower(event.target.value)} />
            </label>
          </div>
        </details>
        </>}
        {pending && <Feedback tone="loading">Warming the local models and running both passes…</Feedback>}
        {error && <Feedback tone="error">{error}</Feedback>}
      </Panel>
      {result && (
        <Panel title="Comparison results">
          <p>{result.provider} · {result.model}</p>
          <div className="demo-comparison-grid demo-comparison-results">
            {['off', 'on'].map((mode) => {
              const pass = result[mode]
              const estimateWh = mode === 'off' ? offEnergy : onEnergy
              return (
                <section key={mode} aria-label={'Caching ' + mode}>
                  <h3>Caching {mode}</h3>
                  <dl>
                    <div><dt>Generation calls</dt><dd>{pass.generation_calls}</dd></div>
                    <div><dt>Calls avoided</dt><dd>{pass.calls_avoided}</dd></div>
                    <div><dt>Total response time</dt><dd>{duration(pass.elapsed_ms)}</dd></div>
                    <div><dt>Estimated energy consumed (Wh)</dt><dd>{estimateWh === null
                      ? <button className="demo-power-link" type="button" onClick={editPowerAssumptions}>Add power assumptions</button>
                      : energy(estimateWh)}</dd></div>
                  </dl>
                </section>
              )
            })}
          </div>
          {difference !== null && <p className="demo-energy-difference"><strong>Estimated energy difference (on minus off)</strong>{' '}
            {(difference > 0 ? '+' : '') + energy(difference)}</p>}
          <table className="demo-comparison-table" aria-label="Question comparison">
            <thead><tr><th scope="col">Question</th><th scope="col">Caching off</th><th scope="col">Caching on</th></tr></thead>
            <tbody>
              {result.off.questions.map((row, index) => (
                <QuestionComparison key={index} off={row} on={result.on.questions[index]} />
              ))}
            </tbody>
          </table>
          <details className="demo-energy-assumptions">
            <summary>Measurement details</summary>
            <p>Response time excludes warm-up and includes any embedding and cache lookups.</p>
            <table className="demo-comparison-table" aria-label="Timing breakdown">
              <thead><tr><th scope="col">Operation</th><th scope="col">Caching off</th><th scope="col">Caching on</th></tr></thead>
              <tbody>
                <tr><th scope="row">Generation time</th><td>{timing(result.off.generation_ms)}</td><td>{timing(result.on.generation_ms)}</td></tr>
                <tr><th scope="row">Embedding and cache lookup time</th><td>{timing(result.off.embedding_and_cache_ms)}</td><td>{timing(result.on.embedding_and_cache_ms)}</td></tr>
              </tbody>
            </table>
            {difference !== null && <p>Power assumptions are {generationWatts} W for generation and {lookupWatts} W for embedding and cache lookups.</p>}
            <p>Estimated energy is the sum of watts × seconds ÷ 3,600 for each operation.</p>
          </details>
        </Panel>
      )}
    </>
  )
}
