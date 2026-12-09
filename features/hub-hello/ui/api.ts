// Talking to the server part. `useApi` caches per URL and per space; after a change, invalidate
// the URL so the page and the Home widget both show the new note.
import { useApi, useApiMutation } from '@homehub/sdk'
import { useQueryClient } from '@tanstack/react-query'

export const API = '/api/hello'

export type Note = { id: number; text: string }

export function useNotes() {
  return useApi<Note[]>(API)
}

export function useAddNote() {
  const client = useQueryClient()
  return useApiMutation<Note, { text: string }>('POST', API, {
    onSuccess: () => client.invalidateQueries({ queryKey: [API] }),
  })
}
