import { useState } from 'react'
import { saveApplication, uploadRequestLogs, uploadUsage } from './api'
import { exportCsv } from './data'
import { Feedback, Panel } from './ui'

const providers = {
  OpenAI: ['GPT-4.1', 'GPT-4.1 mini'],
  Anthropic: ['Claude Sonnet', 'Claude Haiku'],
  Google: ['Gemini Flash', 'Gemini Pro'],
  Other: ['Custom model'],
}

const initial = { name: '', provider: 'OpenAI', model: 'GPT-4.1' }
const columns = ['date', 'requests', 'tokens', 'energy_kwh']

function RequestLogImport({ application }) {
  const [result, setResult] = useState({})
  const [busy, setBusy] = useState(false)

  async function importLogs(event) {
    const input = event.currentTarget
    const file = input.files[0]
    if (!file) return
    setBusy(true)
    setResult({})
    try {
      if (file.size > 2_000_000) throw new Error('Choose a CSV file up to 2 MB.')
      const { imported_requests } = await uploadRequestLogs(application.id, file)
      setResult({ count: imported_requests })
    } catch (error) {
      setResult({ error: error.message })
    } finally {
      setBusy(false)
      input.value = ''
    }
  }

  return (
    <Panel title="Import request telemetry">
      <p>{application ? 'Upload request logs for ' + application.name + '. Repeat imports replace matching request IDs.' : 'Register or select an application to import request logs.'}</p>
      <p>Use opaque identifiers and SHA-256 fingerprints. Leave optional energy blank if it is unknown.</p>
      <div className="dash-inline">
        <label className="dash-file">Choose a request telemetry CSV
          <input type="file" accept=".csv,text/csv" disabled={!application || busy} onChange={importLogs} />
        </label>
        <a className="dash-button dash-button--outline" download href={import.meta.env.BASE_URL + 'demo/synthetic-request-logs.csv'}>Download synthetic example</a>
      </div>
      {busy && <Feedback tone="loading">Importing request telemetry…</Feedback>}
      {result.error && <Feedback tone="error">{result.error}</Feedback>}
      {Boolean(result.count) && <Feedback tone="success">Imported {result.count} request rows. <a href="#/dashboard/auditor">View Efficiency Auditor</a></Feedback>}
    </Panel>
  )
}

const savedFeedback = { action: 'save', status: 'Application saved. You can now import its usage CSV.' }

export default function ConnectApplication({ application, recentlySaved, onSaved, onImported }) {
  const [draft, setDraft] = useState(application ?? initial)
  const [activity, setActivity] = useState('')
  const [feedback, setFeedback] = useState(recentlySaved ? savedFeedback : {})
  const [editing, setEditing] = useState(Boolean(application))
  const busy = Boolean(activity)
  const registration = editing ? application : null
  const models = providers[draft.provider] ?? []
  const providerOptions = Object.keys(providers)
  if (!providerOptions.includes(draft.provider)) providerOptions.push(draft.provider)

  function update(changes) {
    setDraft({ ...draft, ...changes })
    setFeedback({})
  }

  async function save(event) {
    event.preventDefault()
    if (busy) return
    setActivity('save')
    setFeedback({})
    try {
      const result = await saveApplication(registration?.id, {
        name: draft.name.trim(), provider: draft.provider, model: draft.model.trim(),
      })
      setFeedback(savedFeedback)
      setEditing(true)
      onSaved(result)
    } catch (error) {
      setFeedback({ action: 'save', error: error.message })
    } finally {
      setActivity('')
    }
  }

  async function importFile(event) {
    const input = event.currentTarget
    const file = input.files[0]
    if (!file || !application || busy) return
    setActivity('import')
    setFeedback({})
    try {
      if (file.size > 2_000_000) throw new Error('Choose a CSV file up to 2 MB.')
      const result = await uploadUsage(application.id, file)
      setFeedback({ action: 'import', status: 'Imported ' + result.imported_days + ' daily rows for ' + application.name + '.' })
      onImported()
    } catch (error) {
      setFeedback({ action: 'import', error: error.message })
    } finally {
      setActivity('')
      input.value = ''
    }
  }

  function switchForm() {
    setEditing(!editing)
    setDraft(editing ? initial : application)
    setFeedback({})
  }

  return (
    <>
      <div className="dash-grid-two">
        <Panel title={registration ? 'Application details' : 'Register an application'}>
          <form className="dash-form" onSubmit={save}>
            <label>Application name
              <input value={draft.name} onChange={(event) => update({ name: event.target.value })} required maxLength={120} pattern=".*\S.*" />
            </label>
            <label>AI provider
              <select value={draft.provider} onChange={(event) => {
                const provider = event.target.value
                update({ provider, model: provider === 'Other' ? '' : (providers[provider]?.[0] ?? '') })
              }}>
                {providerOptions.map((provider) => <option key={provider}>{provider}</option>)}
              </select>
            </label>
            <label>Model
              {draft.provider === 'Other' || !models.includes(draft.model)
                ? <input value={draft.model} required maxLength={120} pattern=".*\S.*" onChange={(event) => update({ model: event.target.value })} />
                : <select value={draft.model} onChange={(event) => update({ model: event.target.value })}>
                  {models.map((model) => <option key={model}>{model}</option>)}
                </select>}
            </label>
            <div className="dash-inline">
              <button className="dash-button" type="submit" disabled={busy}>{registration ? 'Save changes' : 'Register application'}</button>
              {application && <button className="dash-button dash-button--outline" type="button" disabled={busy} onClick={switchForm}>
                {editing ? 'Register another' : 'Edit selected application'}
              </button>}
            </div>
          </form>
          {activity === 'save' && <Feedback tone="loading">Saving application…</Feedback>}
          {feedback.action === 'save' && feedback.error && <Feedback tone="error">{feedback.error}</Feedback>}
          {feedback.action === 'save' && feedback.status && <Feedback tone="success">{feedback.status}</Feedback>}
        </Panel>
        <Panel title="Integration instructions">
          <ol className="dash-method">
            <li>Register your application and its AI provider and model.</li>
            <li>Collect daily request totals and combined input and output token counts.</li>
            <li>Include energy in kWh only when you have a value from your data source. Leave unknown values blank.</li>
            <li>Upload a UTF-8 CSV to add daily usage to the selected application.</li>
          </ol>
          <p>Reimporting a date replaces that date’s row for this application.</p>
        </Panel>
      </div>

      <Panel title="Import usage CSV">
        <p>{application ? 'Import daily usage for ' + application.name + '.' : 'Register an application, then upload its usage CSV.'}</p>
        <div className="dash-inline">
          <label className="dash-file">Choose a usage CSV
            <input type="file" accept=".csv,text/csv" onChange={importFile} disabled={busy || !application} />
          </label>
          <button className="dash-button dash-button--outline" type="button"
            onClick={() => exportCsv('aquacompute-usage-template.csv', columns, [['2026-01-01', '', '', '']])}>Download template</button>
        </div>
        {activity === 'import' && <Feedback tone="loading">Importing daily usage…</Feedback>}
        {feedback.action === 'import' && feedback.error && <Feedback tone="error">{feedback.error}</Feedback>}
        {feedback.action === 'import' && feedback.status && <Feedback tone="success">{feedback.status}</Feedback>}
      </Panel>
      <RequestLogImport application={application} />
    </>
  )
}
