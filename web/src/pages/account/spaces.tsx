import { Badge, Button, EmptyState, IconButton, Menu, MenuItem, Notice, Row, Rows, SheetSection, joinNames, type HubSpace } from '@homehub/sdk'
import { useQueryClient } from '@tanstack/react-query'
import { useEffect, useId, useRef, useState } from 'react'
import { refreshMe, type Me } from '../../auth'
import { roleLabel } from '../../family/actions'
import { calls, useAction } from '../../family/api'
import { failMessage } from './fail'
import { DeleteSpaceConfirm, LeaveSpaceConfirm, MembersDialog, NewSpaceDialog, RenameDialog } from './space-dialogs'

/** "Shared with Ana and Ben, 1 invited", or who has not joined yet. */
function sharedLine(space: HubSpace, myId: number): string {
  const others = space.members.filter((m) => m.user_id !== myId)
  const active = others.filter((m) => m.status === 'active').map((m) => m.display_name)
  const invited = others.filter((m) => m.status === 'invited').length
  const base = active.length > 0 ? `Shared with ${joinNames(active)}` : 'Nobody else has joined yet'
  return invited > 0 ? `${base}, ${invited} invited` : base
}

/** The space's name, wrapping anywhere so a long one never pushes the actions off the row, and my role. */
function SpaceTitle({ space }: { space: HubSpace }) {
  return (
    <span className="flex flex-wrap items-center gap-x-2 gap-y-1">
      <span className="min-w-0 wrap-anywhere">{space.name}</span>
      <Badge>{roleLabel(space.role)}</Badge>
    </span>
  )
}

/** Invitations to spaces someone else made: join or decline, one row each. */
function Invitations({ me }: { me: Me }) {
  const qc = useQueryClient()
  const headingId = useId()
  const answer = useAction(async (fn: () => Promise<unknown>) => {
    await fn()
    await refreshMe(qc)
  })
  const invites = me.space_invites ?? []
  if (invites.length === 0) return null
  return (
    <div className="flex flex-col gap-1">
      <h3 id={headingId} className="text-body font-semibold text-fg">
        Invitations
      </h3>
      <Rows aria-labelledby={headingId}>
        {invites.map((inv) => (
          <Row
            key={inv.space_id}
            title={<span className="wrap-anywhere">{inv.name}</span>}
            description={`Invited by ${inv.invited_by}`}
            action={
              <>
                <Button
                  variant="secondary"
                  size="sm"
                  disabled={answer.pending}
                  aria-label={`Join ${inv.name}`}
                  onClick={() => void answer.run(() => calls.acceptSpace(inv.space_id))}
                >
                  Join
                </Button>
                <Button
                  variant="ghost"
                  size="sm"
                  disabled={answer.pending}
                  aria-label={`Decline ${inv.name}`}
                  onClick={() => void answer.run(() => calls.declineSpace(inv.space_id))}
                >
                  Decline
                </Button>
              </>
            }
          />
        ))}
      </Rows>
      {answer.error != null ? <Notice tone="out">{failMessage(answer.error)}</Notice> : null}
    </div>
  )
}

// A closed dialog keeps its space until the next one opens, so a confirm's title still names it while
// it fades out. `gone` marks a space that left the list with it, so focus needs a new home.
type Open = { kind: 'members' | 'rename' | 'delete' | 'leave'; space: HubSpace; closed?: boolean; gone?: boolean } | null

/**
 * "Shared spaces": invitations first (they wait for the person), then each space as a row with
 * "Members" and a menu of the rarer actions. Every destructive one asks first, in a dialog that names
 * the space.
 */
export function SpacesSection({ me }: { me: Me }) {
  const [creating, setCreating] = useState(false)
  const [open, setOpen] = useState<Open>(null)
  const shared = (me.spaces ?? []).filter((s) => s.kind === 'shared')
  const hasInvites = (me.space_invites ?? []).length > 0
  const listId = useId()
  const newRef = useRef<HTMLButtonElement | null>(null)
  const close = (gone = false) => setOpen((was) => was && { ...was, closed: true, gone })
  const showing = (kind: NonNullable<Open>['kind']) => open?.kind === kind && !open.closed
  // The row a dialog came from is gone (deleted, left): focus goes to the section's own button rather
  // than to the top of the page.
  useEffect(() => {
    if (open?.closed && open.gone) newRef.current?.focus()
  }, [open])

  return (
    <SheetSection
      title="Shared spaces"
      aside="Use a module together with others"
      action={
        <Button ref={newRef} variant="secondary" size="sm" icon="plus" onClick={() => setCreating(true)}>
          New shared space
        </Button>
      }
    >
      <div className="flex flex-col gap-5">
        <Invitations me={me} />
        <div className="flex flex-col gap-1">
          {hasInvites ? (
            <h3 id={listId} className="text-body font-semibold text-fg">
              Your spaces
            </h3>
          ) : null}
          {shared.length === 0 ? (
            <EmptyState title="No shared spaces yet" body="Everything you keep is private. Spaces you share, such as one budget for the home, show here." />
          ) : (
            <Rows {...(hasInvites ? { 'aria-labelledby': listId } : { 'aria-label': 'Your shared spaces' })}>
              {shared.map((space) => (
                <Row
                  key={space.id}
                  data-testid="shared-space"
                  title={<SpaceTitle space={space} />}
                  description={sharedLine(space, me.id)}
                  action={
                    <>
                      <Button variant="secondary" size="sm" aria-label={`Members of ${space.name}`} onClick={() => setOpen({ kind: 'members', space })}>
                        Members
                      </Button>
                      <Menu trigger={<IconButton icon="ellipsis" size="sm" label={`More for ${space.name}`} />}>
                        {space.role === 'manager' ? (
                          <>
                            {/* The ellipsis says a dialog asks for more (the new name) before anything changes. */}
                            <MenuItem icon="pencil" onSelect={() => setOpen({ kind: 'rename', space })}>
                              Rename…
                            </MenuItem>
                            <MenuItem icon="trash" onSelect={() => setOpen({ kind: 'delete', space })}>
                              Delete
                            </MenuItem>
                          </>
                        ) : (
                          <MenuItem icon="log-out" onSelect={() => setOpen({ kind: 'leave', space })}>
                            Leave
                          </MenuItem>
                        )}
                      </Menu>
                    </>
                  }
                />
              ))}
            </Rows>
          )}
        </div>
      </div>

      <NewSpaceDialog me={me} open={creating} onOpenChange={setCreating} />
      {open && showing('members') ? <MembersDialog me={me} space={shared.find((s) => s.id === open.space.id) ?? open.space} onClose={close} /> : null}
      {open && showing('rename') ? <RenameDialog space={open.space} onClose={close} /> : null}
      <DeleteSpaceConfirm space={open?.kind === 'delete' ? open.space : null} open={showing('delete')} onClose={close} />
      <LeaveSpaceConfirm me={me} space={open?.kind === 'leave' ? open.space : null} open={showing('leave')} onClose={close} />
    </SheetSection>
  )
}
