// Profile › Telegram group:
// link my Telegram, approve people, see that the bot runs. Names, status and dates only: the sheet
// never shows a member's weight, kcal, lifts, journal or photos, and the API sends none.
import {
  Badge,
  Button,
  Count,
  Dialog,
  DialogActions,
  DialogClose,
  DialogContent,
  EmptyState,
  ErrorState,
  IconButton,
  MetaList,
  Money,
  Notice,
  Row,
  Rows,
  Section,
  Sheet,
  SheetSection,
  Skeleton,
  Switch,
  TextLink,
  formatAgo,
  formatTime,
  useIsDesktop,
  userStorage,
} from '@homehub/sdk'
import { useQueryClient } from '@tanstack/react-query'
import { useCallback, useEffect, useLayoutEffect, useRef, useState, type ReactNode } from 'react'
import { focusDialogStart, focusQuietly, useNow } from './blocks'
import { REFRESH, refresh, useChatPrefs, useEmailDecision, useGroup, useGroupMe, useLinkCode, useMemberAction, type EmailDecision, type MemberAction } from './hooks'
import type { EmailRequest, GroupChat, GroupMember, GroupOut, LinkCode } from './types'
import { plural } from './units'
import { TZ, dayMonth, todayIso } from './weeks'

/* ------------------------------------------------------------------ heights */

export type Family = 'short' | 'owner'

type Layout = 'phone' | 'wide'

/**
 * What this device showed this person last: the family, and the owner panel's measured
 * height per layout, so the next first load draws its skeleton at that height (`userStorage('fitness')`).
 * Nothing else reserves height: the three short states share one shape, and the owner panel holds
 * its measured height through approve, decline and remove until the next load.
 */
export const FAMILY_KEY = 'group-card'
const memory = userStorage('fitness')
type Memory = { family: Family } & Partial<Record<Layout, number>>

export function readMemory(): Memory {
  try {
    const m = JSON.parse(memory.get(FAMILY_KEY) ?? 'null') as Record<string, unknown> | null
    if (m?.family !== 'owner') return { family: 'short' }
    const px = (v: unknown) => (typeof v === 'number' && v > 0 && v < 10_000 ? Math.round(v) : undefined)
    return { family: 'owner', phone: px(m.phone), wide: px(m.wide) }
  } catch {
    return { family: 'short' }
  }
}

function remember(m: Memory) {
  // Private mode or no session: nothing is kept, the skeleton is the short one next time.
  if (m.family === 'owner') memory.set(FAMILY_KEY, JSON.stringify(m))
  else memory.remove(FAMILY_KEY)
}

/* -------------------------------------------------------------------- times */

/** The API's datetimes are naive UTC ("2026-11-30T07:29:48"). */
export function utcMs(s: string): number {
  return Date.parse(/(?:[zZ]|[+-]\d\d:?\d\d)$/.test(s) ? s : `${s}Z`)
}

/** The Vilnius calendar date of a datetime. */
function localDate(ms: number): string {
  return todayIso(new Date(ms))
}

/** "14:02" today, "28 Nov, 14:02" on another day (Vilnius). */
function when(ms: number, now: number): string {
  const time = formatTime(ms, { timeZone: TZ })
  return localDate(ms) === localDate(now) ? time : `${dayMonth(localDate(ms))}, ${time}`
}

function dateOf(s: string | null): string | null {
  return s ? dayMonth(localDate(utcMs(s))) : null
}

/* --------------------------------------------------------------------- card */

/** The last part of Profile: its own section and sheet, after the profile sheet. */
export function GroupCard() {
  const layout: Layout = useIsDesktop() ? 'wide' : 'phone'
  const me = useGroupMe()
  const m = me.data
  const owner = !!m && m.bot_username !== null && m.linked && m.role === 'owner'
  const overview = useGroup(owner)
  // The role changed between the two calls: this user is not the owner (any more).
  const notOwner = overview.error?.status === 403
  const panel = owner && !notOwner
  const [memory] = useState(readMemory)
  const family: Family = m ? (panel ? 'owner' : 'short') : memory.family
  useEffect(() => {
    if (!m) return
    const last = readMemory()
    remember(!panel ? { family: 'short' } : last.family === 'owner' ? last : { family: 'owner' })
  }, [m, panel])
  // The owner panel's last height on this device: the skeleton takes it, so a big group does not jump.
  const loading = !m || (owner && !overview.data && !overview.isError)
  const reserve = loading && family === 'owner' ? memory[layout] : undefined
  const measured = useCallback(
    (px: number) => {
      const last = readMemory()
      remember({ ...(last.family === 'owner' ? last : {}), family: 'owner', [layout]: px })
    },
    [layout],
  )
  // "Check again" is a new load: the held height is measured again once it is in.
  const [loads, setLoads] = useState(0)
  const check = () => void overview.refetch().then(() => setLoads((n) => n + 1))

  const bot = m?.bot_username ?? ''
  let body: ReactNode
  if (!m) body = me.isError ? <LoadFailed onRetry={() => void me.refetch()} /> : <GroupSkeleton family={family} />
  else if (m.bot_username === null) body = <ShortState text="The Telegram bot is not switched on yet." />
  else if (!m.linked) body = <ShortState text={`Link your Telegram to use @${bot}.`} action={<LinkDialog bot={bot} />} />
  else if (m.role !== 'owner' || notOwner) body = <ShortState text={`Your Telegram is linked: talk to @${bot} in Telegram.`} />
  else if (overview.data) body = <OwnerPanel g={overview.data} checkedAt={overview.dataUpdatedAt} checking={overview.isFetching} onCheck={check} onMeasured={measured} loads={loads} />
  else if (overview.isError) body = <LoadFailed onRetry={() => void overview.refetch()} />
  else body = <GroupSkeleton family="owner" />
  const name = owner && overview.data?.bot.username ? `@${overview.data.bot.username}` : undefined
  return (
    <div data-testid="card-group" data-block="" className="pt-4" style={reserve ? { minHeight: reserve } : undefined}>
      <Section title="Telegram group" aside={name}>
        {body}
      </Section>
    </div>
  )
}

function LoadFailed({ onRetry }: { onRetry: () => void }) {
  return (
    <Sheet>
      <SheetSection>
        <ErrorState title="Couldn't load the Telegram group." onRetry={onRetry} />
      </SheetSection>
    </Sheet>
  )
}

/**
 * The three short states: one sentence and an action row one control high, kept even when it is
 * empty, so all three have one height. On a phone the longest sentence takes two lines, so
 * the sentence has room for two there.
 */
function ShortState({ text, action }: { text: string; action?: ReactNode }) {
  return (
    <Sheet>
      <SheetSection>
        <EmptyState
          data-testid="group-state"
          title={<span className="block max-md:min-h-11">{text}</span>}
          action={
            <div className="flex min-h-11 items-center" data-action-row="">
              {action}
            </div>
          }
        />
      </SheetSection>
    </Sheet>
  )
}

/** A first load in the shape of what this device showed last: a short state or the owner panel. */
function GroupSkeleton({ family }: { family: Family }) {
  if (family === 'short')
    return (
      <Sheet>
        <SheetSection>
          <div className="flex flex-col gap-1" data-family="short" aria-busy="true" aria-label="Loading the Telegram group">
            <div className="max-md:min-h-11">
              <Skeleton className="h-5.5 w-3/5" />
            </div>
            <div className="mt-3 flex min-h-11 items-center">
              <Skeleton className="h-9 w-36" />
            </div>
          </div>
        </SheetSection>
      </Sheet>
    )
  return (
    <Sheet>
      <SheetSection>
        <div className="flex min-h-11 items-center gap-2" data-family="owner" aria-busy="true" aria-label="Loading the Telegram group">
          <Skeleton className="h-5.5 w-24" />
          <Skeleton className="h-4 w-28" />
        </div>
      </SheetSection>
      <SheetSection>
        <Skeleton className="mb-3.5 h-5 w-24" />
        <div className="flex flex-col" data-skeleton="">
          {[0, 1, 2, 3].map((i) => (
            <div key={i} className="flex min-h-14 items-center gap-3 border-line not-first:border-t">
              <div className="flex min-w-0 flex-1 flex-col gap-2">
                <Skeleton className={i % 2 ? 'h-4 w-1/3' : 'h-4 w-1/4'} />
                <Skeleton className="h-3 w-2/5" />
              </div>
              <Skeleton className="h-5.5 w-16" />
            </div>
          ))}
        </div>
      </SheetSection>
    </Sheet>
  )
}

/* ------------------------------------------------------------- owner panel */

/** Focus from code: a heading or a row (no control of its own) gets `tabindex="-1"` first. */
function takeFocus(el: HTMLElement) {
  if (!el.matches('button, a[href], input, select, textarea, [tabindex]')) el.tabIndex = -1
  focusQuietly(el)
}

const MEMBER_ROWS = 7

function displayName(m: GroupMember): string {
  return m.name ?? (m.username ? `@${m.username}` : m.hub ? 'Hub user' : `Member ${m.id}`)
}

/** Name and @username: the name keeps its room, the username gives way. */
function NameLine({ m, you }: { m: GroupMember; you?: boolean }) {
  return (
    <span className="flex min-w-0 items-baseline gap-2">
      <span className="truncate" data-name="">
        {displayName(m)}
        {you && <span className="font-normal text-fg-2"> (you)</span>}
      </span>
      {m.username && m.name && <span className="min-w-0 truncate text-meta font-normal text-fg-3">@{m.username}</span>}
    </span>
  )
}

function OwnerPanel({
  g,
  checkedAt,
  checking,
  onCheck,
  onMeasured,
  loads,
}: {
  g: GroupOut
  checkedAt: number
  checking: boolean
  onCheck: () => void
  onMeasured: (px: number) => void
  /** Counts the loads the person asked for; each one measures the panel again. */
  loads: number
}) {
  const root = useRef<HTMLDivElement>(null)
  const action = useMemberAction()
  const prefs = useChatPrefs()
  const email = useEmailDecision()
  const [all, setAll] = useState(false)
  const failed = action.isError || prefs.isError || email.isError
  // The panel's height as loaded: remembered for the next first load (folded, with no error line)
  // and held, so approve, decline and remove do not move what is below until the next load.
  const failedNow = useRef(failed)
  useLayoutEffect(() => {
    failedNow.current = failed
  })
  useLayoutEffect(() => {
    const card = root.current?.closest<HTMLElement>('[data-block]')
    if (!card) return
    card.style.minHeight = ''
    const px = Math.round(card.getBoundingClientRect().height)
    if (px > 0) {
      card.style.minHeight = `${px}px`
      if (!all && !failedNow.current) onMeasured(px)
    }
    return () => {
      card.style.minHeight = ''
    }
  }, [loads, all, onMeasured])
  const [removing, setRemoving] = useState<GroupMember | null>(null)
  // Where focus goes once the next render has the element (after a move or a rollback).
  const focusNext = useRef<string | null>(null)
  useEffect(() => {
    const selector = focusNext.current
    if (!selector) return
    const el = root.current?.querySelector<HTMLElement>(selector)
    if (el) {
      focusNext.current = null
      takeFocus(el)
    }
  })
  const waiting = g.members.filter((m) => m.status === 'pending')
  const listed = g.members.filter((m) => m.status !== 'pending' && m.status !== 'forgotten').sort((a, b) => Number(b.role === 'owner') - Number(a.role === 'owner'))
  const shown = all ? listed : listed.slice(0, MEMBER_ROWS)
  const membersHeading = '[data-testid="group-members"] [data-section-header] :is(h2, h3, h4)'

  const act = (vars: MemberAction, after: string) => {
    focusNext.current = after
    action.mutate(vars, {
      onError: () => {
        focusNext.current = `[data-action="${vars.action}-${vars.id}"]`
      },
    })
  }
  const requests = g.email_requests ?? []
  // Email requests: the masked address only. After a decision focus goes to the next
  // request's Approve, else to the Members heading; a failed one comes back with focus on it.
  const decideEmail = (r: EmailRequest, verb: EmailDecision['action']) => {
    const i = requests.findIndex((x) => x.member_id === r.member_id)
    const next = requests[i + 1] ?? requests[i - 1]
    focusNext.current = next ? `[data-action="email-approve-${next.member_id}"]` : membersHeading
    email.mutate(
      { id: r.member_id, action: verb, stamp: r.stamp },
      {
        onError: () => {
          focusNext.current = `[data-action="email-${verb}-${r.member_id}"]`
        },
      },
    )
  }
  const decide = (m: GroupMember, verb: 'approve' | 'decline') => {
    const i = waiting.findIndex((x) => x.id === m.id)
    const next = waiting[i + 1] ?? waiting[i - 1]
    act({ id: m.id, action: verb }, next ? `[data-action="approve-${next.id}"]` : membersHeading)
  }

  return (
    <Sheet ref={root} data-testid="group-owner">
      <SheetSection>
        <BotLine g={g} checkedAt={checkedAt} checking={checking} onCheck={onCheck} />
        {failed && (
          <Notice tone="out" className="mt-3">
            Couldn&apos;t save. Changed back.
          </Notice>
        )}
      </SheetSection>

      {waiting.length > 0 && (
        <SheetSection
          data-testid="group-waiting"
          title={
            <span className="inline-flex items-center gap-2">
              Waiting for you <Count value={waiting.length} tone="accent" label={plural(waiting.length, 'person', 'people')} />
            </span>
          }
        >
          <Rows>
            {waiting.map((m) => (
              <Row
                key={m.id}
                data-member={String(m.id)}
                title={<NameLine m={m} />}
                description={<WaitingLine>{`Asked ${dateOf(m.joined_at) ?? 'just now'}`}</WaitingLine>}
                action={
                  <>
                    <Button size="sm" variant="secondary" data-action={`approve-${m.id}`} aria-label={`Approve ${displayName(m)}`} onClick={() => decide(m, 'approve')}>
                      Approve
                    </Button>
                    <Button size="sm" variant="ghost" data-action={`decline-${m.id}`} aria-label={`Decline ${displayName(m)}`} onClick={() => decide(m, 'decline')}>
                      Decline
                    </Button>
                  </>
                }
              />
            ))}
          </Rows>
        </SheetSection>
      )}

      {requests.length > 0 && (
        <SheetSection
          data-testid="group-email"
          title={
            <span className="inline-flex items-center gap-2">
              Email requests <Count value={requests.length} tone="accent" label={plural(requests.length, 'request')} />
            </span>
          }
        >
          <Rows>
            {requests.map((r) => {
              const name = r.name ?? `Member ${r.member_id}`
              return (
                <Row
                  key={r.member_id}
                  data-email={String(r.member_id)}
                  title={<span data-name="">{name}</span>}
                  description={
                    <WaitingLine>
                      <MetaList items={[<span className="tabular-nums">{r.masked}</span>, `Asked ${dateOf(r.asked_at) ?? 'just now'}`]} />
                    </WaitingLine>
                  }
                  action={
                    <>
                      <Button size="sm" variant="secondary" data-action={`email-approve-${r.member_id}`} aria-label={`Approve email for ${name}`} onClick={() => decideEmail(r, 'approve')}>
                        Approve
                      </Button>
                      <Button size="sm" variant="ghost" data-action={`email-decline-${r.member_id}`} aria-label={`Decline email for ${name}`} onClick={() => decideEmail(r, 'decline')}>
                        Decline
                      </Button>
                    </>
                  }
                />
              )
            })}
          </Rows>
        </SheetSection>
      )}

      <SheetSection data-testid="group-members" title="Members">
        <Rows>
          {shown.map((m) => (
            <MemberRow key={m.id} m={m} you={m.id === g.me.member_id} onRemove={() => setRemoving(m)} />
          ))}
        </Rows>
        {listed.length > MEMBER_ROWS && (
          <div className="mt-2">
            <Button size="sm" variant="ghost" aria-expanded={all} onClick={() => setAll(!all)}>
              {all ? 'Show fewer' : `All ${listed.length} members`}
            </Button>
          </div>
        )}
      </SheetSection>

      <SheetSection data-testid="group-chats" title="Chats">
        {g.chats.length === 0 ? (
          <p className="text-body text-fg-2">Add the bot to your group, then send /here there.</p>
        ) : (
          <Rows>
            {g.chats.map((c) => (
              <ChatRow key={c.chat_id} c={c} onChange={(field, value) => prefs.mutate({ chat_id: c.chat_id, field, value })} />
            ))}
          </Rows>
        )}
      </SheetSection>

      <SheetSection>
        <p data-testid="ai-line" className="flex flex-wrap items-center gap-x-2 gap-y-1 text-meta text-fg-2">
          {g.llm.mode === 'off' ? (
            <Badge icon="minus">AI reading: off</Badge>
          ) : (
            <>
              <Badge state="ok">{g.llm.mode === 'coach' ? 'AI reading and coach: on' : 'AI reading: on'}</Badge>
              <span className="tabular-nums">
                <Money amount={g.llm.month_cost_eur} /> of <Money amount={g.llm.cap_eur} whole /> used this month.
              </span>
            </>
          )}
        </p>
      </SheetSection>

      <RemoveDialog
        member={removing}
        onClose={() => setRemoving(null)}
        onConfirm={(m) => {
          setRemoving(null)
          act({ id: m.id, action: 'remove' }, `[data-row="${m.id}"]`)
        }}
      />
    </Sheet>
  )
}

/**
 * "Running" and "checked 12 s ago", or "Not running since 14:02", on one line so its height never
 * changes; "checked" counts from the panel's last load (nothing polls).
 */
function BotLine({ g, checkedAt, checking, onCheck }: { g: GroupOut; checkedAt: number; checking: boolean; onCheck: () => void }) {
  const now = useNow(true, 1000)
  const seen = g.bot.last_seen_at ? utcMs(g.bot.last_seen_at) : null
  return (
    <div className="flex min-h-11 items-center gap-2" data-testid="bot-status">
      <p className="flex min-w-0 flex-1 items-center gap-2 overflow-hidden whitespace-nowrap">
        {g.bot.running ? (
          <>
            <Badge state="ok">Running</Badge>
            <span className="truncate text-meta text-fg-2">checked {formatAgo(checkedAt, { seconds: true, now })}</span>
          </>
        ) : (
          <Badge state="warning" className="min-w-0 truncate">
            {seen === null ? 'Not running yet' : `Not running since ${when(seen, now)}`}
          </Badge>
        )}
      </p>
      {/* Not disabled while it runs: a disabled button would drop the keyboard focus. */}
      <IconButton icon="refresh-cw" label="Check again" aria-busy={checking || undefined} onClick={() => !checking && onCheck()} />
    </div>
  )
}

/**
 * A waiting row's status: the badge leads the line under the name, so the two buttons leave the
 * name its room on a phone. On a phone the date goes under the badge: the row is then never lower
 * than the member row it becomes on approve, whose facts take two lines there.
 */
function WaitingLine({ children }: { children: ReactNode }) {
  return (
    <span className="flex flex-wrap items-center gap-x-2 gap-y-1 max-md:flex-col max-md:items-start">
      <Badge state="waiting">Waiting</Badge>
      {children}
    </span>
  )
}

/** A member's status as a badge: a state where it is one, a plain label with its icon where not. */
function statusBadge(status: GroupMember['status']): ReactNode {
  if (status === 'active') return <Badge state="ok">Active</Badge>
  if (status === 'left') return <Badge icon="minus">Left</Badge>
  if (status === 'removed') return <Badge icon="ban">Removed</Badge>
  if (status === 'pending') return <Badge state="waiting">Waiting</Badge>
  return <Badge icon="minus">{status}</Badge>
}

function MemberRow({ m, you, onRemove }: { m: GroupMember; you: boolean; onRemove: () => void }) {
  const seen = dateOf(m.last_seen_at)
  const today = dayMonth(todayIso())
  const details = [
    m.role === 'owner' ? 'Owner' : null,
    m.joined_at ? `Since ${dateOf(m.joined_at)}` : null,
    // Once someone is out, the deletion date matters more than when they were last seen.
    m.delete_after ? null : m.telegram ? (seen ? `Seen ${seen === today ? 'today' : seen}` : 'Not seen yet') : 'No Telegram',
    m.status === 'active' && !m.has_profile ? 'No setup yet' : null,
    m.delete_after ? `Data goes ${dayMonth(m.delete_after)}` : null,
  ]
  const removable = m.role !== 'owner' && (m.status === 'active' || m.status === 'left')
  return (
    <Row
      data-row={String(m.id)}
      title={<NameLine m={m} you={you} />}
      description={<MetaList items={details} />}
      value={statusBadge(m.status)}
      action={
        removable ? (
          <IconButton icon="x" label={`Remove ${displayName(m)}`} data-action={`remove-${m.id}`} onClick={onRemove} />
        ) : (
          // The badges stay in one column with or without a Remove button.
          <span aria-hidden="true" className="size-9 touch:size-11" />
        )
      }
    />
  )
}

function ChatRow({ c, onChange }: { c: GroupChat; onChange: (field: 'announce_prs' | 'weekly_summary', value: boolean) => void }) {
  const badge = c.allowed ? <Badge state="ok">Answering</Badge> : c.left_at ? <Badge icon="ban">Bot removed</Badge> : <Badge state="waiting">Waiting for /here</Badge>
  return (
    <li className="flex flex-col gap-1 py-2" data-chat={c.chat_id}>
      <div className="flex min-h-9 items-center gap-3">
        <span className="min-w-0 flex-1 truncate font-medium text-fg">{c.title ?? 'Untitled group'}</span>
        {badge}
      </div>
      {c.allowed && (
        <div className="flex flex-col gap-x-8 gap-y-1 md:flex-row">
          <Switch checked={c.announce_prs} label="Announce records" onChange={(e) => onChange('announce_prs', e.target.checked)} />
          <Switch checked={c.weekly_summary} label="Weekly summary" onChange={(e) => onChange('weekly_summary', e.target.checked)} />
        </div>
      )}
    </li>
  )
}

/** Removing a person stays a question: it affects someone else. */
function RemoveDialog({ member, onClose, onConfirm }: { member: GroupMember | null; onClose: () => void; onConfirm: (m: GroupMember) => void }) {
  const open = member !== null
  // The row loses its Remove button: after a remove focus goes to the row itself.
  const target = useRef<string | null>(null)
  const m = member
  const name = m ? displayName(m) : ''
  return (
    <Dialog open={open} onOpenChange={(o) => !o && onClose()}>
      {m && (
        <DialogContent
          size="sm"
          title={`Remove ${name}?`}
          description={m.hub ? `${name} can't use the bot any more. Their Hub data stays.` : `${name} can't use the bot any more. Their data is deleted after 30 days.`}
          onCloseAutoFocus={(e) => {
            const selector = target.current
            target.current = null
            const row = selector ? document.querySelector<HTMLElement>(selector) : null
            if (!row) return
            e.preventDefault()
            takeFocus(row)
          }}
        >
          <DialogActions>
            <DialogClose asChild>
              <Button variant="ghost">Cancel</Button>
            </DialogClose>
            <Button
              variant="danger"
              onClick={() => {
                target.current = `[data-row="${m.id}"]`
                onConfirm(m)
              }}
            >
              Remove
            </Button>
          </DialogActions>
        </DialogContent>
      )}
    </Dialog>
  )
}

/* -------------------------------------------------------------- link dialog */

const CODE_TTL_MS = 10 * 60_000

/** "Link my Telegram": a fresh one-time code each time it opens. */
function LinkDialog({ bot }: { bot: string }) {
  const [open, setOpen] = useState(false)
  const code = useLinkCode()
  const client = useQueryClient()
  const [received, setReceived] = useState(0)
  const { mutate, reset } = code
  const fresh = () => mutate(undefined, { onSuccess: () => setReceived(Date.now()) })
  // 409: this login is linked already (the card was out of date); closing reloads it.
  const conflict = code.error?.status === 409
  return (
    <>
      <Button
        variant="secondary"
        onClick={() => {
          reset()
          setOpen(true)
          fresh()
        }}
      >
        Link my Telegram
      </Button>
      <Dialog
        open={open}
        onOpenChange={(o) => {
          setOpen(o)
          if (!o) void refresh(client, REFRESH.link)
        }}
      >
        {open && (
          // The code arrives after opening: focus starts on the dialog, not on a button below it.
          <DialogContent size="sm" title="Link my Telegram" onOpenAutoFocus={(e) => focusDialogStart(e)}>
            <div className="flex flex-col gap-3" aria-busy={code.isPending || undefined}>
              {code.data ? (
                <CodeView data={code.data} bot={bot} received={received} onNew={fresh} />
              ) : code.isError ? (
                conflict ? (
                  <p className="text-body text-fg">Your Telegram is already linked.</p>
                ) : (
                  <ErrorState title="Couldn't make a code." onRetry={fresh} />
                )
              ) : (
                <div role="status" aria-label="Making a code" className="flex flex-col gap-3">
                  <Skeleton className="h-9 w-48" />
                  <Skeleton className="h-11 w-full" />
                  <Skeleton className="h-4.5 w-32" />
                </div>
              )}
            </div>
            <DialogActions>
              <DialogClose asChild>
                <Button variant="ghost">Close</Button>
              </DialogClose>
            </DialogActions>
          </DialogContent>
        )}
      </Dialog>
    </>
  )
}

function CodeView({ data, bot, received, onNew }: { data: LinkCode; bot: string; received: number; onNew: () => void }) {
  const now = useNow(true, 1000)
  // The server's expiry, but never later than 10 minutes after it arrived (a slow device clock).
  const expires = Math.min(utcMs(data.expires_at), (received || now) + CODE_TTL_MS)
  const left = expires - now
  const name = data.bot_username ?? bot
  return (
    <>
      <output aria-live="polite" data-testid="link-code" className="text-figure whitespace-nowrap tabular-nums text-fg">
        {data.code}
      </output>
      <p className="text-body text-fg">
        Send <span className="font-medium whitespace-nowrap tabular-nums">/link {data.code}</span> to @{name} in a private chat.
      </p>
      {left > 0 ? (
        <p className="text-meta text-fg-2" data-testid="code-left">
          {left >= 60_000 ? `${plural(Math.floor(left / 60_000), 'minute')} left` : 'Less than a minute left'}
        </p>
      ) : (
        <div className="flex flex-wrap items-center gap-3">
          <p className="text-meta text-warn-ink">This code has expired.</p>
          <Button size="sm" variant="secondary" onClick={onNew}>
            New code
          </Button>
        </div>
      )}
      <div>
        <TextLink href={`https://t.me/${encodeURIComponent(name)}`} external standalone>
          Open @{name}
        </TextLink>
      </div>
    </>
  )
}
