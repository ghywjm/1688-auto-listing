import { useEffect } from 'react'
import { useBlocker } from 'react-router'

export function useUnsavedChanges(dirty: boolean) {
  const blocker = useBlocker(({ currentLocation, nextLocation }) => dirty && (
    currentLocation.pathname !== nextLocation.pathname ||
    new URLSearchParams(currentLocation.search).get('task_id') !== new URLSearchParams(nextLocation.search).get('task_id')
  ))

  useEffect(() => {
    if (blocker.state !== 'blocked') return
    if (!dirty || window.confirm('还有未保存的修改，确定放弃修改并离开吗？')) blocker.proceed()
    else blocker.reset()
  }, [blocker, dirty])

  useEffect(() => {
    if (!dirty) return
    const preventUnload = (event: BeforeUnloadEvent) => event.preventDefault()
    window.addEventListener('beforeunload', preventUnload)
    return () => window.removeEventListener('beforeunload', preventUnload)
  }, [dirty])
}
