// Everything under /gifts: the Gifts page (Calendars and Birthdays), and one planner per calendar. Inside `Calm`: a gift
// plan is not an alarm, so the kit draws errors in the warning colours and nothing in red (the confirm
// of the three delete dialogs is the one exception).
import { Calm, EmptyState, TextLink, usePageTitle } from '@homehub/sdk'
import { Route, Routes, useParams } from 'react-router-dom'
import { GiftsPage } from './gifts-page'
import { PlannerPage } from './planner'

function PlannerRoute() {
  const { id } = useParams()
  const number = Number(id)
  if (!Number.isInteger(number) || number <= 0) return <NotFound />
  // A new key per calendar, so no state from one calendar leaks into the next.
  return <PlannerPage key={number} id={number} />
}

/** A calendar that does not exist (or is someone else's: the server says 404 for both). */
export function NotFound() {
  usePageTitle('Calendar not found', 'Gifts')
  return (
    <EmptyState
      size="page"
      level={1}
      title="This calendar does not exist"
      body="It may have been deleted."
      action={
        <TextLink to="/gifts" standalone>
          Show all calendars
        </TextLink>
      }
    />
  )
}

export function GiftsApp() {
  return (
    <Calm>
      <Routes>
        <Route index element={<GiftsPage />} />
        <Route path=":id" element={<PlannerRoute />} />
        <Route path="*" element={<NotFound />} />
      </Routes>
    </Calm>
  )
}
