// Fixtures for the SDK's own tests (and the shell's). Not exported from the package index.
import type { HubModule, HubSession, HubSpace } from './session'

export function space(id: number, name: string, extra: Partial<HubSpace> = {}): HubSpace {
  return {
    id,
    kind: 'shared',
    name,
    role: 'editor',
    can_write: true,
    members: [
      { user_id: 1, display_name: 'Alice', role: 'manager', status: 'active' },
      { user_id: 2, display_name: 'Ana', role: 'editor', status: 'active' },
    ],
    ...extra,
  }
}

export const privateSpace: HubSpace = {
  id: 10,
  kind: 'personal',
  name: 'Private',
  role: 'manager',
  can_write: true,
  members: [{ user_id: 1, display_name: 'Alice', role: 'manager', status: 'active' }],
}

export function session(extra: Partial<NonNullable<HubSession>> = {}): NonNullable<HubSession> {
  const modules: HubModule[] = [
    { name: 'budget', spaces: 'shared' },
    { name: 'tasks', spaces: 'personal' },
    { name: 'status', spaces: 'none' },
  ]
  return {
    userId: 1,
    role: 'owner',
    displayName: 'Alice',
    spaces: [privateSpace, space(20, 'Home')],
    modules,
    ...extra,
  }
}
