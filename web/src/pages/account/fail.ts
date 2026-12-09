import { isStatus, waitMessage } from '../../family/api'

/** What a failed call on the Account page says: what happened, then what to do. */
export function failMessage(error: unknown): string {
  if (isStatus(error, 0)) return 'Cannot reach the Hub. Check your connection and try again.'
  if (isStatus(error, 429)) return waitMessage(error)
  if (isStatus(error, 404)) return 'That space is gone. The list is up to date again.'
  if (isStatus(error, 403)) return 'Only the manager of the space can do that.'
  return 'That did not work. Try again.'
}
