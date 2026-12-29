import { useEffect, useRef, useState } from 'react'
import Profile from '../auth/Profile'
import ConnectApplication from './ConnectApplication'
import AIDemo from './AIDemo'
import DashboardIcon from './DashboardIcon'
import EfficiencyAuditor from './EfficiencyAuditor'
import ExperimentImpact from './ExperimentImpact'
import { listApplications, loadUsage } from './api'
import { assumptions } from './data'
import { ImportedOverview, ImportedReports, ImportedWater } from './ImportedUsage'
import OptimizationCentre from './OptimizationCentre'
import SustainabilityAnalysis from './SustainabilityAnalysis'
import { Auditor, Optimization, Overview, Reports, WaterFootprint } from './Screens'
import { Feedback, Panel } from './ui'
import { useApiData } from './useApiData'
import './dashboard.css'

const pages = [
  { path: '/dashboard', label: 'Overview', title: 'Dashboard Overview', icon: 'overview', description: 'Track AI usage and estimated resource consumption across your workloads.' },
  { path: '/dashboard/connect', label: 'Connect Application', icon: 'connect', description: 'Register an application and import daily usage from a CSV.' },
  { path: '/dashboard/auditor', label: 'Efficiency Auditor', icon: 'audit', description: 'Review usage patterns that may point to avoidable computation.' },
  { path: '/dashboard/water', label: 'Water Footprint', icon: 'water', description: 'See how energy use and water intensity shape your footprint estimate.' },
  { path: '/dashboard/optimization', label: 'Optimization Centre', icon: 'optimize', description: 'Review ways to reduce compute demand and validate the effect on quality.' },
  { path: '/dashboard/impact', label: 'Impact Comparison', icon: 'impact', description: 'Compare a baseline workload and a controlled caching experiment.' },
  { path: '/dashboard/reports', label: 'Reports', icon: 'reports', description: 'Review and export usage and sustainability data.' },
  { path: '/dashboard/analysis', label: 'Sustainability Analysis', icon: 'analysis', description: 'Run the audit, water footprint analysis, and recommendations in one workflow.' },
  { path: '/dashboard/demo', label: 'AI Demo', icon: 'demo', description: 'Ask an FAQ and compare a fresh response with a cache hit.' },
  { path: '/dashboard/profile', label: 'Profile', icon: 'profile', description: 'Manage your AquaCompute AI profile.' },
]

const loadApplications = (_, signal) => listApplications(signal)
const importedPaths = new Set(['/dashboard', '/dashboard/water', '/dashboard/reports'])

function readWaterAssumptions(key) {
  try {
    const saved = JSON.parse(localStorage.getItem(key))
    if (typeof saved?.direct === 'string' && typeof saved?.indirect === 'string') return saved
  } catch {
    // An unavailable store or malformed entry can be replaced by a new estimate.
  }
  return null
}

function ImportedContent({ application, path, result, onRetry, waterAssumptions, onSaveWaterAssumptions }) {
  if (result.loading) return <Feedback tone="loading">Loading imported usage…</Feedback>
  if (result.error) return (
    <Panel title="Could not load usage">
      <Feedback tone="error">{result.error}</Feedback>
      <button className="dash-button dash-export" type="button" onClick={onRetry}>Retry usage request</button>
    </Panel>
  )
  const { summary, rows } = result.data
  if (path === '/dashboard') return <ImportedOverview summary={summary} rows={rows}
    applicationName={application.name} waterAssumptions={waterAssumptions} />
  if (!summary.days) return (
    <Panel title="No imported usage yet">
      <Feedback>Upload a usage CSV for {application.name} to see metrics and reports.</Feedback>
      <a className="dash-button dash-export" href="#/dashboard/connect">Import usage CSV</a>
    </Panel>
  )
  if (path === '/dashboard/water') return <ImportedWater key={application.id} summary={summary}
    savedAssumptions={waterAssumptions} onSaveAssumptions={onSaveWaterAssumptions} />
  return <ImportedReports id={application.id} summary={summary} rows={rows} />
}

export default function Dashboard({ path, user, onProfile, onSignOut, signingOut, logoutError }) {
  const [collapsed, setCollapsed] = useState(false)
  const [mobileOpen, setMobileOpen] = useState(false)
  const [rates, setRates] = useState(assumptions)
  const [selection, setSelection] = useState(null)
  const [recentSave, setRecentSave] = useState(null)
  const [appRevision, setAppRevision] = useState(0)
  const [usageRevision, setUsageRevision] = useState(0)
  const [waterAssumptionUpdates, setWaterAssumptionUpdates] = useState({})
  const isProfile = path === '/dashboard/profile'
  const appResult = useApiData(loadApplications, isProfile ? null : 'list', appRevision)
  const apps = appResult.data ?? []
  const pendingApp = appResult.loading ? recentSave : null
  const applications = pendingApp
    ? [...apps.filter(({ id }) => id !== pendingApp.id), pendingApp]
    : apps
  const isImpact = path === '/dashboard/impact'
  const isAnalysis = path === '/dashboard/analysis'
  const isDemo = path === '/dashboard/demo'
  const requiresApplication = isImpact || isAnalysis || isDemo
  const selectedId = (requiresApplication && selection === '' ? null : selection) ?? applications[0]?.id
  const application = applications.find(({ id }) => id === selectedId)
  const waterKey = application ? `aquacompute:water:${user.id}:${application.id}` : null
  const waterAssumptions = waterKey
    ? waterAssumptionUpdates[waterKey] ?? readWaterAssumptions(waterKey)
    : null
  const usesImportedData = Boolean(application) && importedPaths.has(path)
  const usesImportedAudit = Boolean(application) && path === '/dashboard/auditor'
  const usesImportedOptimization = Boolean(application) && path === '/dashboard/optimization'
  const usageResult = useApiData(loadUsage, usesImportedData ? selectedId : null, usageRevision)
  const heading = useRef(null)
  const toggle = useRef(null)
  const index = pages.findIndex((item) => item.path === path)
  const page = pages[index] ?? { label: 'Dashboard page not found', description: 'Choose a dashboard screen from the sidebar.' }
  const showLookupState = !isProfile && !application && selection !== '' && (appResult.loading || appResult.error)
  const source = isProfile ? 'Account' : index === 1 ? 'Application setup'
    : showLookupState ? 'Application data'
      : isImpact ? 'Experiment results' : isAnalysis ? 'Stored application data' : isDemo ? 'FAQ assistant'
        : usesImportedData ? 'Imported usage' : usesImportedAudit || usesImportedOptimization ? 'Stored telemetry'
          : 'Illustrative demo data'
  const screens = [
    <Overview rates={rates} />,
    <ConnectApplication key={application?.id ?? 'new'} application={application}
      recentlySaved={recentSave?.id === application?.id && Boolean(recentSave)}
      onSaved={(saved) => {
        setRecentSave(saved)
        setSelection(saved.id)
        setAppRevision((value) => value + 1)
      }} onImported={refreshUsage} />,
    usesImportedAudit ? <EfficiencyAuditor key={application.id} application={application} /> : <Auditor />,
    <WaterFootprint rates={rates} onChange={setRates} />,
    usesImportedOptimization ? <OptimizationCentre key={application.id} application={application} /> : <Optimization />,
    <ExperimentImpact key={application?.id ?? 'no-application'} application={application} />,
    <Reports rates={rates} />,
    <SustainabilityAnalysis key={application?.id ?? 'no-application'} application={application} />,
    <AIDemo key={application?.id ?? 'demo-no-application'} application={application} />,
    isProfile && <Profile user={user} onProfile={onProfile} />,
  ]

  function refreshUsage() {
    setUsageRevision((value) => value + 1)
  }

  function saveWaterAssumptions(inputs) {
    setWaterAssumptionUpdates((previous) => ({ ...previous, [waterKey]: inputs }))
    try {
      localStorage.setItem(waterKey, JSON.stringify(inputs))
    } catch {
      // The submitted assumptions are still available for this dashboard session.
    }
  }

  useEffect(() => {
    window.scrollTo({ top: 0, behavior: 'instant' })
    heading.current?.focus({ preventScroll: true })
  }, [path])

  function closeMenu() {
    if (mobileOpen && toggle.current?.getClientRects().length) {
      toggle.current.focus({ preventScroll: true })
    }
    setMobileOpen(false)
  }

  function handleKeyDown(event) {
    if (event.key === 'Escape' && mobileOpen) {
      closeMenu()
    }
  }

  return (
    <div className="dash" data-collapsed={collapsed} data-mobile-open={mobileOpen} onKeyDown={handleKeyDown}>
      <header className="dash-top">
        <button ref={toggle} type="button" className="dash-menu-toggle" aria-controls="dashboard-sidebar"
          aria-expanded={mobileOpen} aria-label={mobileOpen ? 'Close dashboard navigation' : 'Open dashboard navigation'}
          onClick={() => setMobileOpen(!mobileOpen)}>
          <DashboardIcon name={mobileOpen ? 'close' : 'menu'} />
        </button>
        <button type="button" className="dash-collapse" aria-controls="dashboard-sidebar" aria-expanded={!collapsed}
          aria-label={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
          title={collapsed ? 'Expand sidebar' : 'Collapse sidebar'} onClick={() => setCollapsed(!collapsed)}>
          <DashboardIcon name="sidebar" />
        </button>
        <span className="dash-top-label">Workspace <span aria-hidden="true">/</span> <strong>{page.label}</strong></span>
        <div className="dash-top-actions">
          <a className="dash-top-link" href="#home" onClick={closeMenu} aria-label="Landing page" title="Landing page">
            <DashboardIcon name="home" /><span>Home</span>
          </a>
          <a className="dash-top-link" href="#/dashboard/profile" onClick={closeMenu}
            aria-label="Profile" title={user.display_name}>
            <DashboardIcon name="profile" /><span>Profile</span>
          </a>
          <button className="dash-top-link dash-sign-out" type="button" disabled={signingOut} onClick={onSignOut}
            aria-label={signingOut ? 'Signing out' : 'Logout'} title="Logout">
            <DashboardIcon name="logout" /><span>{signingOut ? 'Signing out…' : 'Logout'}</span>
          </button>
        </div>
      </header>
      <aside className="dash-sidebar" id="dashboard-sidebar">
        <a className="dash-brand" href="#/dashboard" aria-label="AquaCompute AI overview" onClick={closeMenu}>
          <span className="navbar__logo" aria-hidden="true" />
          <span className="dash-nav-text">AquaCompute AI</span>
        </a>
        <nav aria-label="Dashboard">
          {pages.map(({ path: route, label, icon }) => (
            <a key={route} href={'#' + route} aria-label={label} title={label}
              aria-current={path === route ? 'page' : undefined} onClick={closeMenu}>
              <DashboardIcon name={icon} />
              <span className="dash-nav-text">{label}</span>
            </a>
          ))}
        </nav>
      </aside>
      <main className="dash-main">
        <div className="dash-page-header">
          <span className="dash-source-tag" data-demo={source === 'Illustrative demo data'}>{source}</span>
          <h1 ref={heading} tabIndex={-1}>{page.title ?? page.label}</h1>
          <p>{page.description}</p>
        </div>
        {logoutError && <Feedback tone="error">{logoutError}</Feedback>}
        {!isProfile && <div className="dash-inline dash-source">
          <label>
            Application
            <select value={application?.id ?? ''} onChange={(event) => {
              setSelection(event.target.value ? Number(event.target.value) : '')
            }}>
              {requiresApplication
                ? !application && <option value="">Select a registered application</option>
                : <option value="">Illustrative demo data</option>}
              {applications.map(({ id, name }) => <option value={id} key={id}>{name}</option>)}
            </select>
          </label>
          {appResult.loading && <Feedback tone="loading">Loading applications…</Feedback>}
          {appResult.error && (
            <>
              <Feedback tone="error">{appResult.error}</Feedback>
              <button className="dash-button dash-button--outline" type="button"
                onClick={() => setAppRevision((value) => value + 1)}>Retry applications</button>
            </>
          )}
          {!appResult.loading && !appResult.error && !applications.length && index !== 1 && (
            <Feedback>No registered applications yet. <a href="#/dashboard/connect">Register one to import usage.</a></Feedback>
          )}
        </div>}
        <div className="dash-content" key={path}>
          {showLookupState ? null : usesImportedData
            ? <ImportedContent application={application} path={path} result={usageResult} onRetry={refreshUsage}
              waterAssumptions={waterAssumptions} onSaveWaterAssumptions={saveWaterAssumptions} />
            : screens[index] ?? <a className="dash-button" href="#/dashboard">Return to overview</a>}
        </div>
      </main>
    </div>
  )
}
