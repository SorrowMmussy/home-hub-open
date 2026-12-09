// What both tabs of Tasks share: one `Page` "Tasks" with Refresh and the tab list (Needs you, Roadmaps).
// Refresh reads everything the tabs show once; nothing polls.
import { Button, IconButton, Page, TabNav, useIsPhone } from '@homehub/sdk'
import { useQueryClient } from '@tanstack/react-query'
import { createContext, useCallback, useContext, useMemo, useState, type ReactNode } from 'react'
import { useInboxAsks, waitingLabel } from './asks'
import { CHATS_PATH } from './chats/api'
import { ROADMAPS_PATH, useRoadmaps } from './roadmaps/api'
import { TASKS_PATH } from './tasks'

type Refresh = { refreshing: boolean; refresh: () => void }

const RefreshContext = createContext<Refresh>({ refreshing: false, refresh: () => undefined })

const OURS = [ROADMAPS_PATH, CHATS_PATH, TASKS_PATH]

/** Holds the Refresh state for both tabs (it outlives a tab switch). */
export function RefreshProvider({ children }: { children: ReactNode }) {
  const client = useQueryClient()
  const [refreshing, setRefreshing] = useState(false)
  const refresh = useCallback(() => {
    if (refreshing) return
    setRefreshing(true)
    // Reads what is on screen now and marks the rest stale, so the other tab reads it when it opens.
    void client
      .invalidateQueries({
        predicate: (query) => {
          const head = query.queryKey[0]
          return typeof head === 'string' && OURS.some((path) => head.startsWith(path))
        },
      })
      .finally(() => setRefreshing(false))
  }, [client, refreshing])
  const value = useMemo(() => ({ refreshing, refresh }), [refreshing, refresh])
  return <RefreshContext.Provider value={value}>{children}</RefreshContext.Provider>
}

function RefreshButton() {
  const { refreshing, refresh } = useContext(RefreshContext)
  const phone = useIsPhone()
  return phone ? (
    <IconButton icon="refresh-cw" label="Refresh" loading={refreshing} onClick={refresh} />
  ) : (
    <Button variant="ghost" icon="refresh-cw" loading={refreshing} onClick={refresh}>
      Refresh
    </Button>
  )
}

/** "Needs you" with the open asks (the accent count), "Roadmaps" with the listed projects. */
export function TasksTabs() {
  const { open } = useInboxAsks()
  const projects = useRoadmaps()
  const listed = projects.data?.filter((p) => !p.archived).length
  return (
    <TabNav
      label="Tasks"
      items={[
        { to: '/tasks', end: true, label: 'Needs you', count: open.length > 0 ? open.length : undefined, countTone: 'accent', countLabel: waitingLabel(open.length) },
        { to: '/tasks/roadmaps', label: 'Roadmaps', count: listed || undefined },
      ]}
    />
  )
}

/** One screen of Tasks: the header, the tabs and the screen's sheets. */
export function TasksPage({ children, ...hooks }: { children: ReactNode } & { [key: `data-${string}`]: string | undefined }) {
  return (
    <Page title="Tasks" actions={<RefreshButton />} tabs={<TasksTabs />} {...hooks}>
      {children}
    </Page>
  )
}
