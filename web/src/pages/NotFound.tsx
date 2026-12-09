import { Button, EmptyState, usePageTitle } from '@homehub/sdk'

/** The one "page does not exist" state: unknown paths, hidden modules, and owner pages for adults. */
export default function NotFound() {
  usePageTitle('Page not found')
  return (
    <EmptyState
      size="page"
      level={1}
      title="This page does not exist"
      body="It may have moved. Go back to Home."
      action={<Button to="/">Go to Home</Button>}
    />
  )
}
