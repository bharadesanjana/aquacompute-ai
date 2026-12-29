import { useState } from 'react'
import { loadExperiments, loadGeminiExperiments, runGeminiExperiment, runOptimizationExperiment } from './api'
import { number } from './data'
import { BarChart, DataTable, Feedback, Panel } from './ui'
import { useApiData } from './useApiData'

const exact = new Intl.NumberFormat('en', { maximumSignificantDigits: 7 })
const elapsed = new Intl.NumberFormat('en', { maximumFractionDigits: 3 })
const observedMetrics = [
  ['requests', 'Workload requests'],
  ['executions', 'Synthetic model executions'],
  ['cache_hits', 'Cache hits'],
  ['input_tokens', 'Input tokens processed'],
  ['output_tokens', 'Output tokens generated'],
  ['thinking_tokens', 'Thinking tokens'],
  ['total_tokens', 'Total tokens'],
  ['elapsed_ms', 'Elapsed time', ' ms', elapsed.format],
]
const chartMetrics = new Set(['executions', 'cache_hits', 'total_tokens', 'elapsed_ms'])
const estimateMetrics = [
  ['energy_kwh', 'Energy', ' kWh'],
  ['direct_water_l', 'Direct water', ' L'],
  ['indirect_water_l', 'Indirect water', ' L'],
  ['total_water_l', 'Total water', ' L'],
]
const energyFields = [
  ['wh_per_execution', 'Energy per execution (Wh)'],
  ['wh_per_cache_hit', 'Energy per cache hit (Wh)'],
]
const waterFields = [
  ['cooling_l_per_kwh', 'Cooling water intensity (L/kWh)'],
  ['electricity_l_per_kwh', 'Electricity water intensity (L/kWh)'],
]

const geminiModel = /^gemini-[A-Za-z0-9][A-Za-z0-9._-]{0,79}$/

function geminiRunBlocker({ application, history, model, prompt, confirmed }) {
  if (!application) return 'Select a registered application.'
  if (history.loading) return 'Checking Gemini readiness…'
  if (history.error) return 'Could not check Gemini readiness. Retry the request below.'
  if (history.data?.key_configured !== true) return 'Set GEMINI_API_KEY in the backend environment, restart FastAPI, then recheck readiness.'
  if (!geminiModel.test(model.trim())) return 'Enter a valid Gemini model ID, such as the default shown.'
  if (!prompt.trim()) return 'Enter a test prompt.'
  if (!confirmed) return 'Confirm consent for the current prompt and model to enable the run.'
  return ''
}

export function GeminiRunControls({ application, history, model, prompt, confirmed, running, onConfirm }) {
  const blocker = geminiRunBlocker({ application, history, model, prompt, confirmed })
  return (
    <>
      <label className="dash-checkbox">
        <input type="checkbox" checked={confirmed} disabled={running || history.data?.key_configured !== true}
          onChange={(event) => onConfirm(event.target.checked)} />
        I want to send this prompt to Gemini using the configured backend key.
      </label>
      <Feedback id="gemini-run-status" tone={running ? 'loading' : 'info'}>
        {running ? 'Running Gemini experiment…' : blocker || 'Ready to submit. Model access is checked by the live request.'}
      </Feedback>
      <button className="dash-button" type="submit" disabled={running || Boolean(blocker)} aria-describedby="gemini-run-status">
        Run Live Gemini Experiment
      </button>
    </>
  )
}

function AssumptionInputs({ fields, values, onChange, disabled }) {
  return fields.map(([id, label]) => (
    <label key={id}>{label}
      <input type="number" inputMode="decimal" step="any" min="0" max="1000000" required
        disabled={disabled} value={values[id] ?? ''} onChange={(event) => onChange(id, event.target.value)} />
    </label>
  ))
}

function reduction(value) {
  if (value === null || value === undefined) return '—'
  if (value === 0) return 'No change'
  return number.format(Math.abs(value)) + (value < 0 ? '% increase' : '% reduction')
}

function ComparisonTable({ metrics, values }) {
  return (
    <DataTable columns={['Metric', 'Baseline', 'With caching', 'Change from baseline']} rows={
      metrics.filter(([key]) => key in values.baseline).map(([key, label, unit = '', format = exact.format]) => ({
        key,
        cells: [
          label,
          values.baseline[key] === null ? 'Unavailable' : format(values.baseline[key]) + unit,
          values.cached[key] === null ? 'Unavailable' : format(values.cached[key]) + unit,
          reduction(values.reductions_percent[key]),
        ],
      }))
    } />
  )
}

export function ExperimentResults({ run }) {
  const estimates = run.conditional_estimates
  const gemini = run.kind === 'gemini'
  const metrics = gemini ? observedMetrics.map((metric) => metric[0] === 'executions'
    ? ['executions', 'Provider executions'] : metric) : observedMetrics
  const charts = metrics.filter(([key]) => chartMetrics.has(key) && run.baseline[key] !== null && run.cached[key] !== null)
  return (
    <>
      <Panel title={'Recorded ' + (gemini ? 'Gemini' : 'synthetic') + ' results · Run ' + run.id}>
        {gemini ? (
          <p>{run.model} · {run.cache_status} cache at the start of the cached phase. {run.responses_match
            ? 'The ordered responses matched exactly.'
            : 'The ordered responses differed. Review output quality before relying on this comparison.'}</p>
        ) : <p>{run.baseline.requests} identical workload entries in each phase, using {run.unique_requests} unique inputs. The ordered responses matched exactly.</p>}
        <ComparisonTable metrics={metrics} values={run} />
        {gemini ? (
          <>
            <p>Gemini reports token counts for provider calls. Local cache hits generate no provider tokens. Elapsed time includes local handling and telemetry writes.</p>
            <p>Provider latency per call · Baseline: {run.baseline.provider_latency_ms.map((value) => elapsed.format(value) + ' ms').join(', ')} · With caching: {run.cached.provider_latency_ms.map((value) => elapsed.format(value) + ' ms').join(', ') || 'No provider calls'}</p>
            {run.response_previews && (
              <details className="dash-audit-settings">
                <summary>View responses from this run</summary>
                {['baseline', 'cached'].map((phase) => (
                  <div key={phase}>
                    <h3>{phase === 'baseline' ? 'Baseline' : 'With caching'}</h3>
                    <ol>{run.response_previews[phase].map((text, index) => <li key={index}>{text}</li>)}</ol>
                  </div>
                ))}
              </details>
            )}
          </>
        ) : <p>Token counts use the synthetic tokenizer. Elapsed time measures this run on the local server and varies across runs.</p>}
      </Panel>
      <div className="dash-grid-two">
        {charts.map(([key, label, unit = '', format = number.format]) => (
          <BarChart key={key} title={label} format={(value) => format(value) + unit} points={[
            { label: 'Baseline', value: run.baseline[key] },
            { label: 'With caching', value: run.cached[key], comparison: true },
          ]} />
        ))}
      </div>
      <Panel title="Conditional energy and water estimates">
        {estimates ? (
          <>
            <p>Assumptions for this run: {exact.format(estimates.assumptions.energy.wh_per_execution)} Wh per execution and {exact.format(estimates.assumptions.energy.wh_per_cache_hit)} Wh per cache hit.</p>
            {estimates.assumptions.water ? (
              <p>Water factors: {exact.format(estimates.assumptions.water.cooling_l_per_kwh)} L/kWh for cooling and {exact.format(estimates.assumptions.water.electricity_l_per_kwh)} L/kWh for electricity.</p>
            ) : <p>No water factors were supplied for this run.</p>}
            <ComparisonTable metrics={estimateMetrics} values={estimates} />
            <p>Energy equals executions × Wh per execution plus cache hits × Wh per hit, converted to kWh. Water equals estimated energy × the supplied factors.</p>
          </>
        ) : <p>No energy assumptions were supplied for this run. Energy and water estimates are unavailable.</p>}
      </Panel>
    </>
  )
}

function ExperimentMode({ application, gemini }) {
  const [revision, setRevision] = useState(0)
  const [includeEnergy, setIncludeEnergy] = useState(false)
  const [includeWater, setIncludeWater] = useState(false)
  const [values, setValues] = useState({})
  const [savedRuns, setSavedRuns] = useState([])
  const [selectedId, setSelectedId] = useState(null)
  const [running, setRunning] = useState(false)
  const [feedback, setFeedback] = useState({})
  const [model, setModel] = useState(null)
  const [prompt, setPrompt] = useState('In one sentence, explain why response caching can reduce repeated computation.')
  const [confirmed, setConfirmed] = useState(false)
  const history = useApiData(gemini ? loadGeminiExperiments : loadExperiments, application?.id ?? null, revision)
  const modelName = model ?? history.data?.default_model ?? ''
  const geminiControls = { application, history, model: modelName, prompt, confirmed, running }
  const mayRun = gemini ? !geminiRunBlocker(geminiControls) : Boolean(application)
  const merged = new Map([...(history.data?.experiments ?? []), ...savedRuns].map((run) => [run.id, run]))
  const runs = [...merged.values()].sort((left, right) => right.id - left.id).slice(0, 20)
  const selected = runs.find((run) => run.id === selectedId) ?? runs[0]

  function factors(fields) {
    return Object.fromEntries(fields.map(([key]) => [key, Number(values[key])]))
  }

  async function run(event) {
    event.preventDefault()
    if (!mayRun || running) return
    setRunning(true)
    setFeedback({})
    try {
      const assumptions = includeEnergy ? { energy: factors(energyFields) } : {}
      if (includeEnergy && includeWater) assumptions.water = factors(waterFields)
      const result = gemini
        ? await runGeminiExperiment(application.id, { ...assumptions, confirm_live: true, model: modelName, prompt })
        : await runOptimizationExperiment(application.id, assumptions)
      setSavedRuns((previous) => [result, ...previous].slice(0, 20))
      setSelectedId(result.id)
      setFeedback({ status: result.responses_match
        ? 'Experiment saved. Cached responses matched the baseline.'
        : 'Experiment saved. Gemini returned different responses across the two phases.' })
    } catch (error) {
      setFeedback({ error: error.message })
    } finally {
      setRunning(false)
      setConfirmed(false)
    }
  }

  function updateValue(key, value) {
    setValues({ ...values, [key]: value })
  }

  return (
    <>
      <Panel title={(gemini ? 'Live Gemini caching experiment' : 'Synthetic caching experiment') + (application ? ' for ' + application.name : '')}>
        {gemini
          ? <p>Submit the same prompt twice in each phase. The baseline calls Gemini twice. The cached phase makes at most one additional provider call. Calls may use your API quota.</p>
          : <p>Run the same fixed workload twice, first without a cache and then with an empty cache. The experiment uses local synthetic inputs and a deterministic simulator.</p>}
        {!application && <p>Select a registered application or <a href="#/dashboard/connect">register one</a> to save an experiment.</p>}
        {gemini && application && !history.loading && !history.error && history.data?.key_configured !== true && (
          <button className="dash-button dash-button--outline dash-export" type="button"
            onClick={() => setRevision((value) => value + 1)}>Recheck Gemini readiness</button>
        )}
        <form className="dash-form dash-experiment-form" onSubmit={run}>
          {gemini && (
            <>
              <label>Gemini model
                <input value={modelName} required maxLength={87} disabled={running}
                  placeholder={history.data?.default_model} onChange={(event) => {
                  setModel(event.target.value)
                  setConfirmed(false)
                }} />
              </label>
              <label>Test prompt
                <textarea rows={3} value={prompt} required maxLength={4000} disabled={running} onChange={(event) => {
                  setPrompt(event.target.value)
                  setConfirmed(false)
                }} />
              </label>
            </>
          )}
          <label className="dash-checkbox">
            <input type="checkbox" checked={includeEnergy} disabled={running || !application} onChange={(event) => setIncludeEnergy(event.target.checked)} />
            Add conditional energy estimates
          </label>
          {includeEnergy && (
            <>
              <div className="dash-audit-inputs">
                <AssumptionInputs fields={energyFields} values={values} onChange={updateValue} disabled={running} />
              </div>
              <label className="dash-checkbox">
                <input type="checkbox" checked={includeWater} disabled={running} onChange={(event) => setIncludeWater(event.target.checked)} />
                Add conditional water estimates
              </label>
              {includeWater && (
                <div className="dash-audit-inputs">
                  <AssumptionInputs fields={waterFields} values={values} onChange={updateValue} disabled={running} />
                </div>
              )}
            </>
          )}
          {gemini
            ? <GeminiRunControls {...geminiControls} onConfirm={setConfirmed} />
            : <button className="dash-button" type="submit" disabled={running || !mayRun}>Run Optimization Experiment</button>}
        </form>
        {running && !gemini && <Feedback tone="loading">Running baseline and cached workload…</Feedback>}
        {feedback.status && <Feedback tone="success">{feedback.status}</Feedback>}
        {feedback.error && <Feedback tone="error">{feedback.error}</Feedback>}
      </Panel>
      {application && <Panel title="Experiment history">
        {history.loading && <Feedback tone="loading">Loading saved experiments…</Feedback>}
        {history.error && (
          <>
            <Feedback tone="error">{history.error}</Feedback>
            <button className="dash-button" type="button" onClick={() => setRevision((value) => value + 1)}>Retry loading history</button>
          </>
        )}
        {!history.loading && !history.error && !runs.length && <Feedback>No experiments have been run for this application.</Feedback>}
        {selected && (
          <div className="dash-source">
            <label>Saved run
              <select value={selected.id} onChange={(event) => setSelectedId(Number(event.target.value))}>
                {runs.map((item) => (
                  <option key={item.id} value={item.id}>Run {item.id} · {new Date(item.created_at).toLocaleString()}</option>
                ))}
              </select>
            </label>
            <p>Workload version: {selected.workload_version}</p>
          </div>
        )}
      </Panel>}
      {selected && <ExperimentResults run={selected} />}
    </>
  )
}

export default function ExperimentImpact({ application }) {
  const [gemini, setGemini] = useState(false)
  return (
    <>
      <div className="dash-inline dash-experiment-modes" role="group" aria-label="Experiment mode">
        <button className="dash-button dash-button--outline" type="button" aria-pressed={!gemini}
          onClick={() => setGemini(false)}>Synthetic</button>
        <button className="dash-button dash-button--outline" type="button" aria-pressed={gemini}
          onClick={() => setGemini(true)}>Gemini API</button>
      </div>
      <ExperimentMode key={gemini ? 'gemini' : 'synthetic'} application={application} gemini={gemini} />
    </>
  )
}
