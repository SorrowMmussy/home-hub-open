import { formatDate } from '@homehub/sdk'
import { codeOf, isStatus, waitMessage } from '../../family/api'

/** What a failed household call says: what happened, then what to do. */
export function failMessage(error: unknown): string {
  if (isStatus(error, 0)) return 'Cannot reach the Hub. Check your connection and try again.'
  if (isStatus(error, 429)) return waitMessage(error)
  if (codeOf(error) === 'owner_stays') return 'The owner always stays active.'
  if (codeOf(error) === 'invite_used') return 'That link was used already.'
  return 'That did not work. Try again.'
}

/** A module's name as the menu shows it, or its id with a capital first letter. */
export const moduleName = (name: string, names: Record<string, string>) =>
  names[name] ?? name.charAt(0).toUpperCase() + name.slice(1)

/** A moment in the kit's form ("2 Dec 2026, 14:05"), in a `time` element. */
export function When({ at, className }: { at: string; className?: string }) {
  return (
    <time dateTime={at} className={className}>
      {formatDate(at, 'time') || at}
    </time>
  )
}
