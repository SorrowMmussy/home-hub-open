import {
  Badge,
  Button,
  Checkbox,
  Dialog,
  DialogActions,
  DialogContent,
  Field,
  Input,
  Notice,
  Row,
  Rows,
  Select,
  Skeleton,
  type HubSpace,
  type HubSpaceMember,
} from '@homehub/sdk'
import { useQueryClient } from '@tanstack/react-query'
import { useId, useRef, useState, type FormEvent } from 'react'
import { refreshMe, type Me } from '../../auth'
import { roleLabel } from '../../family/actions'
import { calls, isStatus, useAction, usePeople } from '../../family/api'
import { ConfirmDialog } from '../../family/ui'
import { failMessage } from './fail'

const ROLE_OPTIONS = [
  { value: 'editor', label: 'Can change' },
  { value: 'viewer', label: 'Can look' },
]
const MANAGER_ROLE_OPTIONS = [{ value: 'manager', label: 'Manager' }, ...ROLE_OPTIONS]
const INVITE_NOTE = 'They get an invitation and see nothing until they join.'

/** "you manage", "you can change", "you can look". */
function myRole(space: HubSpace): string {
  if (space.role === 'manager') return 'you manage'
  return space.role === 'editor' ? 'you can change' : 'you can look'
}

/** A call that changes a space, then a fresh `me`, so every list and switcher shows the change. */
function useSpaceAction() {
  const qc = useQueryClient()
  return useAction(async (fn: () => Promise<unknown>) => {
    await fn()
    await refreshMe(qc)
  })
}

/* ---------------------------------------------------------------- new space */

export function NewSpaceDialog({ me, open, onOpenChange }: { me: Me; open: boolean; onOpenChange: (open: boolean) => void }) {
  const qc = useQueryClient()
  const people = usePeople(open)
  const [name, setName] = useState('')
  const [picked, setPicked] = useState<Set<number>>(new Set())
  const [checked, setChecked] = useState(false)
  const create = useAction(calls.createSpace)
  const others = (people.data ?? []).filter((p) => p.id !== me.id && p.is_active)
  const legendId = useId()
  const nameRef = useRef<HTMLInputElement | null>(null)

  async function onSubmit(event: FormEvent) {
    event.preventDefault()
    setChecked(true)
    if (create.pending) return
    // A refused press takes the person to the field with the error.
    if (!name.trim()) {
      nameRef.current?.focus()
      return
    }
    const result = await create.run(name.trim(), [...picked])
    if (result.ok) {
      await refreshMe(qc)
      setName('')
      setPicked(new Set())
      setChecked(false)
      onOpenChange(false)
    }
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent title="New shared space">
        <form onSubmit={onSubmit} noValidate className="flex flex-col gap-5">
          <Field
            label="Name"
            error={checked && !name.trim() ? 'Give the space a name.' : isStatus(create.error, 422) ? 'Use a shorter name, no special characters.' : null}
          >
            <Input ref={nameRef} value={name} maxLength={64} placeholder="Home" onChange={(e) => setName(e.target.value)} />
          </Field>
          <fieldset aria-describedby={`${legendId}-note`} className="flex min-w-0 flex-col gap-1.5">
            <legend className="mb-1.5 text-meta font-medium text-fg">Share with</legend>
            {people.isPending ? (
              <div className="flex flex-col gap-2">
                <Skeleton className="h-6 w-40" />
                <Skeleton className="h-6 w-32" />
              </div>
            ) : others.length === 0 ? (
              <p className="text-body text-fg-2">Nobody else is in the Hub yet. You can add people later.</p>
            ) : (
              others.map((p) => (
                <Checkbox
                  key={p.id}
                  label={p.display_name || p.username}
                  checked={picked.has(p.id)}
                  onChange={(e) => {
                    const next = new Set(picked)
                    if (e.target.checked) next.add(p.id)
                    else next.delete(p.id)
                    setPicked(next)
                  }}
                />
              ))
            )}
            <p id={`${legendId}-note`} className="mt-0.5 text-meta text-fg-3">
              {INVITE_NOTE}
            </p>
          </fieldset>
          {create.error != null && !isStatus(create.error, 422) ? <Notice tone="out">{failMessage(create.error)}</Notice> : null}
          <DialogActions className="mt-1">
            <Button variant="secondary" onClick={() => onOpenChange(false)}>
              Cancel
            </Button>
            <Button type="submit" variant="primary" loading={create.pending}>
              Create
            </Button>
          </DialogActions>
        </form>
      </DialogContent>
    </Dialog>
  )
}

/* ---------------------------------------------------------------- rename */

export function RenameDialog({ space, onClose }: { space: HubSpace; onClose: () => void }) {
  const qc = useQueryClient()
  const [name, setName] = useState(space.name)
  const [checked, setChecked] = useState(false)
  const nameRef = useRef<HTMLInputElement | null>(null)
  const rename = useAction(calls.renameSpace)

  async function onSubmit(event: FormEvent) {
    event.preventDefault()
    setChecked(true)
    if (rename.pending) return
    // Save stays pressable; an empty name says why at the field, as in "New shared space".
    if (!name.trim()) {
      nameRef.current?.focus()
      return
    }
    const result = await rename.run(space.id, name.trim())
    if (result.ok || isStatus(result.error, 404)) {
      await refreshMe(qc)
      if (result.ok) onClose()
    }
  }

  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent title={`Rename ${space.name}`}>
        <form onSubmit={onSubmit} noValidate className="flex flex-col gap-5">
          <Field
            label="Name"
            error={checked && !name.trim() ? 'Give the space a name.' : isStatus(rename.error, 422) ? 'Use a shorter name, no special characters.' : null}
          >
            <Input ref={nameRef} value={name} maxLength={64} onChange={(e) => setName(e.target.value)} />
          </Field>
          {rename.error != null && !isStatus(rename.error, 422) ? <Notice tone="out">{failMessage(rename.error)}</Notice> : null}
          <DialogActions className="mt-1">
            <Button variant="secondary" onClick={() => onClose()}>
              Cancel
            </Button>
            <Button type="submit" variant="primary" loading={rename.pending}>
              Save
            </Button>
          </DialogActions>
        </form>
      </DialogContent>
    </Dialog>
  )
}

/* ---------------------------------------------------------------- confirms */

/** Delete a space for everyone. The button that opens it is never red; only the confirm is. */
export function DeleteSpaceConfirm({ space, open, onClose }: { space: HubSpace | null; open: boolean; onClose: (gone?: boolean) => void }) {
  const remove = useSpaceAction()
  return (
    <ConfirmDialog
      open={open && space !== null}
      onOpenChange={(next) => {
        if (next) return
        remove.reset()
        onClose()
      }}
      title={`Delete ${space?.name ?? ''}?`}
      body="Everyone loses this space now. Its data is kept for 30 days."
      confirm="Delete space"
      pending={remove.pending}
      error={remove.error ? failMessage(remove.error) : null}
      onConfirm={async () => {
        if (!space) return
        const result = await remove.run(() => calls.deleteSpace(space.id))
        if (result.ok) onClose(true)
      }}
    />
  )
}

/** Leave a space someone else manages. */
export function LeaveSpaceConfirm({
  me,
  space,
  open,
  onClose,
  onLeft,
}: {
  me: Me
  space: HubSpace | null
  open: boolean
  onClose: (gone?: boolean) => void
  onLeft?: () => void
}) {
  const leave = useSpaceAction()
  return (
    <ConfirmDialog
      open={open && space !== null}
      onOpenChange={(next) => {
        if (next) return
        leave.reset()
        onClose()
      }}
      title={`Leave ${space?.name ?? ''}?`}
      body="You lose access at once. What you added stays with the space."
      confirm="Leave"
      pending={leave.pending}
      error={leave.error ? failMessage(leave.error) : null}
      onConfirm={async () => {
        if (!space) return
        const result = await leave.run(() => calls.removeMember(space.id, me.id))
        if (result.ok) {
          onClose(true)
          onLeft?.()
        }
      }}
    />
  )
}

/* ---------------------------------------------------------------- members */

/** The person's name, with "(you)" quiet after one's own, and "Invited" while they have not joined. */
function MemberName({ member, self }: { member: HubSpaceMember; self: boolean }) {
  return (
    <span className="flex flex-wrap items-center gap-x-2 gap-y-1">
      <span className="min-w-0 wrap-anywhere">
        {member.display_name}
        {self ? <span className="font-normal text-fg-3"> (you)</span> : null}
      </span>
      {member.status === 'invited' ? <Badge state="waiting">Invited</Badge> : null}
    </span>
  )
}

export function MembersDialog({ me, space, onClose }: { me: Me; space: HubSpace; onClose: (gone?: boolean) => void }) {
  const manager = space.role === 'manager'
  const people = usePeople(manager)
  const action = useSpaceAction()
  const [adding, setAdding] = useState('')
  const [addRole, setAddRole] = useState('editor')
  const [leaving, setLeaving] = useState(false)
  // The person stays after the confirm closes, so its title still names them while it fades out.
  const [removing, setRemoving] = useState<{ member: HubSpaceMember; open: boolean } | null>(null)
  const inSpace = new Set(space.members.map((m) => m.user_id))
  const candidates = (people.data ?? []).filter((p) => p.is_active && !inSpace.has(p.id))
  const addId = useId()

  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent
        title={`Members of ${space.name}`}
        description={manager ? 'You manage this space.' : `You ${myRole(space).replace('you ', '')} here.`}
      >
        <Rows aria-label="Members">
          {space.members.map((m) => {
            const self = m.user_id === me.id
            return (
              <Row
                key={m.user_id}
                title={<MemberName member={m} self={self} />}
                action={
                  manager && !self ? (
                    <>
                      <Select
                        aria-label={`Role of ${m.display_name}`}
                        value={m.role}
                        options={MANAGER_ROLE_OPTIONS}
                        onValueChange={(role) => void action.run(() => calls.setMemberRole(space.id, m.user_id, role))}
                        className="w-36"
                        disabled={action.pending}
                      />
                      <Button variant="ghost" size="sm" aria-label={`Remove ${m.display_name}`} disabled={action.pending} onClick={() => setRemoving({ member: m, open: true })}>
                        Remove
                      </Button>
                    </>
                  ) : (
                    <Badge>{roleLabel(m.role)}</Badge>
                  )
                }
              />
            )
          })}
        </Rows>

        {manager ? (
          <section aria-labelledby={addId} className="mt-4 flex flex-col gap-4 border-t border-line pt-4">
            <h3 id={addId} className="text-body font-semibold text-fg">
              Add someone from the household
            </h3>
            {candidates.length === 0 ? (
              people.isPending ? (
                <Skeleton className="h-9 w-full" />
              ) : (
                <p className="text-body text-fg-2">Everyone in the household is in this space already.</p>
              )
            ) : (
              <>
                <div className="flex flex-col gap-1.5">
                  <div className="grid grid-cols-1 gap-3 md:grid-cols-[minmax(0,1fr)_9rem]">
                    <Field label="Person">
                      <Select
                        placeholder="Pick a person"
                        value={adding || undefined}
                        onValueChange={setAdding}
                        options={candidates.map((p) => ({ value: String(p.id), label: p.display_name || p.username }))}
                      />
                    </Field>
                    <Field label="Role">
                      <Select value={addRole} onValueChange={setAddRole} options={ROLE_OPTIONS} />
                    </Field>
                  </div>
                  <p className="text-meta text-fg-3">{INVITE_NOTE}</p>
                </div>
                <div>
                  <Button
                    variant="primary"
                    icon="plus"
                    disabled={!adding || action.pending}
                    onClick={async () => {
                      const result = await action.run(() => calls.addMember(space.id, Number(adding), addRole))
                      if (result.ok) setAdding('')
                    }}
                  >
                    Invite
                  </Button>
                </div>
              </>
            )}
          </section>
        ) : null}

        {action.error != null && !removing?.open ? (
          <Notice tone="out" className="mt-4">
            {failMessage(action.error)}
          </Notice>
        ) : null}

        <DialogActions
          back={
            manager ? undefined : (
              // `block`: full width when the actions stack on a phone, as wide as its label beside Done.
              <Button variant="secondary" block onClick={() => setLeaving(true)}>
                Leave
              </Button>
            )
          }
        >
          <Button variant="secondary" onClick={() => onClose()}>
            Done
          </Button>
        </DialogActions>

        <ConfirmDialog
          open={removing?.open ?? false}
          onOpenChange={(open) => !open && removing && setRemoving({ ...removing, open: false })}
          title={`Remove ${removing?.member.display_name ?? ''} from ${space.name}?`}
          body={
            removing?.member.status === 'invited'
              ? 'The invitation is taken back. You can invite them again later.'
              : 'They lose access at once. What they added stays with the space.'
          }
          confirm="Remove"
          pending={action.pending}
          error={action.error ? failMessage(action.error) : null}
          onConfirm={async () => {
            if (!removing) return
            const result = await action.run(() => calls.removeMember(space.id, removing.member.user_id))
            if (result.ok) setRemoving({ ...removing, open: false })
          }}
        />
        <LeaveSpaceConfirm me={me} space={space} open={leaving} onClose={() => setLeaving(false)} onLeft={() => onClose(true)} />
      </DialogContent>
    </Dialog>
  )
}
