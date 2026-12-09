import '@testing-library/jest-dom/vitest'
import { setHubSession, type HubSession } from '@homehub/sdk'
import { cleanup } from '@testing-library/react'
import { afterEach } from 'vitest'

// jsdom has no scrolling; the frame's scroll memory and the logger call these.
window.scrollTo = () => {}
Element.prototype.scrollIntoView = () => {}

/** The person every test is signed in as (the shell sets it from /api/auth/me): the Hub owner,
 *  user 1, as before people had their own data. The storage tests switch people themselves. */
export const TEST_SESSION: HubSession = { userId: 1, role: 'owner', displayName: 'Alice', spaces: [], modules: [] }
setHubSession(TEST_SESSION)

afterEach(() => {
  cleanup()
  setHubSession(TEST_SESSION)
  localStorage.clear()
  sessionStorage.clear()
})
