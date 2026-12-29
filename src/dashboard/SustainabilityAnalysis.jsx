import { useEffect, useRef, useState } from 'react'
import { analyzeSustainability } from './api'
import AuditEvidence from './AuditEvidence'
import { formatWaterLitres, number } from './data'
import { Feedback, Panel } from './ui'

const nodes = [
  ['efficiency_auditor', 'Efficiency Auditor'],
  ['water_footprint_analyst', 'Water Footprint Analyst'],
  ['optimization_agent', 'Optimization Agent'],
]
const nodeStatus = { running: 'Running', completed: 'Complete', failed: 'Failed', pending: 'Waiting' }
const fields = [
  ['cooling_l_per_kwh', 'Cooling water intensity (L/kWh)'],
  ['electricity_l_per_kwh', 'Electricity water intensity (L/kWh)'],
]
const rules = {
  duplicate_requests: 'Duplicate requests',
  excessive_tokens: 'Excessive token consumption',
  repeated_model_calls: 'Repeated model calls',
  potential_agent_loop: 'Potential agent loops',
  usage_spike: 'Unusual usage spikes',
}
const reviewLabels = { pending: 'Pending review', accepted: 'Accepted', reviewed: 'Reviewed', dismissed: 'Dismissed' }

function AnalysisResults({ result }) {
  const { audit, water, recommendations } = result
  const estimate = water.conditional_estimate
  const findingCount = Object.values(audit.counts).reduce((total, count) => total + count, 0)
  return (
    <>
      <Panel title="Efficiency findings">
        <p>{number.format(audit.coverage.request_rows)} request records · {number.format(audit.coverage.daily_rows)} daily usage records · {number.format(findingCount)} findings</p>
        {!audit.findings.length && <p>{audit.coverage.request_rows || audit.coverage.daily_rows
          ? 'No findings met the default thresholds.'
          : 'No usage or request telemetry is available for this application.'}</p>}
        <div className="dash-findings">
          {audit.findings.slice(0, 12).map((finding) => (
            <details key={finding.id}>
              <summary>
                <strong>{rules[finding.rule]}</strong>
                <span>{finding.severity} severity · {finding.classification === 'confirmed_observation'
                  ? 'Confirmed observation' : 'Suspected inefficiency'}</span>
              </summary>
              <p>{finding.reason}</p>
              <AuditEvidence evidence={finding.evidence} />
            </details>
          ))}
        </div>
        {findingCount > 12 && <p>Showing 12 findings. <a href="#/dashboard/auditor">Open the Efficiency Auditor</a> for more.</p>}
      </Panel>
      <Panel title="Conditional water estimates">
        <p>{water.energy_kwh === null ? 'No daily energy data is available.' :
          number.format(water.energy_kwh) + ' kWh supplied across ' + water.energy_days + ' of ' + water.recorded_days + ' recorded days.'}</p>
        {estimate ? (
          <>
            <dl className="dash-water-results">
              <div><dt>Direct water</dt><dd>{formatWaterLitres(estimate.direct_water_l)}</dd></div>
              <div><dt>Indirect water</dt><dd>{formatWaterLitres(estimate.indirect_water_l)}</dd></div>
              <div><dt>Total estimated water</dt><dd>{formatWaterLitres(estimate.total_water_l)}</dd></div>
            </dl>
            <p>Based on {number.format(water.factors.cooling_l_per_kwh)} L/kWh for cooling and {number.format(water.factors.electricity_l_per_kwh)} L/kWh for electricity. The estimate covers only days with energy data.</p>
          </>
        ) : <p>{water.factors ? 'An estimate requires daily energy values.' : 'Supply both water intensity factors to calculate an estimate.'}</p>}
      </Panel>
      <Panel title="Application recommendations">
        <p>Review decisions do not apply workload changes. <a href="#/dashboard/optimization">Review in Optimization Centre</a>.</p>
        {!recommendations.length && <p>No recommendations were generated from this audit.</p>}
        <div className="dash-findings">
          {recommendations.map((item) => (
            <details key={item.id}>
              <summary><strong>{item.solution}</strong><span>{item.priority} priority · {reviewLabels[item.review.status]}</span></summary>
              <p>{item.issue} · {number.format(item.finding_count)} supporting findings</p>
              <p>{item.expected_benefit}</p>
              <ol className="dash-method">{item.guidance.map((step) => <li key={step}>{step}</li>)}</ol>
            </details>
          ))}
        </div>
      </Panel>
    </>
  )
}

export default function SustainabilityAnalysis({ application }) {
  const [estimateWater, setEstimateWater] = useState(false)
  const [factors, setFactors] = useState({})
  const [statuses, setStatuses] = useState({})
  const [engine, setEngine] = useState('')
  const [result, setResult] = useState(null)
  const [error, setError] = useState('')
  const [running, setRunning] = useState(false)
  const active = useRef(null)

  useEffect(() => () => active.current?.abort(), [])

  async function run(event) {
    event.preventDefault()
    if (!application || active.current) return
    const controller = new AbortController()
    active.current = controller
    setRunning(true)
    setStatuses({})
    setEngine('')
    setResult(null)
    setError('')
    const options = estimateWater ? {
      water: Object.fromEntries(fields.map(([field]) => [field, Number(factors[field])])),
    } : {}
    try {
      let completed = false
      for await (const update of analyzeSustainability(application.id, options, controller.signal)) {
        if (update.type === 'started') setEngine(update.engine)
        if (update.type === 'progress') setStatuses((previous) => ({ ...previous, [update.node]: update.status }))
        if (update.type === 'result') {
          setResult(update.result)
          completed = true
        }
        if (update.type === 'error') {
          if (update.node) setStatuses((previous) => ({ ...previous, [update.node]: 'failed' }))
          throw new Error(update.message)
        }
      }
      if (!completed) throw new Error('The analysis stream ended before results arrived. Run the analysis again.')
    } catch (failure) {
      if (!controller.signal.aborted) {
        setError(failure.message)
        setStatuses((previous) => Object.fromEntries(Object.entries(previous).map(([node, status]) => [
          node, status === 'running' ? 'failed' : status,
        ])))
      }
    } finally {
      active.current = null
      if (!controller.signal.aborted) setRunning(false)
    }
  }

  return (
    <>
      <Panel title={application ? 'Sustainability analysis for ' + application.name : 'Sustainability analysis'}>
        <p>Analyze this application’s stored usage in three steps. The analysis runs without Gemini.</p>
        {!application && <p><a href="#/dashboard/connect">Register an application</a> to run an analysis.</p>}
        <form className="dash-form dash-experiment-form" onSubmit={run}>
          <label className="dash-checkbox">
            <input type="checkbox" checked={estimateWater} disabled={!application || running}
              onChange={(event) => setEstimateWater(event.target.checked)} />
            Include conditional water estimates
          </label>
          {estimateWater && (
            <div className="dash-audit-inputs">
              {fields.map(([field, label]) => (
                <label key={field}>{label}
                  <input type="number" min="0" max="1000000" step="any" required disabled={running}
                    value={factors[field] ?? ''} onChange={(event) => setFactors({ ...factors, [field]: event.target.value })} />
                </label>
              ))}
            </div>
          )}
          <button className="dash-button" type="submit" disabled={!application || running}>Run Sustainability Analysis</button>
        </form>
      </Panel>
      <Panel title="Workflow progress">
        {engine && <p className="dash-source-tag">{engine === 'langgraph' ? 'Engine · LangGraph' : 'Engine · Local fallback (LangGraph unavailable)'}</p>}
        <ol className="dash-analysis-steps" aria-live="polite">
          {nodes.map(([node, label]) => (
            <li key={node}><strong>{label}</strong> <span>{nodeStatus[statuses[node] ?? 'pending']}</span></li>
          ))}
        </ol>
        {error && <Feedback tone="error">{error}</Feedback>}
        {result && <Feedback tone="success">Analysis complete.</Feedback>}
      </Panel>
      {result && <AnalysisResults result={result} />}
    </>
  )
}
