import { Badge } from '@homehub/sdk'
import { STATUS_LABEL, type TaskStatus } from './tasks'

/** Status in words: Failed, Done and Queued are states; Running is a label in the accent. */
export function TaskStatusBadge({ status }: { status: TaskStatus }) {
  const label = STATUS_LABEL[status]
  if (status === 'failed') return <Badge state="error">{label}</Badge>
  if (status === 'done') return <Badge state="ok">{label}</Badge>
  if (status === 'queued') return <Badge state="scheduled">{label}</Badge>
  return <Badge tone="accent">{label}</Badge>
}
