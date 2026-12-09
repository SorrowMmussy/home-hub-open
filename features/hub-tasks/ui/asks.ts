// The asks that wait for the person: chats that ask something and open roadmap questions, in one
// shape. This file is the single source of the "Needs you" count (the tab, the Home widget and the
// menu all read `useInboxAsks().open.length`). It imports no component and adds no polling: it reads
// the same queries as the page, when mounted and when Refresh refetches them.
import { useSyncExternalStore } from 'react'
import type { RequestOptions } from '@homehub/sdk'
import { chatLink, snoozed, useChats, type AskKind, type AskOption, type Chat, type Media } from './chats/api'
import { inboxRows, useOpenDecisions, useRoadmaps, type Decision, type InboxRow } from './roadmaps/api'
import { parseUtc } from './tasks'

export type AskStatus = 'open' | 'sent' | 'seen'

export type Ask = {
  /** `chat:<id>` or `q:<decision id>`: the `?ask=` value and the list item's id. */
  id: string
  source: 'chat' | 'decision'
  /** What the list row and the detail heading say. */
  title: string
  /** The roadmap a question belongs to; chats have none. */
  project: { name: string; slug: string } | null
  /** When it was asked. */
  at: string
  /** The ask in full, when it says more than the title (a chat's question). */
  question: string | null
  context: string | null
  /** "Until you answer: …" */
  meanwhile: string | null
  kind: AskKind
  options: AskOption[]
  steps: string[]
  media: Media | null
  /** Only `https://claude.ai/` links. */
  chatUrl: string | null
  price: string | null
  /** The share of the roadmap that waits for this answer; null when nothing is known. */
  heldPercent: number | null
  status: AskStatus
  /** What the person answered, in words. */
  answer: string | null
  answeredAt: string | null
  /** A chat answer that no agent took a day after it was given: the chat is asleep. */
  asleep: boolean
  snoozedUntil: string | null
  snoozed: boolean
  /** Only a chat takes an attached picture or video. */
  canAttach: boolean
  chat?: Chat
  decision?: Decision
}

const DAY_MS = 24 * 60 * 60 * 1000

function kindOf(kind: AskKind | undefined, options: number, steps: number): AskKind {
  return kind ?? (options > 0 ? 'choice' : steps > 0 ? 'do_it' : 'free')
}

function answerWords(action: string, label: string | null, text: string | null): string {
  if (action === 'not_needed') return 'Not needed'
  if (action === 'done') return 'Done'
  return [label, text].filter(Boolean).join(': ')
}

export function askFromChat(chat: Chat, now: number = Date.now()): Ask {
  const options = chat.options ?? []
  const steps = chat.steps ?? []
  const answer = chat.answer ?? null
  // A legacy chat sends only `waiting_on`: that is the ask.
  const question = chat.question ?? chat.waiting_on
  return {
    id: `chat:${chat.id}`,
    source: 'chat',
    title: chat.title,
    project: null,
    at: chat.updated_at,
    question: question && question !== chat.title ? question : null,
    context: chat.context ?? null,
    meanwhile: null,
    kind: kindOf(chat.kind, options.length, steps.length),
    options,
    steps,
    media: chat.media,
    chatUrl: chatLink(chat.chat_url),
    price: chat.price ?? null,
    heldPercent: null,
    status: !answer ? 'open' : answer.delivered_at ? 'seen' : 'sent',
    answer: answer ? answerWords(answer.action, answer.option_label, answer.text) : null,
    answeredAt: answer?.answered_at ?? null,
    asleep: !!answer && !answer.delivered_at && now - parseUtc(answer.answered_at).getTime() >= DAY_MS,
    snoozedUntil: chat.snoozed_until ?? null,
    snoozed: !answer && snoozed(chat.snoozed_until, now),
    canAttach: true,
    chat,
  }
}

export function askFromDecision({ decision, project }: InboxRow, now: number = Date.now()): Ask {
  const steps = decision.steps ?? []
  const open = decision.answered_at === null
  return {
    id: `q:${decision.id}`,
    source: 'decision',
    title: decision.question,
    project: { name: project.name, slug: project.slug },
    at: decision.created_at,
    question: null,
    context: decision.context,
    meanwhile: decision.meanwhile,
    kind: kindOf(decision.kind, decision.options.length, steps.length),
    options: decision.options.map((label, i) => ({
      key: String(i),
      label,
      detail: decision.option_details?.[i]?.detail ?? null,
      price: decision.option_details?.[i]?.price ?? null,
      recommended: i === decision.default,
    })),
    steps,
    media: decision.media ?? null,
    chatUrl: chatLink(decision.chat_url),
    price: decision.price ?? null,
    heldPercent: open ? (decision.held_percent ?? null) : null,
    status: open ? 'open' : decision.seen_at ? 'seen' : 'sent',
    answer: decision.answer,
    answeredAt: decision.answered_at,
    asleep: false,
    snoozedUntil: decision.snoozed_until ?? null,
    snoozed: open && snoozed(decision.snoozed_until, now),
    canAttach: false,
    decision,
  }
}

/** Oldest first; the id keeps the order stable for asks of the same moment. */
export function byAge(a: Ask, b: Ask): number {
  return parseUtc(a.at).getTime() - parseUtc(b.at).getTime() || a.id.localeCompare(b.id)
}

export type InboxAsks = {
  /** Waiting for an answer and not snoozed, oldest first: the count everywhere. */
  open: Ask[]
  /** Snoozed for now, oldest first. They can still be answered. */
  snoozed: Ask[]
  /**
   * Answered, newest answer first: chat answers no agent has taken yet (however old), delivered ones
   * for a day after the answer, and questions answered on this visit.
   */
  answered: Ask[]
}

/** Every ask in one list. A chat only counts while it asks something (`waiting_on`) or holds an answer. */
export function inboxAsks(chats: readonly Chat[], rows: readonly InboxRow[], now: number = Date.now()): InboxAsks {
  const all = [
    ...chats.filter((c) => c.waiting_on !== null || c.answer).map((c) => askFromChat(c, now)),
    ...rows.map((r) => askFromDecision(r, now)),
  ].sort(byAge)
  const answeredAt = (a: Ask) => parseUtc(a.answeredAt ?? a.at).getTime()
  return {
    open: all.filter((a) => a.status === 'open' && !a.snoozed),
    snoozed: all.filter((a) => a.status === 'open' && a.snoozed),
    answered: all
      .filter((a) => a.status !== 'open' && (a.source === 'decision' || a.status === 'sent' || now - answeredAt(a) < DAY_MS))
      .sort((a, b) => answeredAt(b) - answeredAt(a)),
  }
}

/* --------------------------------------------------------- answered on this visit */

// Questions answered on this visit, by decision id: they stay under Answered (and out of the count)
// before the server's open list is read again. Shared by every reader, so the count drops everywhere
// at once. A failed answer takes its entry back out.
let answeredHere: Readonly<Record<number, Decision>> = {}
const listeners = new Set<() => void>()

export function settleDecision(id: number, decision: Decision | null): void {
  const next = { ...answeredHere }
  if (decision) next[id] = decision
  else delete next[id]
  answeredHere = next
  for (const listen of [...listeners]) listen()
}

/** Tests start from a clean visit. */
export function forgetAnsweredHere(): void {
  answeredHere = {}
  for (const listen of [...listeners]) listen()
}

function subscribe(listen: () => void) {
  listeners.add(listen)
  return () => listeners.delete(listen)
}

export function useAnsweredHere(): Readonly<Record<number, Decision>> {
  return useSyncExternalStore(subscribe, () => answeredHere)
}

/* ------------------------------------------------------------------------- hook */

export type InboxState = InboxAsks & {
  /** Nothing read yet. */
  loading: boolean
  chatsFailed: boolean
  /** The open questions or the roadmap list (which says which roadmaps are archived) failed. */
  questionsFailed: boolean
  /** Reads what failed again. */
  retry: () => void
}

/**
 * The inbox from the same queries the page reads. Questions of roadmaps that are not listed (archived)
 * stay out, as they do from every count. `space` is for the Home widget (`useWidgetSpace()`).
 */
export function useInboxAsks(space?: RequestOptions['space']): InboxState {
  const chats = useChats(space)
  const decisions = useOpenDecisions(space)
  const projects = useRoadmaps(space)
  const here = useAnsweredHere()
  const chatsFailed = chats.isError
  const questionsFailed = decisions.isError || projects.isError
  const rows = questionsFailed ? [] : inboxRows(decisions.data ?? [], here, projects.data ?? [])
  const asks = inboxAsks(chatsFailed ? [] : (chats.data ?? []), rows)
  const loading = (chats.isPending && !chatsFailed) || (!questionsFailed && (decisions.isPending || projects.isPending))
  return {
    ...asks,
    loading,
    chatsFailed,
    questionsFailed,
    retry: () => {
      if (chats.isError) void chats.refetch()
      if (decisions.isError) void decisions.refetch()
      if (projects.isError) void projects.refetch()
    },
  }
}

/** "3 waiting for you" */
export function waitingLabel(count: number): string {
  return `${count} waiting for you`
}
