import { Badge, EmptyState, ErrorState, IconButton, Menu, MenuItem, MenuSeparator, Notice, SheetSection, Skeleton, Spinner, Switch, cn, toast } from '@homehub/sdk'
import { useQueryClient } from '@tanstack/react-query'
import { useRef, useState } from 'react'
import { nameOf, refreshMe } from '../../auth'
import { roleLabel } from '../../family/actions'
import {
  auditKey,
  calls,
  householdModulesKey,
  invitesKey,
  peopleKey,
  useAction,
  useHouseholdModules,
  usePeople,
  type HouseholdModule,
  type MadeLink,
  type Person,
} from '../../family/api'
import { ConfirmDialog, LinkReveal } from '../../family/ui'
import { failMessage, moduleName } from './common'

const ACCESS_HELP_ID = 'household-access-help'

/**
 * What one person may open: a switch per module that can be granted. A switch, not a checkbox, because
 * each one saves at once. It shows at once and is undone if the server says no.
 */
function ModuleAccess({ person, modules, names }: { person: Person; modules: HouseholdModule[]; names: Record<string, string> }) {
  const qc = useQueryClient()
  const save = useAction(calls.setModules)
  const grantable = modules.filter((m) => m.access === 'grant' && m.grantable)
  if (grantable.length === 0) return null
  const held = grantable.filter((m) => m.granted_to.includes(person.id)).map((m) => m.name)
  const who = nameOf(person)

  async function toggle(name: string, on: boolean) {
    const next = on ? [...held, name] : held.filter((n) => n !== name)
    const previous = qc.getQueryData<HouseholdModule[]>(householdModulesKey)
    // Shows at once; undone if the server says no.
    qc.setQueryData<HouseholdModule[]>(householdModulesKey, (list) =>
      list?.map((m) =>
        m.name !== name
          ? m
          : { ...m, granted_to: on ? [...m.granted_to, person.id] : m.granted_to.filter((id) => id !== person.id) },
      ),
    )
    const result = await save.run(person.id, next)
    if (!result.ok && previous) qc.setQueryData(householdModulesKey, previous)
    // The switch already moved; the toast says it is saved, in the words of what changed.
    if (result.ok) toast(on ? `${who} can open ${moduleName(name, names)}` : `${who} can no longer open ${moduleName(name, names)}`)
    void qc.invalidateQueries({ queryKey: householdModulesKey })
    void refreshMe(qc)
  }

  return (
    // Named for the person, so a screen reader hears whose access each switch is; the rule for all of
    // them is the section's help line.
    <fieldset aria-label={`${who} can open`} aria-describedby={ACCESS_HELP_ID} className="mt-1 min-w-0">
      <legend aria-hidden="true" className="mb-1.5 text-meta font-medium text-fg-2">
        Can open
      </legend>
      <div className="grid grid-cols-2 gap-x-4 gap-y-2 sm:grid-cols-3 touch:gap-y-0">
        {grantable.map((m) => (
          <Switch
            key={m.name}
            label={moduleName(m.name, names)}
            checked={held.includes(m.name)}
            onChange={(e) => void toggle(m.name, e.target.checked)}
          />
        ))}
      </div>
      {save.error != null ? (
        <Notice tone="out" className="mt-3">
          Access for {who} could not be saved, so it was undone.
        </Notice>
      ) : null}
    </fieldset>
  )
}

/** One person: name, role and status on the first line, what they may open, and their actions in a menu. */
function PersonGroup({ person, modules, names }: { person: Person; modules: HouseholdModule[]; names: Record<string, string> }) {
  const qc = useQueryClient()
  const [link, setLink] = useState<MadeLink | null>(null)
  const [confirming, setConfirming] = useState(false)
  const makeLink = useAction(calls.resetLink)
  const update = useAction(async (active: boolean) => {
    await calls.updatePerson(person.id, { is_active: active })
    await qc.invalidateQueries({ queryKey: peopleKey })
    void qc.invalidateQueries({ queryKey: auditKey })
  })
  const who = nameOf(person)
  const groupRef = useRef<HTMLLIElement | null>(null)
  const adult = person.role !== 'owner'
  const off = !person.is_active

  async function resetLink() {
    if (makeLink.pending) return
    const result = await makeLink.run(person.id)
    if (result.ok) {
      setLink(result.data)
      void qc.invalidateQueries({ queryKey: invitesKey })
    }
  }

  return (
    <li ref={groupRef} className="py-4 first:pt-0 last:pb-0" data-testid="household-person">
      <div className="flex items-start gap-3">
        <div className="min-w-0 flex-1 py-1.5 touch:py-2.5">
          <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
            {/* A deactivated person reads quieter; the badge says why, so it is not colour alone. It uses the
                menu's word, so the action and its result have one name. */}
            <h3 className={cn('min-w-0 text-body font-semibold break-words', off ? 'text-fg-2' : 'text-fg')}>{who}</h3>
            <Badge>{roleLabel(person.role)}</Badge>
            {off ? <Badge icon="ban">Deactivated</Badge> : <Badge>Active</Badge>}
          </div>
          {person.username !== who ? <p className="mt-0.5 text-meta text-fg-3">Signs in as {person.username}</p> : null}
        </div>
        {adult ? (
          <Menu trigger={<IconButton icon="ellipsis" label={`Actions for ${who}`} />}>
            <MenuItem icon="link" disabled={off} reason={off ? 'Activate them first' : undefined} onSelect={() => void resetLink()}>
              Send a reset link
            </MenuItem>
            <MenuSeparator />
            {off ? (
              <MenuItem icon="lock-open" onSelect={() => void update.run(true)}>
                Activate
              </MenuItem>
            ) : (
              <MenuItem icon="ban" onSelect={() => setConfirming(true)}>
                Deactivate
              </MenuItem>
            )}
          </Menu>
        ) : null}
      </div>

      {adult && !off ? <ModuleAccess person={person} modules={modules} names={names} /> : null}
      {!adult ? <p className="mt-1 text-meta text-fg-2">Can open everything.</p> : null}

      {makeLink.pending || (update.pending && !confirming) ? (
        <p role="status" className="mt-3 flex items-center gap-2 text-meta text-fg-2">
          <Spinner size={16} />
          {makeLink.pending ? `Making a reset link for ${who}` : `Activating ${who}`}
        </p>
      ) : null}
      {makeLink.error != null ? (
        <Notice tone="out" className="mt-3">
          {failMessage(makeLink.error)}
        </Notice>
      ) : null}
      {update.error != null && !confirming ? (
        <Notice tone="out" className="mt-3">
          {failMessage(update.error)}
        </Notice>
      ) : null}
      {link ? (
        <div className="mt-3">
          <LinkReveal
            link={link}
            label={`Password reset link for ${who}`}
            onClose={() => {
              // Back to the menu the link was asked from; Done goes away with the box.
              groupRef.current?.querySelector<HTMLElement>('button[aria-haspopup="menu"]')?.focus()
              setLink(null)
            }}
          />
        </div>
      ) : null}
      <ConfirmDialog
        open={confirming}
        onOpenChange={setConfirming}
        title={`Deactivate ${who}?`}
        body={`${who} cannot sign in. Nothing is deleted.`}
        confirm="Deactivate"
        pending={update.pending}
        error={update.error ? failMessage(update.error) : null}
        onConfirm={async () => {
          const result = await update.run(false)
          if (result.ok) {
            setConfirming(false)
            setLink(null)
          }
        }}
      />
    </li>
  )
}

/** The people of the Hub, one row group each. */
export function PeopleSection({ names }: { names: Record<string, string> }) {
  const people = usePeople()
  const modules = useHouseholdModules()
  return (
    <SheetSection
      title="People"
      // Each person's switches are described by this line, so it is said once and still heard at every group.
      description={<span id={ACCESS_HELP_ID}>A switch gives full access: they can change things there too. Nobody's data is shown here.</span>}
    >
      {people.isPending || modules.isPending ? (
        <div role="status" aria-label="Loading people">
          <PeopleSkeleton />
        </div>
      ) : people.isError || modules.isError ? (
        <ErrorState
          title="Couldn't load the people"
          onRetry={() => {
            void people.refetch()
            void modules.refetch()
          }}
        />
      ) : people.data.length === 0 ? (
        <EmptyState title="Nobody here yet" body="People show here once they join with an invite link." />
      ) : (
        <ul className="flex flex-col divide-y divide-line">
          {people.data.map((p) => (
            <PersonGroup key={p.id} person={p} modules={modules.data} names={names} />
          ))}
        </ul>
      )}
    </SheetSection>
  )
}

/** Two people in the shape that is coming: a name line, then a few switches. */
function PeopleSkeleton() {
  return (
    <div aria-hidden="true" className="flex flex-col divide-y divide-line">
      {[0, 1].map((i) => (
        <div key={i} className="flex flex-col gap-3 py-4 first:pt-0 last:pb-0">
          <div className="flex items-center gap-2 py-1.5">
            <Skeleton className="h-5 w-28" />
            <Skeleton className="h-5 w-14" />
            <Skeleton className="h-5 w-14" />
          </div>
          <div className="grid grid-cols-2 gap-x-4 gap-y-2 sm:grid-cols-3">
            {[0, 1, 2].map((j) => (
              <Skeleton key={j} className="h-5 w-24" />
            ))}
          </div>
        </div>
      ))}
    </div>
  )
}
