import { Page, Sheet, usePageTitle } from '@homehub/sdk'
import { useMe } from '../auth'
import { ActivitySection } from './household/activity'
import { InviteSection } from './household/invites'
import { PeopleSection } from './household/people'
import NotFound from './NotFound'

function HouseholdSheet({ moduleNames }: { moduleNames: Record<string, string> }) {
  usePageTitle('Household')
  return (
    // One level under Account (the owner reaches it from there, and the menu marks Account for both),
    // so the way back is the header's Back link.
    <Page
      title="Household"
      subtitle="Who is in this Hub, what they may open, and invite links."
      back={{ to: '/account', label: 'Account' }}
      width="narrow"
    >
      <Sheet>
        <InviteSection />
        <PeopleSection names={moduleNames} />
        <ActivitySection names={moduleNames} />
      </Sheet>
    </Page>
  )
}

/** `/household`, the owner's page: invite links, people and what they may open, and the activity log. */
export default function HouseholdPage({ moduleNames = {} }: { moduleNames?: Record<string, string> }) {
  const me = useMe().data
  // Not the owner: the page does not exist for them, and no household call is made.
  if (!me || me.role !== 'owner') return <NotFound />
  return <HouseholdSheet moduleNames={moduleNames} />
}
