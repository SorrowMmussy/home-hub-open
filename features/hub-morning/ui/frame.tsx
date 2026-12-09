// Everything under /morning. Today, History and Settings each render their own Page with the shared
// tab row; the evening is one focused page with a Back link. Morning never shows red: the routes sit
// inside the kit's Calm.
import { Button, Calm, EmptyState, Page, usePageTitle } from '@homehub/sdk'
import { Navigate, Route, Routes } from 'react-router-dom'
import { EveningPage } from './evening'
import { HistoryPage } from './history'
import { SettingsPage } from './settings'
import { MorningTabs } from './tabs'
import { TodayPage } from './today'

function NotFound() {
  usePageTitle('Not found', 'Morning')
  return (
    <Page title="Morning" tabs={<MorningTabs />}>
      <EmptyState
        size="page"
        title="This page does not exist"
        body="It may have moved."
        action={
          <Button variant="primary" to="/morning">
            Go to Today
          </Button>
        }
      />
    </Page>
  )
}

export function MorningApp() {
  return (
    <Calm>
      <Routes>
        <Route index element={<TodayPage />} />
        {/* The widget's and the nudge's link: Today with the form open, also to change a saved plan. */}
        <Route path="plan" element={<TodayPage plan />} />
        <Route path="evening" element={<EveningPage />} />
        <Route path="history" element={<HistoryPage />} />
        {/* The old address of the page History replaced. */}
        <Route path="insights" element={<Navigate to="/morning/history" replace />} />
        <Route path="settings" element={<SettingsPage />} />
        <Route path="*" element={<NotFound />} />
      </Routes>
    </Calm>
  )
}
