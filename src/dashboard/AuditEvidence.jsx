import { number } from './data'
import { DataTable } from './ui'

export default function AuditEvidence({ evidence }) {
  if (evidence.date) return (
    <>
      <p>{evidence.date} · {number.format(evidence.value)} {evidence.metric} · median {number.format(evidence.median)} · threshold {evidence.multiplier}×, minimum {number.format(evidence.minimum)}.</p>
      <p>Baseline: {evidence.baseline_dates.map((day, index) => day + ' (' + number.format(evidence.baseline_values[index]) + ')').join(', ')}.</p>
    </>
  )

  return (
    <>
      {evidence.total_tokens !== undefined && (
        <p>Input tokens: {evidence.input_tokens === null ? 'Unavailable' : number.format(evidence.input_tokens)} · Output tokens: {evidence.output_tokens === null ? 'Unavailable' : number.format(evidence.output_tokens)}</p>
      )}
      <DataTable columns={['Request', 'Timestamp (UTC)', 'Model', 'Execution', 'Parent', 'Source']} rows={evidence.requests.map((row) => ({
        key: row.request_id,
        cells: [row.request_id, row.timestamp, row.model, row.execution_id ?? '—', row.parent_request_id ?? '—', row.source === 'gemini' ? 'Gemini experiment' : 'CSV import'],
      }))} />
    </>
  )
}
