import { useState } from 'react'
import { usageReportUrl } from './api'
import { calculateImportedWater, compact, formatWaterLitres, number } from './data'
import { BarChart, DataTable, Panel, Stats } from './ui'

const formatEnergy = (value) => value === null ? 'Unavailable' : number.format(value) + ' kWh'
const coverage = ({ energy_days, days }) => energy_days + ' of ' + days + ' days include energy data'

function UsageTable({ rows, limit }) {
  return <DataTable columns={['Date', 'Requests', 'Tokens', 'Energy (kWh)']} rows={rows.slice(-limit).map((row) => ({
    key: row.date,
    cells: [row.date, number.format(row.requests), number.format(row.tokens),
      row.energy_kwh === null ? 'Unavailable' : number.format(row.energy_kwh)],
  }))} />
}

function savedWaterEstimate(energy, assumptions) {
  return energy === null || !assumptions ? null : calculateImportedWater(energy, assumptions).estimate ?? null
}

export function ImportedOverview({ summary, rows, applicationName, waterAssumptions }) {
  const recent = rows.slice(-7)
  const water = savedWaterEstimate(summary.energy_kwh, waterAssumptions)
  return (
    <>
      <Stats items={[
        { label: 'Total AI requests', value: number.format(summary.requests) },
        { label: 'Token consumption', value: number.format(summary.tokens) },
        { label: 'Imported energy', value: formatEnergy(summary.energy_kwh), note: coverage(summary) },
        { label: 'Estimated water footprint',
          value: water ? formatWaterLitres(water.total) : waterAssumptions && summary.energy_kwh === null
            ? 'Energy data unavailable' : 'Estimate not calculated',
          note: <a href="#/dashboard/water">Water Footprint</a> },
      ]} />
      {!summary.days ? (
        <Panel title="No imported usage yet">
          <p>Upload a usage CSV for {applicationName} to see metrics and reports.</p>
          <a className="dash-button dash-export" href="#/dashboard/connect">Import usage CSV</a>
        </Panel>
      ) : <>
      <div className="dash-grid-two">
        <BarChart title="Request trend · latest 7 recorded days" points={recent.map((row) => ({ label: row.date.slice(5), date: row.date, value: row.requests }))} format={compact.format} />
        <BarChart title="Token trend · latest 7 recorded days" points={recent.map((row) => ({ label: row.date.slice(5), date: row.date, value: row.tokens }))} format={compact.format} />
      </div>
      <Panel title="Recent imported usage"><UsageTable rows={rows} limit={10} /></Panel>
      </>}
    </>
  )
}

export function ImportedWater({ summary, savedAssumptions, onSaveAssumptions }) {
  const [inputs, setInputs] = useState(savedAssumptions ?? { direct: '', indirect: '' })
  const [errors, setErrors] = useState({})
  const water = savedWaterEstimate(summary.energy_kwh, savedAssumptions)

  function calculate(event) {
    event.preventDefault()
    const result = calculateImportedWater(summary.energy_kwh, inputs)
    setErrors(result.errors)
    if (result.estimate) onSaveAssumptions(inputs)
  }

  return (
    <>
      <Stats items={[
        { label: 'Imported energy', value: formatEnergy(summary.energy_kwh), note: coverage(summary) },
      ]} />
      <div className="dash-grid-two">
        <Panel title="Your estimation assumptions">
          {summary.energy_kwh === null ? <p>Import energy data to calculate a water estimate.</p> : (
            <form className="dash-form" onSubmit={calculate} noValidate>
              {['direct', 'indirect'].map((field) => {
                const error = errors[field]
                const errorId = 'water-intensity-' + field + '-error'
                return (
                  <div key={field}>
                    <label>
                      {field === 'direct' ? 'Cooling water intensity (L/kWh)' : 'Electricity water intensity (L/kWh)'}
                      <input type="number" inputMode="decimal" min="0" max="1000" step="any" required
                        value={inputs[field]} aria-invalid={error ? true : undefined}
                        aria-describedby={error ? errorId : undefined} onChange={(event) => {
                          setInputs({ ...inputs, [field]: event.target.value })
                          setErrors({})
                        }} />
                    </label>
                    {error && <p id={errorId} className="dash-error" role="alert">{error}</p>}
                  </div>
                )
              })}
              <button className="dash-button" type="submit">Calculate estimate</button>
              <div role="status">
                {water && (
                  <dl className="dash-water-results">
                    <div><dt>Direct water</dt><dd>{formatWaterLitres(water.direct)}</dd></div>
                    <div><dt>Indirect water</dt><dd>{formatWaterLitres(water.indirect)}</dd></div>
                    <div><dt>Total estimated water</dt><dd>{formatWaterLitres(water.total)}</dd></div>
                  </dl>
                )}
              </div>
            </form>
          )}
        </Panel>
        <Panel title="Calculation methodology">
          <p>Multiply the imported energy subtotal by each water intensity factor. Estimates cover only the recorded days with energy data and depend on the factors you enter.</p>
        </Panel>
      </div>
    </>
  )
}

export function ImportedReports({ id, summary, rows }) {
  return (
    <Panel title="Imported usage report">
      <p>{summary.first_date} to {summary.last_date} · {summary.days} recorded days. Energy is included where supplied. The CSV contains all imported rows.</p>
      <UsageTable rows={rows} limit={10} />
      <a className="dash-button dash-export" href={usageReportUrl(id)}>Download imported usage CSV</a>
    </Panel>
  )
}
