import { Button, Page, Sheet, TextLink, usePageTitle } from '@homehub/sdk'
import { useMe } from '../auth'
import { SecurityLogSection } from './account/log'
import { PasswordSection } from './account/password'
import { SpacesSection } from './account/spaces'
import { YouSection } from './account/you'

/**
 * `/account`: one narrow sheet with the person's name and Present mode shortcut, the password, shared
 * spaces and the security log. The owner reaches Household from here.
 */
export default function AccountPage() {
  usePageTitle('Account')
  const me = useMe().data
  if (!me) return null
  return (
    <Page
      title="Account"
      width="narrow"
      actions={
        me.role === 'owner' ? (
          <Button variant="secondary" icon="users" to="/household">
            Household
          </Button>
        ) : undefined
      }
    >
      <Sheet>
        <YouSection me={me} />
        <PasswordSection />
        <SpacesSection me={me} />
        <SecurityLogSection />
      </Sheet>
      {/* The fonts, icons and colours come with credit lines; this is where a person finds them. */}
      <p className="text-meta text-fg-3 max-md:px-0">
        <TextLink href="/CREDITS.txt" external standalone>
          Credits and licences
        </TextLink>
      </p>
    </Page>
  )
}
