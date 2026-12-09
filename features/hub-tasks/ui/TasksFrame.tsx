// Everything under /tasks: two tabs, each its own `Page` "Tasks" (TasksPage.tsx). The wrapper holds
// what both share, the Refresh state.
import { Navigate, Route, Routes } from 'react-router-dom'
import NeedsYouTab from './roadmaps/NeedsYou'
import RoadmapsPage from './roadmaps/RoadmapsPage'
import { RefreshProvider } from './TasksPage'

export default function TasksApp() {
  return (
    <RefreshProvider>
      <Routes>
        <Route index element={<NeedsYouTab />} />
        <Route path="roadmaps" element={<RoadmapsPage />} />
        <Route path="roadmaps/:slug" element={<RoadmapsPage />} />
        <Route path="*" element={<Navigate to="/tasks" replace />} />
      </Routes>
    </RefreshProvider>
  )
}
