import DashboardIcon from './DashboardIcon'

const feedbackIcons = { info: 'info', error: 'warning', success: 'check', loading: 'loading' }

export function Feedback({ tone = 'info', children, id }) {
  if (!children) return null
  return (
    <div className="dash-feedback" data-tone={tone} id={id}
      role={tone === 'error' ? 'alert' : tone === 'info' ? undefined : 'status'}>
      <DashboardIcon name={feedbackIcons[tone]} size={18} />
      <div>{children}</div>
    </div>
  )
}

export function Panel({ title, children }) {
  return (
    <section className="dash-panel">
      {title && <h2>{title}</h2>}
      {children}
    </section>
  )
}

export function Stats({ items }) {
  return (
    <dl className="dash-stats">
      {items.map(({ label, value, note }) => (
        <div className="dash-panel dash-stat" key={label}>
          <dt>{label}</dt>
          <dd>{value}</dd>
          {note && <dd className="dash-stat-note">{note}</dd>}
        </div>
      ))}
    </dl>
  )
}

export function BarChart({ title, points, format }) {
  const max = Math.max(0, ...points.map(({ value }) => value))
  const hasComparison = points.some(({ comparison }) => comparison)
  return (
    <Panel title={title}>
      {hasComparison && (
        <ul className="dash-chart-legend" aria-label="Chart legend">
          {points.map(({ label, comparison }) => (
            <li key={label}><span data-comparison={Boolean(comparison)} aria-hidden="true" />{label}</li>
          ))}
        </ul>
      )}
      <div className="dash-chart-layout">
        <div className="dash-chart-axis" aria-hidden="true">
          <span>{max ? format(max) : ''}</span>
          <span>{max ? format(max / 2) : ''}</span>
          <span>{format(0)}</span>
        </div>
        <ul className="dash-chart" aria-label={title}>
          {points.map(({ label, date, value, comparison }) => (
            <li key={date ?? label} className="dash-chart-group">
              <div className="dash-bar-track" aria-hidden="true">
                <div className="dash-bar" data-comparison={Boolean(comparison)}
                  style={{ height: ((max ? value / max : 0) * 100) + '%' }} />
              </div>
              <div className="dash-chart-label">
                {date ? <time dateTime={date} title={date} aria-label={date}>{label}</time> : <span>{label}</span>}
                <strong>{format(value)}</strong>
              </div>
            </li>
          ))}
        </ul>
      </div>
    </Panel>
  )
}

export function DataTable({ columns, rows }) {
  return (
    <div className="dash-table-wrap" tabIndex={0} role="region" aria-label="Data table">
      <table className="dash-table">
        <thead>
          <tr>{columns.map((column) => <th key={column} scope="col">{column}</th>)}</tr>
        </thead>
        <tbody>
          {rows.map(({ key, cells }) => (
            <tr key={key}>{cells.map((cell, index) => index === 0
              ? <th key={columns[index]} scope="row">{cell}</th>
              : <td key={columns[index]}>{cell}</td>)}</tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

