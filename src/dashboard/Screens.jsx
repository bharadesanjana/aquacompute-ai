import { useState } from 'react'
import { audit, compact, estimateWater, exportCsv, number, recommendations, totals, usage } from './data'
import { BarChart, DataTable, Panel, Stats } from './ui'

const activity = [
  { time: 'Today, 10:12', event: 'Usage batch received', app: 'Customer assistant' },
  { time: 'Today, 09:46', event: 'Potential duplicate requests flagged', app: 'Document summarizer' },
  { time: 'Yesterday, 16:28', event: 'Water footprint estimate calculated', app: 'Research agent' },
]

export function Overview({ rates }) {
  const water = estimateWater(totals.energy, rates)
  return (
    <>
      <Stats items={[
        { label: 'Total AI requests', value: number.format(totals.requests), note: '7-day demo period' },
        { label: 'Token consumption', value: compact.format(totals.tokens), note: 'Input and output combined' },
        { label: 'Estimated energy', value: number.format(totals.energy) + ' kWh', note: 'Illustrative workload energy' },
        { label: 'Estimated water', value: number.format(water.direct + water.indirect) + ' L', note: 'Direct and indirect combined' },
      ]} />
      <div className="dash-grid-two">
        <BarChart title="AI request trend" points={usage.map(({ day, requests }) => ({ label: day, value: requests }))} format={compact.format} />
        <BarChart title="Token consumption trend" points={usage.map(({ day, tokens }) => ({ label: day, value: tokens }))} format={compact.format} />
      </div>
      <Panel title="Recent activity">
        <DataTable columns={['Time', 'Event', 'Application']} rows={activity.map(({ time, event, app }) => ({ key: time, cells: [time, event, app] }))} />
      </Panel>
    </>
  )
}

export function Auditor() {
  return (
    <>
      <Stats items={audit.map(({ type, count }) => ({ label: type, value: number.format(count), note: 'Flagged in the demo period' }))} />
      <Panel title="Inefficiency details">
        <div className="dash-findings">
          {audit.map(({ type, app, count, severity, details }) => (
            <details key={type}>
              <summary><strong>{type}</strong><span>{severity} priority · {count} flagged</span></summary>
              <p><strong>{app}</strong> — {details}</p>
            </details>
          ))}
        </div>
      </Panel>
    </>
  )
}

export function WaterFootprint({ rates, onChange }) {
  const [draft, setDraft] = useState(rates)
  const [notice, setNotice] = useState('')
  const water = estimateWater(totals.energy, rates)

  function applyAssumptions(event) {
    event.preventDefault()
    onChange({ direct: Number(draft.direct), indirect: Number(draft.indirect) })
    setNotice('Assumptions updated for this session.')
  }

  return (
    <>
      <Stats items={[
        { label: 'Energy consumption', value: number.format(totals.energy) + ' kWh' },
        { label: 'Direct water estimate', value: number.format(water.direct) + ' L', note: 'Cooling water' },
        { label: 'Indirect water estimate', value: number.format(water.indirect) + ' L', note: 'Water associated with electricity' },
      ]} />
      <div className="dash-grid-two">
        <Panel title="Estimation assumptions">
          <form className="dash-form" onSubmit={applyAssumptions}>
            {['direct', 'indirect'].map((field) => (
              <label key={field}>
                {field === 'direct' ? 'Cooling water intensity (L/kWh)' : 'Electricity water intensity (L/kWh)'}
                <input type="number" min="0" max="1000" step="any" required value={draft[field]}
                  onChange={(event) => { setDraft({ ...draft, [field]: event.target.value }); setNotice('') }} />
              </label>
            ))}
            <button className="dash-button" type="submit">Apply assumptions</button>
            <p role="status">{notice}</p>
          </form>
        </Panel>
        <Panel title="Calculation methodology">
          <ul className="dash-method">
            <li><strong>Direct water</strong> = workload energy × cooling water intensity.</li>
            <li><strong>Indirect water</strong> = workload energy × electricity water intensity.</li>
            <li><strong>Total estimate</strong> = direct water + indirect water.</li>
          </ul>
          <p>The demo uses a single factor for each source. Use site-specific cooling and grid data when available.</p>
        </Panel>
      </div>
    </>
  )
}

export function Optimization() {
  return (
    <div className="dash-grid-two">
      {recommendations.map(({ title, tag, text }) => (
        <Panel key={title}>
          <div className="dash-chip">{tag}</div>
          <h2>{title}</h2>
          <p>{text}</p>
        </Panel>
      ))}
    </div>
  )
}

export function Reports({ rates }) {
  const reports = [
    { title: 'Usage report', filename: 'aquacompute-demo-usage.csv', columns: ['date', 'requests', 'tokens', 'energy_kwh'],
      rows: usage.map(({ date, requests, tokens, energy }) => [date, requests, tokens, energy]) },
    { title: 'Sustainability report', filename: 'aquacompute-demo-sustainability.csv', columns: ['date', 'energy_kwh', 'direct_water_l', 'indirect_water_l'],
      rows: usage.map(({ date, energy }) => {
        const water = estimateWater(energy, rates)
        return [date, energy, water.direct.toFixed(3), water.indirect.toFixed(3)]
      }) },
  ]
  return (
    <>
      {reports.map(({ title, filename, columns, rows }) => (
        <Panel title={title} key={filename}>
          <DataTable columns={columns} rows={rows.map((cells) => ({ key: cells[0], cells }))} />
          <button className="dash-button dash-export" type="button" onClick={() => exportCsv(filename, columns, rows)}>Download {title.toLowerCase()} CSV</button>
        </Panel>
      ))}
    </>
  )
}
