import { useId } from 'react'
import { Button } from '@heroui/react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { json, taskPath } from '../api'
import { useShopScope } from '../shops'
import type { Generation } from './model'

export default function ResumeImages({ taskId, generation, state }: {
  taskId: string; generation: Generation; state?: string
}) {
  const { api, shopQueryKey } = useShopScope()
  const warningId = useId()
  const client = useQueryClient()
  const { remote, generation_revision: revision, commands } = generation
  const actions = remote?.available_actions ?? []
  const replay = actions.includes('resume_with_replay') && !actions.includes('resume')
  const command = commands?.findLast(item => item.operation === 'resume')
  const resume = useMutation({
    mutationFn: (run: number) => api<Generation>(`${taskPath(taskId)}/image-generations/${revision}/resume`, json('POST', {
      command_id: crypto.randomUUID?.() ?? `ui-resume-${Date.now()}`,
      expected_run_no: run, allow_uncertain_replay: replay, confirmed_replay: replay,
    })),
    onSuccess: updated => {
      client.setQueryData<Generation[]>(shopQueryKey('image-generations', taskId),
        list => list?.map(item => item.generation_revision === revision ? updated : item))
    },
  })
  if (!state || ['WORKFLOW_STOPPED', 'PUBLISHING', 'PUBLISHED', 'PUBLISH_UNKNOWN'].includes(state) ||
    !generation.selected || generation.manual_takeover || generation.stop_requested || !remote ||
    (!replay && !actions.includes('resume'))) return null
  const busy = resume.isPending || commands?.some(item => item.status === 'pending')
  const fill = remote.reason?.code === 'missing_images' && !replay
  const label = fill ? '补齐缺图' : replay ? '重发并续跑' : remote.reason?.code === 'qc_incomplete' ? '续跑质检' : '续跑生图'
  const queuedLabel = fill ? '补图已排队' : '续跑已排队'
  return <>
    <Button className={replay ? 'btn ghost' : 'btn'} isDisabled={busy} aria-describedby={replay && !busy ? warningId : undefined} onPress={() => {
      if (replay && !window.confirm('上次生图结果尚未确认，供应方可能已完成处理。重发可能再次计费，确认重发并续跑吗？')) return
      if (fill && !window.confirm(`${remote.reason?.message}\n只生成未出图的图位，保留已有图片。补图可能计费，完成后请重新核对审核草稿。确认补图吗？`)) return
      resume.mutate(remote.run_no)
    }}>{resume.isPending ? '正在提交…' : command?.status === 'pending' ? queuedLabel : label}</Button>
    {replay && !busy && <p id={warningId} className="hint mb-0 w-full break-normal text-warn">重发可能再次计费，请先向供应方核实。</p>}
    {!busy && (resume.error || command?.status === 'rejected') &&
      <p role="alert" className="hint mb-0 w-full break-normal wrap-anywhere text-fail">续跑未受理。{resume.error?.message || command?.error}</p>}
  </>
}
