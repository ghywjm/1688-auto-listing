import { createContext, useContext, useEffect, useRef } from 'react'
import { useBlocker } from 'react-router'

export const UnsavedForms = createContext<Set<symbol>>(new Set())

export function useUnsavedChanges(dirty: boolean) {
  const forms = useContext(UnsavedForms)
  useEffect(() => {
    if (!dirty) return
    const form = Symbol()
    forms.add(form)
    const preventUnload = (event: BeforeUnloadEvent) => event.preventDefault()
    window.addEventListener('beforeunload', preventUnload)
    return () => {
      forms.delete(form)
      window.removeEventListener('beforeunload', preventUnload)
    }
  }, [dirty, forms])
}

// 工作台和店铺设置可同时编辑，整个路由只注册一个离开确认。
export function useNavigationGuard() {
  const forms = useRef(new Set<symbol>()).current
  const blocker = useBlocker(({ currentLocation, nextLocation }) => forms.size > 0 && (
    currentLocation.pathname !== nextLocation.pathname ||
    new URLSearchParams(currentLocation.search).get('task_id') !== new URLSearchParams(nextLocation.search).get('task_id') ||
    new URLSearchParams(currentLocation.search).get('shop_id') !== new URLSearchParams(nextLocation.search).get('shop_id')
  ))

  useEffect(() => {
    if (blocker.state !== 'blocked') return
    if (!forms.size || window.confirm('还有未保存的修改，确定放弃修改并离开吗？')) blocker.proceed()
    else blocker.reset()
  }, [blocker, forms])
  return forms
}
