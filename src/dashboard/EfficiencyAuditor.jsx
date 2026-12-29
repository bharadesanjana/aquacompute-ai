import { useCallback, useState } from 'react'
import { loadAudit } from './api'
import AuditEvidence from './AuditEvidence'
import { number } from './data'
import { Feedback, Panel, Stats } from './ui'
import { useApiData } from './useApiData'

const rules = {
  duplicate_requests: 'Duplicate requests',
  excessive_tokens: 'Excessive token consumption',
  repeated_model_calls: 'Repeated model calls',
  potential_agent_loop: 'Potential agent loops',
  usage_spike: 'Unusual usage spikes',
}

const settings = [
  ['duplicate_window_seconds', 'Duplicate window (seconds)', 1, 86400],
  ['token_limit', 'Tokens per request', 1, 1999999998],
  ['repeated_call_count', 'Repeated call count', 2, 100],
  ['repeated_window_seconds', 'Repeated call window (seconds)', 1, 86400],
  ['loop_repetitions', 'Loop repetitions', 2, 20],
  ['loop_window_seconds', 'Loop window (seconds)', 1, 86400],
  ['spike_multiplier', 'Spike multiplier', 1.01, 100, 'any'],
  ['spike_baseline_days', 'Spike baseline (recorded days)', 2, 30],
  ['spike_min_requests', 'Minimum requests for a spike', 1, 999999999],
  ['spike_min_tokens', 'Minimum tokens for a spike', 1, 999999999],
]

function ThresholdForm({ thresholds, onApply }) {
  const [draft, setDraft] = useState(thresholds)
  return (
    <details className="dash-audit-settings">
      <summary>Audit thresholds</summary>
      <form className="dash-form" onSubmit={(event) => {
        event.preventDefault()
        onApply(draft)
      }}>
        <div className="dash-audit-inputs">
          {settings.map(([key, label, min, max, step]) => (
            <label key={key}>{label}
              <input type="number" required min={min} max={max} step={step ?? 1} value={draft[key]}
                onChange={(event) => setDraft({ ...draft, [key]: event.target.value })} />
            </label>
          ))}
        </div>
        <button className="dash-button" type="submit">Apply thresholds</button>
      </form>
    </details>
  )
}

export default function EfficiencyAuditor({ application }) {
  const [thresholds, setThresholds] = useState({})
  const [revision, setRevision] = useState(0)
  const load = useCallback((id, signal) => loadAudit(id, thresholds, signal), [thresholds])
  const { data, error, loading } = useApiData(load, application.id, revision)

  function apply(next) {
    setThresholds(next)
    setRevision((value) => value + 1)
  }

  if (loading) return <Panel title="Audit findings"><Feedback tone="loading">Analyzing stored telemetry…</Feedback></Panel>
  if (error) return (
    <Panel title="Could not load the audit">
      <Feedback tone="error">{error}</Feedback>
      <div className="dash-inline">
        <button className="dash-button" type="button" onClick={() => apply(thresholds)}>Retry audit</button>
        {Object.keys(thresholds).length > 0 && (
          <button className="dash-button dash-button--outline" type="button" onClick={() => apply({})}>Restore default thresholds</button>
        )}
      </div>
    </Panel>
  )

  const { coverage, findings, counts } = data
  return (
    <>
      <Panel title={'Audit coverage for ' + application.name}>
        <p>{number.format(coverage.request_rows)} request logs · {number.format(coverage.daily_rows)} imported daily totals</p>
        {coverage.request_rows ? (
          <p>Fingerprint matches and rule breaches are observations. Gemini experiments intentionally repeat provider calls for comparison. Review the evidence before treating a finding as waste.</p>
        ) : (
          <p>Import request logs to check for duplicates, excessive tokens, repeated calls, and potential agent loops.</p>
        )}
        <p>{coverage.spike_source === 'imported_daily_totals' ? 'Spike analysis uses imported daily totals.' :
          coverage.spike_source === 'observed_request_logs' ? 'Spike analysis uses UTC daily totals from observed request logs.' : 'No data is available for spike analysis.'}
          {coverage.spike_source && coverage.spike_days <= data.thresholds.spike_baseline_days &&
            ' Add more recorded days to establish a baseline and test a later day.'}
        </p>
        <div className="dash-inline">
          <a className="dash-button dash-button--outline" href="#/dashboard/connect">Import request logs</a>
        </div>
        <ThresholdForm thresholds={data.thresholds} onApply={apply} />
      </Panel>
      {(coverage.request_rows > 0 || coverage.daily_rows > 0) && (
        <Stats items={Object.entries(rules).map(([rule, label]) => ({
          label,
          value: rule === 'usage_spike' || coverage.request_rows ? number.format(counts[rule]) : 'Unavailable',
        }))} />
      )}
      <Panel title="Audit findings">
        {data.truncated && <p>Showing up to 100 findings per rule. Counts above include all detected findings.</p>}
        {!findings.length && <Feedback>{coverage.request_rows || coverage.daily_rows
          ? 'No findings matched the current thresholds.'
          : 'No telemetry has been recorded for this application.'}</Feedback>}
        <div className="dash-findings">
          {findings.map(({ id, rule, severity, classification, reason, evidence, recommendation }) => (
            <details key={id}>
              <summary><strong>{rules[rule]}</strong>
                <span>{severity[0].toUpperCase() + severity.slice(1)} severity · {classification === 'confirmed_observation'
                  ? 'Confirmed observation' : 'Suspected inefficiency'}</span>
              </summary>
              <p>{reason}</p>
              <AuditEvidence evidence={evidence} />
              <p><strong>Recommendation</strong> {recommendation}</p>
            </details>
          ))}
        </div>
      </Panel>
    </>
  )
}
