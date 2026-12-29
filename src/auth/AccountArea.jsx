import { useEffect, useState } from 'react'
import Dashboard from '../dashboard/Dashboard'
import { getProfile, loginAccount, logoutAccount, registerAccount } from '../dashboard/api'
import { Feedback } from '../dashboard/ui'
import './auth.css'

function AccountCard({ title, description, children }) {
  return (
    <main className="auth-page">
      <a className="navbar__brand auth-brand" href="#home">
        <span className="navbar__logo" aria-hidden="true" />
        AquaCompute AI
      </a>
      <section className="auth-card" aria-labelledby="account-title">
        <h1 id="account-title">{title}</h1>
        {description && <p className="auth-description">{description}</p>}
        {children}
      </section>
    </main>
  )
}

export function AuthForm({ register, onSuccess }) {
  const [pending, setPending] = useState(false)
  const [error, setError] = useState('')
  const [showPassword, setShowPassword] = useState(false)

  async function submit(event) {
    event.preventDefault()
    if (pending) return
    const fields = new FormData(event.currentTarget)
    const email = fields.get('email').trim()
    const password = fields.get('password')
    const displayName = register ? fields.get('display_name').trim() : ''
    if (register && !displayName) {
      setError('Enter your name.')
      return
    }
    if (register && password !== fields.get('confirm_password')) {
      setError('Passwords must match.')
      return
    }
    setPending(true)
    setError('')
    try {
      if (register) await registerAccount({ email, password, display_name: displayName })
      else await loginAccount({ email, password })
      try {
        onSuccess(await getProfile())
      } catch (failure) {
        if (failure.status === 401) {
          setError('Your browser did not keep the session cookie. Open the dashboard through the configured AquaCompute origin.')
        } else {
          throw failure
        }
      }
    } catch (failure) {
      setError(failure.message)
    } finally {
      setPending(false)
    }
  }

  return (
    <AccountCard title={register ? 'Create your account' : 'Sign in'}
      description={register ? 'Create a workspace for your applications and telemetry.' : 'Access your applications, audits, and experiment history.'}>
      <form className="dash-form" onSubmit={submit}>
        {error && <Feedback tone="error">{error}</Feedback>}
        {register && <label>Display name
          <input name="display_name" autoComplete="name" required maxLength={80} disabled={pending} />
        </label>}
        <label>Email address
          <input name="email" type="email" autoComplete="username" required maxLength={254} disabled={pending} />
        </label>
        <label>Password
          <input name="password" type={showPassword ? 'text' : 'password'} autoComplete={register ? 'new-password' : 'current-password'}
            required minLength={register ? 12 : undefined} maxLength={128} disabled={pending}
            aria-describedby={register ? 'password-help' : undefined} />
        </label>
        {register && (
          <>
            <p className="auth-field-help" id="password-help">Use at least 12 characters.</p>
            <label>Confirm password
              <input name="confirm_password" type={showPassword ? 'text' : 'password'} autoComplete="new-password" required maxLength={128} disabled={pending} />
            </label>
          </>
        )}
        <label className="auth-reveal">
          <input type="checkbox" checked={showPassword} onChange={(event) => setShowPassword(event.target.checked)} />
          Show password
        </label>
        <button className="dash-button auth-submit" type="submit" disabled={pending}>
          {pending ? (register ? 'Creating account…' : 'Signing in…') : register ? 'Create account' : 'Sign in'}
        </button>
      </form>
      <p className="auth-switch">{register
        ? <>Already have an account? <a href="#/login">Sign in</a>.</>
        : <>New to AquaCompute AI? <a href="#/register">Create an account</a>.</>}</p>
    </AccountCard>
  )
}

export default function AccountArea({ path }) {
  const [session, setSession] = useState({ loading: true })
  const [revision, setRevision] = useState(0)
  const [signingOut, setSigningOut] = useState(false)
  const [logoutError, setLogoutError] = useState('')
  const isDashboard = path === '/dashboard' || path.startsWith('/dashboard/')

  useEffect(() => {
    const controller = new AbortController()
    getProfile(controller.signal).then((user) => {
      if (!controller.signal.aborted) setSession({ user })
    }, (error) => {
      if (!controller.signal.aborted) setSession(error.status === 401 ? {} : { error: error.message })
    })
    const expire = () => setSession({})
    window.addEventListener('aqua-session-expired', expire)
    return () => {
      controller.abort()
      window.removeEventListener('aqua-session-expired', expire)
    }
  }, [revision])

  useEffect(() => {
    if (!isDashboard && session.user) window.location.replace('#/dashboard')
  }, [isDashboard, session.user])

  async function signOut() {
    setSigningOut(true)
    setLogoutError('')
    try {
      await logoutAccount()
      setSession({})
      window.location.replace('#/login')
    } catch (failure) {
      setLogoutError(failure.message)
    } finally {
      setSigningOut(false)
    }
  }

  if (session.loading) return <AccountCard title="Account"><Feedback tone="loading">Checking your session…</Feedback></AccountCard>
  if (session.error) return (
    <AccountCard title="Could not check your session">
      <Feedback tone="error">{session.error}</Feedback>
      <button className="dash-button auth-switch" type="button" onClick={() => {
        setSession({ loading: true })
        setRevision((value) => value + 1)
      }}>Retry</button>
    </AccountCard>
  )
  if (!session.user) {
    return <AuthForm key={path === '/register' ? 'register' : 'login'} register={path === '/register'}
      onSuccess={(user) => setSession({ user })} />
  }
  if (!isDashboard) return <AccountCard title="Account"><Feedback tone="loading">Opening your dashboard…</Feedback></AccountCard>
  return <Dashboard key={session.user.id} path={path} user={session.user} onProfile={(user) => setSession({ user })}
    onSignOut={signOut} signingOut={signingOut} logoutError={logoutError} />
}
