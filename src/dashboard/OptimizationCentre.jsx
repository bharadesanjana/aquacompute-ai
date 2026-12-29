import { useState } from 'react'
import AuditEvidence from './AuditEvidence'
import { loadRecommendations, saveRecommendationReview } from './api'
import { number } from './data'
import { Feedback, Panel } from './ui'
import { useApiData } from './useApiData'

const statusLabels = {
  pending: 'Pending review',
  reviewed: 'Reviewed',
  accepted: 'Accepted',
  dismissed: 'Dismissed',
}

const actions = [
  ['reviewed', 'Mark reviewed'],
  ['accepted', 'Accept'],
  ['dismissed', 'Dismiss'],
]

function Recommendation({ applicationId, item }) {
  const [review, setReview] = useState(item.review)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const [message, setMessage] = useState('')

  async function update(status) {
    setSaving(true)
    setError('')
    setMessage('')
    try {
      setReview(await saveRecommendationReview(applicationId, item.id, status))
      setMessage('Review status saved.')
    } catch (failure) {
      setError(failure.message)
    } finally {
      setSaving(false)
    }
  }

  return (
    <Panel title={item.solution}>
      <div className="dash-opt-meta">
        <span className="dash-chip" data-priority={item.priority}>{item.priority} priority</span>
        <span className="dash-opt-status">Review status: {statusLabels[review.status]}</span>
      </div>
      <p><strong>Detected issue</strong> {item.issue} · {number.format(item.finding_count)} audit findings</p>
      <p><strong>Expected benefit</strong> {item.expected_benefit}</p>
      {item.potential_savings && (
        <div className="dash-opt-savings">
          <strong>Conditional estimate · {number.format(item.potential_savings.tokens)} tokens</strong>
          <p>{item.potential_savings.basis}</p>
        </div>
      )}
      <details className="dash-audit-settings">
        <summary>Supporting evidence{item.findings.length < item.finding_count ? ' (sample)' : ''}</summary>
        {item.findings.map((finding) => (
          <div className="dash-opt-evidence" key={finding.id}>
            <p><strong>{finding.classification === 'confirmed_observation' ? 'Confirmed observation' : 'Suspected inefficiency'}</strong></p>
            <p>{finding.reason}</p>
            <AuditEvidence evidence={finding.evidence} />
          </div>
        ))}
      </details>
      <h3>Implementation guidance</h3>
      <ol className="dash-method">
        {item.guidance.map((step) => <li key={step}>{step}</li>)}
      </ol>
      <div className="dash-inline" role="group" aria-label={'Review ' + item.solution}>
        {actions.map(([status, label]) => (
          <button key={status} className="dash-button dash-button--outline" type="button"
            disabled={saving || review.status === status} onClick={() => update(status)}>{label}</button>
        ))}
      </div>
      <Feedback tone={saving ? 'loading' : 'success'}>{saving ? 'Saving review status…' : message}</Feedback>
      {error && <Feedback tone="error">{error}</Feedback>}
    </Panel>
  )
}

export default function OptimizationCentre({ application }) {
  const [revision, setRevision] = useState(0)
  const { data, loading, error } = useApiData(loadRecommendations, application.id, revision)
  if (loading) return <Panel title="Recommendations"><Feedback tone="loading">Analyzing audit findings…</Feedback></Panel>
  if (error) return (
    <Panel title="Could not load recommendations">
      <Feedback tone="error">{error}</Feedback>
      <button className="dash-button dash-export" type="button" onClick={() => setRevision((value) => value + 1)}>
        Retry recommendations
      </button>
    </Panel>
  )
  const { recommendations, coverage } = data

  return (
    <>
      <Panel title={'Recommendations for ' + application.name}>
        <p>Based on default audit thresholds across {number.format(coverage.request_rows)} request logs and {number.format(coverage.daily_rows)} daily totals. Review actions record your decision. Changes to workloads require implementation and testing.</p>
        {recommendations.some((item) => item.potential_savings) && (
          <p>Token estimates depend on the assumptions shown on each card. They may overlap and should be evaluated individually.</p>
        )}
        {!recommendations.length && (
          <Feedback>{coverage.request_rows || coverage.daily_rows
            ? 'No findings met the default thresholds.'
            : 'Import request logs or daily usage to generate recommendations.'}</Feedback>
        )}
        <div className="dash-inline">
          <a className="dash-button" href="#/dashboard/impact">Open caching experiment</a>
          <a className="dash-button dash-button--outline" href="#/dashboard/auditor">Open Efficiency Auditor</a>
          <a className="dash-button dash-button--outline" href="#/dashboard/connect">Import telemetry</a>
        </div>
      </Panel>
      {recommendations.map((item) => <Recommendation key={item.id} applicationId={application.id} item={item} />)}
    </>
  )
}
