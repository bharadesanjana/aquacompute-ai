import { useState } from 'react'
import { updateProfile } from '../dashboard/api'
import DashboardIcon from '../dashboard/DashboardIcon'
import { Feedback, Panel } from '../dashboard/ui'

export default function Profile({ user, onProfile }) {
  const [name, setName] = useState(user.display_name)
  const [pending, setPending] = useState(false)
  const [feedback, setFeedback] = useState({})
  const creationDate = new Date(user.created_at)

  async function save(event) {
    event.preventDefault()
    if (!name.trim()) {
      setFeedback({ error: 'Enter your display name.' })
      return
    }
    setPending(true)
    setFeedback({})
    try {
      const updated = await updateProfile({ display_name: name.trim() })
      onProfile(updated)
      setName(updated.display_name)
      setFeedback({ status: 'Profile updated.' })
    } catch (failure) {
      setFeedback({ error: failure.message })
    } finally {
      setPending(false)
    }
  }

  return (
    <Panel title="Account details">
      <div className="account-summary">
        <span className="account-avatar"><DashboardIcon name="profile" size={25} /></span>
        <div>
          <p><strong>{user.display_name}</strong></p>
          <p>{user.email}</p>
          {Number.isFinite(creationDate.getTime()) && <p>Member since {creationDate.toLocaleDateString(undefined, { year: 'numeric', month: 'long', day: 'numeric', timeZone: 'UTC' })}</p>}
        </div>
      </div>
      {feedback.status && <Feedback tone="success">{feedback.status}</Feedback>}
      {feedback.error && <Feedback tone="error">{feedback.error}</Feedback>}
      <form className="dash-form" onSubmit={save}>
        <label>Display name
          <input value={name} onChange={(event) => setName(event.target.value)} required maxLength={80} disabled={pending} />
        </label>
        <button className="dash-button" type="submit" disabled={pending || name.trim() === user.display_name}>
          {pending ? 'Saving…' : 'Save profile'}
        </button>
      </form>
    </Panel>
  )
}
