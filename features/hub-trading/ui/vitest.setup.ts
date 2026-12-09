import '@testing-library/jest-dom/vitest'
import { setHubSession } from '@homehub/sdk'
import { cleanup } from '@testing-library/react'
import { afterEach, beforeEach } from 'vitest'

// Every test runs signed in as the owner (person 1), as the shell does before a module page shows:
// the per-person storage (`userStorage('trading')`) keeps nothing without a session.
beforeEach(() => setHubSession({ userId: 1, role: 'owner', displayName: 'Owner', spaces: [], modules: [{ name: 'trading', spaces: 'none' }] }))
afterEach(() => {
  cleanup()
  setHubSession(null)
})
