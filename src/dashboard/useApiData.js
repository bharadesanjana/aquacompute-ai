import { useEffect, useState } from 'react'

export function useApiData(loader, id, revision) {
  const [result, setResult] = useState(null)

  useEffect(() => {
    if (id === null) return
    const controller = new AbortController()
    loader(id, controller.signal).then(
      (data) => {
        if (!controller.signal.aborted) setResult({ id, revision, data })
      },
      (error) => {
        if (!controller.signal.aborted) setResult({ id, revision, error: error.message })
      },
    )
    return () => controller.abort()
  }, [loader, id, revision])

  if (id === null) return {}
  if (result?.id !== id) return { loading: true }
  return result.revision === revision ? result : { loading: true, data: result.data }
}
