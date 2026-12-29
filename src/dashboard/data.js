export const usage = [
  { day: 'Mon', date: '2026-11-23', requests: 1540, tokens: 320000, energy: 3.2 },
  { day: 'Tue', date: '2026-11-24', requests: 1730, tokens: 361000, energy: 3.6 },
  { day: 'Wed', date: '2026-11-25', requests: 1610, tokens: 347000, energy: 3.4 },
  { day: 'Thu', date: '2026-11-26', requests: 2010, tokens: 418000, energy: 4.1 },
  { day: 'Fri', date: '2026-11-27', requests: 2230, tokens: 462000, energy: 4.4 },
  { day: 'Sat', date: '2026-11-28', requests: 1670, tokens: 331000, energy: 3.4 },
  { day: 'Sun', date: '2026-11-29', requests: 2050, tokens: 401000, energy: 4.7 },
]

export const assumptions = { direct: 0.5, indirect: 0.25 }
export const totals = usage.reduce((sum, row) => ({
  requests: sum.requests + row.requests,
  tokens: sum.tokens + row.tokens,
  energy: sum.energy + row.energy,
}), { requests: 0, tokens: 0, energy: 0 })

export const audit = [
  { type: 'Duplicate requests', app: 'Customer assistant', count: 184, severity: 'Medium', details: 'Identical prompts were submitted within a short time window. Review retries and cache eligibility.' },
  { type: 'Excessive token usage', app: 'Document summarizer', count: 76, severity: 'High', details: 'Some requests include the entire document history. Review whether shorter context meets quality requirements.' },
  { type: 'Potential agent loops', app: 'Research agent', count: 12, severity: 'High', details: 'Repeated tool calls used the same inputs without producing new results. Review the traces before setting a stop condition.' },
]

export const recommendations = [
  { title: 'Caching', tag: 'REDUCE REPEATED INFERENCE', text: 'Cache stable responses using a key that includes model, prompt, and access scope. Set expiry based on how quickly the source data changes.' },
  { title: 'Model routing', tag: 'MATCH MODEL TO TASK', text: 'Benchmark a smaller model on routine requests and route more complex tasks to a larger model when needed.' },
  { title: 'Context optimization', tag: 'SEND FEWER TOKENS', text: 'Trim stale conversation turns and retrieve only relevant excerpts. Check output quality on representative prompts.' },
  { title: 'Duplicate request prevention', tag: 'AVOID REDUNDANT WORK', text: 'Use idempotency keys to identify retries and reuse results for requests that are already in flight.' },
]

export const number = new Intl.NumberFormat('en', { maximumFractionDigits: 2 })
export const compact = new Intl.NumberFormat('en', { notation: 'compact', maximumFractionDigits: 2 })

export function estimateWater(energy, rates) {
  return { direct: energy * rates.direct, indirect: energy * rates.indirect }
}

export function calculateImportedWater(energy, inputs) {
  const errors = {}
  const rates = {}
  for (const field of ['direct', 'indirect']) {
    const text = inputs[field].trim()
    const rate = Number(text)
    if (!/^(?:\d+(?:\.\d*)?|\.\d+)$/.test(text) || !Number.isFinite(rate) || rate > 1000) {
      errors[field] = 'Enter a number from 0 to 1000 L/kWh.'
    } else {
      rates[field] = rate
    }
  }
  if (Object.keys(errors).length) return { errors }

  const { direct, indirect } = estimateWater(energy, rates)
  return { errors, estimate: { direct, indirect, total: direct + indirect } }
}

const waterNumber = new Intl.NumberFormat('en', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
export const formatWaterLitres = (value) => waterNumber.format(value) + ' L'

export function exportCsv(filename, columns, rows) {
  const encode = (value) => '"' + String(value).replaceAll('"', '""') + '"'
  const csv = [columns, ...rows].map((row) => row.map(encode).join(',')).join('\r\n')
  const url = URL.createObjectURL(new Blob([csv], { type: 'text/csv;charset=utf-8' }))
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  document.body.append(link)
  link.click()
  link.remove()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}
