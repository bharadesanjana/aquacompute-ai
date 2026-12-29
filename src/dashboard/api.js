const base = (import.meta.env.VITE_API_BASE_URL || '').replace(/\/+$/, '')
const applicationPath = (id) => '/api/applications/' + id

async function request(path, options, contentType = 'application/json') {
  let response
  try {
    response = await fetch(base + path, { credentials: 'include', ...options })
  } catch (error) {
    if (error.name === 'AbortError') throw error
    throw new Error('Could not reach the AquaCompute API. Check that the local backend is running.', { cause: error })
  }
  if (!response.ok) {
    const data = await response.json().catch(() => null)
    const detail = data?.detail
    if (path === '/api/applications' && response.status === 404) {
      throw new Error('The running FastAPI app has no application endpoint. Start backend.main:app from the frontend directory.')
    }
    if (!data && response.status >= 500) {
      throw new Error('The API proxy could not complete the request. Check that backend.main:app is running on the configured port.')
    }
    const error = new Error(typeof detail === 'string'
      ? detail
      : Array.isArray(detail) ? detail.map(({ msg }) => msg).join(' ') : 'Request failed (' + response.status + ').')
    error.status = response.status
    if (response.status === 401 && (!path.startsWith('/api/auth/') || options?.method === 'PUT')) {
      window.dispatchEvent(new Event('aqua-session-expired'))
    }
    throw error
  }
  if (!response.headers.get('content-type')?.includes(contentType)) {
    throw new Error('The server returned an unexpected response. Check that /api is forwarded to FastAPI.')
  }
  return response
}

export async function getProfile(signal) {
  return (await request('/api/auth/me', { signal, cache: 'no-store' })).json()
}

async function accountRequest(path, method, data) {
  return (await request('/api/auth/' + path, {
    method,
    headers: { 'Content-Type': 'application/json' },
    body: data === undefined ? undefined : JSON.stringify(data),
  })).json()
}

export const registerAccount = (fields) => accountRequest('register', 'POST', fields)
export const loginAccount = (fields) => accountRequest('login', 'POST', fields)
export const logoutAccount = () => accountRequest('logout', 'POST')
export const updateProfile = (fields) => accountRequest('me', 'PUT', fields)

export async function* analyzeSustainability(id, options, signal) {
  const response = await request(applicationPath(id) + '/sustainability/analysis', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(options),
    signal,
  }, 'application/x-ndjson')
  if (!response.body) throw new Error('The API returned no analysis stream.')
  let pending = ''
  for await (const chunk of response.body.pipeThrough(new TextDecoderStream())) {
    pending += chunk
    const lines = pending.split('\n')
    pending = lines.pop()
    for (const line of lines) {
      if (line.trim()) yield JSON.parse(line)
    }
  }
  if (pending.trim()) yield JSON.parse(pending)
}

export const listApplications = async (signal) => (await request('/api/applications', { signal })).json()

export async function askDemoQuestion(id, payload, signal) {
  return (await request(applicationPath(id) + '/demo/answer', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
    signal,
  })).json()
}

export async function runDemoComparison(id, questions, signal) {
  return (await request(applicationPath(id) + '/demo/comparison', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ questions }),
    signal,
  })).json()
}

export async function loadDemoCapabilities(id, signal) {
  return (await request(applicationPath(id) + '/demo/capabilities', { signal })).json()
}

export async function saveApplication(id, fields) {
  const response = await request(id ? applicationPath(id) : '/api/applications', {
    method: id ? 'PUT' : 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(fields),
  })
  return response.json()
}

async function uploadCsv(id, path, file) {
  const response = await request(applicationPath(id) + path, {
    method: 'POST',
    headers: { 'Content-Type': 'text/csv' },
    body: file,
  })
  return response.json()
}

export const uploadUsage = (id, file) => uploadCsv(id, '/usage/import', file)
export const uploadRequestLogs = (id, file) => uploadCsv(id, '/telemetry/import', file)

export async function loadAudit(id, thresholds, signal) {
  const query = new URLSearchParams(thresholds).toString()
  return (await request(applicationPath(id) + '/audit/findings' + (query ? '?' + query : ''), { signal })).json()
}

const optimizationPath = (id) => applicationPath(id) + '/optimization/recommendations'
const experimentPath = (id) => applicationPath(id) + '/optimization/experiments'
const geminiPath = (id) => applicationPath(id) + '/optimization/gemini-experiments'

export async function loadExperiments(id, signal) {
  return (await request(experimentPath(id), { signal })).json()
}

export async function runOptimizationExperiment(id, assumptions) {
  return postExperiment(experimentPath(id), assumptions)
}

export async function loadGeminiExperiments(id, signal) {
  return (await request(geminiPath(id), { signal, cache: 'no-store' })).json()
}

export async function runGeminiExperiment(id, options) {
  return postExperiment(geminiPath(id), options)
}

async function postExperiment(path, options) {
  const response = await request(path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(options),
  })
  return response.json()
}

export async function loadRecommendations(id, signal) {
  return (await request(optimizationPath(id), { signal })).json()
}

export async function saveRecommendationReview(id, recommendationId, status) {
  const path = optimizationPath(id) + '/' + encodeURIComponent(recommendationId) + '/status'
  const response = await request(path, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ status }),
  })
  return response.json()
}

export async function loadUsage(id, signal) {
  const prefix = applicationPath(id) + '/dashboard/'
  const [summary, trends] = await Promise.all(['summary', 'trends'].map(async (endpoint) =>
    (await request(prefix + endpoint, { signal })).json()
  ))
  return { summary, rows: trends.rows }
}

export const usageReportUrl = (id) => base + applicationPath(id) + '/reports/usage.csv'
