import type { FeatureModule } from '@homehub/sdk'
import { lazy } from 'react'
import { useInboxAsks, waitingLabel } from './asks'
import TasksApp from './TasksFrame'

/** The menu's count: the same number as the tab and the widget, nothing at 0. */
function useWaitingCount() {
  const { open } = useInboxAsks()
  return open.length > 0 ? { value: open.length, label: waitingLabel(open.length), tone: 'accent' as const } : null
}

const tasks: FeatureModule = {
  id: 'tasks',
  name: 'Agent tasks',
  // One Hub menu item: the "Needs you" tab and the roadmaps.
  nav: [{ label: 'Tasks', path: '/tasks', icon: 'list', useCount: useWaitingCount }],
  routes: [{ path: '/tasks/*', component: TasksApp }],
  panels: [
    {
      // The id stays: saved Home layouts and the e2e setup place `tasks:tasks-summary`.
      id: 'tasks-summary',
      title: 'Needs you',
      description: 'Questions and chats that wait for your answer.',
      component: lazy(() => import('./TasksSummary')),
      order: 1,
      icon: 'inbox',
      href: '/tasks',
      // Two columns: each ask reads on one line with its Answer button.
      size: 'wide',
    },
    {
      id: 'roadmap-summary',
      title: 'Roadmaps',
      description: 'How far each project is, and what comes next.',
      component: lazy(() => import('./roadmaps/RoadmapSummary')),
      order: 2,
      icon: 'milestone',
      href: '/tasks/roadmaps',
      size: 'normal',
    },
  ],
}

export default tasks
