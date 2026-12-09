import { Badge, Button, EmptyState, ErrorState, MetaList, Notice, Row, Rows, SheetSection, SkeletonRows, formatDate, type StateName } from '@homehub/sdk'
import { useQueryClient } from '@tanstack/react-query'
import { useRef, useState } from 'react'
import { calls, invitesKey, useAction, useInvites, type InviteLink, type MadeLink } from '../../family/api'
import { LinkReveal } from '../../family/ui'
import { When, failMessage } from './common'

type LinkState = 'open' | 'used' | 'revoked' | 'expired'

function linkState(link: InviteLink, now = Date.now()): LinkState {
  if (link.used_at) return 'used'
  if (link.revoked_at) return 'revoked'
  return Date.parse(link.expires_at) <= now ? 'expired' : 'open'
}

// An open link is "not yet" (used or run out); a used one is done. Revoked and expired are plain labels:
// nothing is wrong and nothing waits, so they wear no state colour.
const LOOK: Record<LinkState, { label: string; state?: StateName }> = {
  open: { label: 'Open', state: 'scheduled' },
  used: { label: 'Used', state: 'ok' },
  revoked: { label: 'Revoked' },
  expired: { label: 'Expired' },
}

/** Every link made so far, with its state in words and "Revoke" while it is open. */
function InviteList({ invites, revoking, onRevoke }: { invites: InviteLink[]; revoking: boolean; onRevoke: (id: number) => void }) {
  return (
    <Rows data-testid="invite-list">
      {invites.map((inv) => {
        const state = linkState(inv)
        const what = inv.kind === 'join' ? 'Invite link' : `Password reset for ${inv.username ?? 'someone'}`
        return (
          <Row
            key={inv.id}
            // The state sits beside the name, so the right edge holds only the action and the badges
            // do not jump between rows that have one and rows that do not.
            title={
              <span className="flex flex-wrap items-center gap-x-2 gap-y-1">
                <span>{what}</span>
                <Badge state={LOOK[state].state}>{LOOK[state].label}</Badge>
              </span>
            }
            description={
              <MetaList
                items={[
                  <>
                    Made <When at={inv.created_at} />
                  </>,
                  <>
                    Until <When at={inv.expires_at} />
                  </>,
                ]}
              />
            }
            action={
              state === 'open' ? (
                <Button
                  variant="secondary"
                  size="sm"
                  aria-label={`Revoke ${what.toLowerCase()} made ${formatDate(inv.created_at, 'time')}`}
                  disabled={revoking}
                  onClick={() => onRevoke(inv.id)}
                >
                  Revoke
                </Button>
              ) : undefined
            }
          />
        )
      })}
    </Rows>
  )
}

/** Invite someone: makes a one-time join link, shows it once, and lists every link with its state. */
export function InviteSection() {
  const qc = useQueryClient()
  const invites = useInvites()
  const [link, setLink] = useState<MadeLink | null>(null)
  const make = useAction(calls.makeInvite)
  const makeRef = useRef<HTMLButtonElement | null>(null)
  const revoke = useAction(async (id: number) => {
    await calls.revokeInvite(id)
    await qc.invalidateQueries({ queryKey: invitesKey })
  })

  return (
    <SheetSection title="Invite someone" description="Make a one-time link and send it yourself, in any messenger.">
      <Button
        ref={makeRef}
        variant="primary"
        icon="link"
        loading={make.pending}
        onClick={async () => {
          const result = await make.run()
          if (result.ok) {
            setLink(result.data)
            void qc.invalidateQueries({ queryKey: invitesKey })
          }
        }}
      >
        Make a link
      </Button>
      {make.error != null ? (
        <Notice tone="out" className="mt-4">
          {failMessage(make.error)}
        </Notice>
      ) : null}
      {link ? (
        <div className="mt-4">
          <LinkReveal
            link={link}
            label="Invite link"
            onClose={() => {
              // Done goes away with the box: focus goes back to the button that made the link.
              makeRef.current?.focus()
              setLink(null)
            }}
          />
        </div>
      ) : null}

      {invites.isSuccess && invites.data.length === 0 ? (
        // With no links the heading would only repeat the empty state, so the empty state stands alone.
        <EmptyState className="mt-6" title="No links yet" body="Each link you make shows here, with whether it was used." />
      ) : (
        <>
          <h3 className="mt-6 text-body font-semibold text-fg">Links</h3>
          <div className="mt-1">
            {invites.isPending ? (
              <SkeletonRows count={2} />
            ) : invites.isError ? (
              <ErrorState className="py-3" title="Couldn't load the links" onRetry={() => void invites.refetch()} />
            ) : (
              <InviteList invites={invites.data} revoking={revoke.pending} onRevoke={(id) => void revoke.run(id)} />
            )}
          </div>
        </>
      )}
      {revoke.error != null ? (
        <Notice tone="out" className="mt-3">
          {failMessage(revoke.error)}
        </Notice>
      ) : null}
    </SheetSection>
  )
}
