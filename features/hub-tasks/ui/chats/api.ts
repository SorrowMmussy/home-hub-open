// Open agent chats (`/api/tasks/chats`) and the picture or video that goes with a chat or a
// decision. A hook or script beside the agents writes them; the page only reads. Nothing polls.
import { api, useApi, type ApiError, type RequestOptions } from '@homehub/sdk'
import { useMutation, useQueryClient, type QueryClient, type QueryKey } from '@tanstack/react-query'
import { parseUtc } from '../tasks'

export const CHATS_PATH = '/api/tasks/chats'

export type Media = {
  url: string
  kind: 'image' | 'video'
  content_type: string
  created_at: string
  expires_at: string
}

export type Chat = {
  id: string
  title: string
  waiting_on: string | null
  next: string | null
  chat_url: string | null
  updated_at: string
  media: Media | null
  /** The structured ask (optional; old rows have only `waiting_on`). */
  question?: string | null
  context?: string | null
  kind?: AskKind
  options?: AskOption[]
  steps?: string[]
  price?: string | null
  answer?: ChatAnswer | null
  snoozed_until?: string | null
}

export type AskKind = 'choice' | 'do_it' | 'free'
export type AskOption = { key: string; label: string; detail?: string | null; price?: string | null; recommended?: boolean }
export type ChatAction = 'answer' | 'not_needed' | 'done'
export type ChatAnswer = {
  action: ChatAction
  option_key: string | null
  option_label: string | null
  text: string | null
  answered_at: string
  answered_by: string | null
  delivered_at: string | null
  has_media?: boolean
}
export type ChatAnswerBody = { id: string; action: ChatAction; option_key?: string; text?: string; file?: File | null }

const chatPath = (id: string) => `${CHATS_PATH}/${encodeURIComponent(id)}`

type Snapshot = [QueryKey, Chat[] | undefined][]

/** Changes one chat in every cached chat list at once (the page and the Home widget), and returns the lists before. */
async function changeChat(client: QueryClient, id: string, change: (chat: Chat) => Chat): Promise<Snapshot> {
  await client.cancelQueries({ queryKey: [CHATS_PATH] })
  const before = client.getQueriesData<Chat[]>({ queryKey: [CHATS_PATH] })
  client.setQueriesData<Chat[]>({ queryKey: [CHATS_PATH] }, (chats) => chats?.map((c) => (c.id === id ? change(c) : c)))
  return before
}

function restore(client: QueryClient, before: Snapshot | undefined) {
  for (const [key, data] of before ?? []) client.setQueryData(key, data)
}

/** The chat as it reads once answered, before the server confirms it. */
export function answeredChat(chat: Chat, body: ChatAnswerBody, now: number = Date.now()): Chat {
  const label = body.action === 'answer' ? ((chat.options ?? []).find((o) => o.key === body.option_key)?.label ?? null) : null
  return {
    ...chat,
    snoozed_until: null,
    answer: {
      action: body.action,
      option_key: label ? (body.option_key ?? null) : null,
      option_label: label,
      text: body.action === 'answer' ? (body.text ?? null) : null,
      answered_at: new Date(now).toISOString(),
      answered_by: null,
      delivered_at: null,
      has_media: Boolean(body.file),
    },
  }
}

/**
 * The answer shows at once (the ask leaves the count everywhere) and comes back if the server says no.
 * The owner's picture is uploaded first, so the relay never sees the answer without it.
 */
export function useAnswerChat() {
  const client = useQueryClient()
  return useMutation<Chat, ApiError, ChatAnswerBody, Snapshot>({
    mutationFn: async ({ id, file, ...body }) => {
      if (file) {
        const res = await fetch(`${chatPath(id)}/answer/media`, { method: 'PUT', body: file, credentials: 'include' })
        if (!res.ok) throw Object.assign(new Error('The picture was not saved.'), { status: res.status }) as unknown as ApiError
      }
      return api.post<Chat>(`${chatPath(id)}/answer`, body)
    },
    onMutate: (body) => changeChat(client, body.id, (chat) => answeredChat(chat, body)),
    onError: (_error, _body, before) => restore(client, before),
    onSettled: () => void client.invalidateQueries({ queryKey: [CHATS_PATH] }),
  })
}

/** "Snooze 1 day": the ask leaves the count at once and comes back if the server says no. */
export function useSnoozeChat() {
  const client = useQueryClient()
  return useMutation<Chat, ApiError, string, Snapshot>({
    mutationFn: (id) => api.post<Chat>(`${chatPath(id)}/snooze`),
    onMutate: (id) => changeChat(client, id, (chat) => ({ ...chat, snoozed_until: new Date(Date.now() + 24 * 3600 * 1000).toISOString() })),
    onError: (_error, _id, before) => restore(client, before),
    onSettled: () => void client.invalidateQueries({ queryKey: [CHATS_PATH] }),
  })
}

/** Snoozed until later than now. */
export function snoozed(until: string | null | undefined, now: number = Date.now()): boolean {
  return !!until && parseUtc(until).getTime() > now
}

/** Waiting on the owner first, then the rest; newest first in each (the server's order). */
export function useChats(space?: RequestOptions['space']) {
  return useApi<Chat[]>(CHATS_PATH, { space })
}

/** Only links to claude.ai open; the server checks the same. */
export function chatLink(url: string | null | undefined): string | null {
  return url && url.startsWith('https://claude.ai/') ? url : null
}

/**
 * How long after its last report a chat still counts as working. A chat carries no status: its
 * sender writes `waiting_on` and `updated_at` when a turn ends, so the time is all there is to go by.
 */
const WORKING_FOR = 60 * 60 * 1000

const waitsOnNobody = (chat: Chat) => chat.waiting_on === null && !chat.answer
const reportedLately = (chat: Chat, now: number) => now - parseUtc(chat.updated_at).getTime() < WORKING_FOR

/** Working: chats that wait on nobody and reported in the last hour. */
export function workingChats(chats: readonly Chat[], now: number = Date.now()): Chat[] {
  return chats.filter((c) => waitsOnNobody(c) && reportedLately(c, now))
}

/** Earlier: the other chats that wait on nobody (the server keeps them for 7 days). */
export function earlierChats(chats: readonly Chat[], now: number = Date.now()): Chat[] {
  return chats.filter((c) => waitsOnNobody(c) && !reportedLately(c, now))
}
