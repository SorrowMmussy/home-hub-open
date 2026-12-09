import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { SCENES } from '../mock'
import { renderWith } from '../testing'
import { NoteDialog } from './note'

const company = SCENES.showroom().holdings.rows[0]!.company

describe('Note', () => {
  it('requires the text, and focus goes to it', async () => {
    const { requests } = renderWith(<NoteDialog open onOpenChange={vi.fn()} />)
    expect(screen.getByRole('dialog', { name: 'Add a note' })).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Add note' }))
    expect(screen.getByText('Write the note.')).toBeInTheDocument()
    expect(requests).toHaveLength(0)
    await waitFor(() => expect(screen.getByLabelText('Note')).toHaveFocus())
  })

  it('posts the text, the company and the day', async () => {
    const onOpenChange = vi.fn()
    const { requests } = renderWith(<NoteDialog open onOpenChange={onOpenChange} company={company} />)
    expect(screen.getByRole('dialog', { name: `Add a note: ${company.symbol}` })).toBeInTheDocument()
    await userEvent.type(screen.getByLabelText('Note'), 'Read the 10-K')
    await userEvent.type(screen.getByLabelText('Day'), '2026-11-20')
    await userEvent.click(screen.getByRole('button', { name: 'Add note' }))
    await waitFor(() => expect(onOpenChange).toHaveBeenCalledWith(false))
    expect(requests[0]).toMatchObject({ method: 'POST', path: '/api/trading/contrarian/notes', body: { text: 'Read the 10-K', company_id: company.id, day: '2026-11-20' } })
    await waitFor(() => expect(document.querySelector('[data-toaster]')).toHaveTextContent('Note added'))
  })

  it('a failed save keeps the text', async () => {
    renderWith(<NoteDialog open onOpenChange={vi.fn()} />, { handler: () => ({ status: 500, body: {} }) })
    await userEvent.type(screen.getByLabelText('Note'), 'Keep me')
    await userEvent.click(screen.getByRole('button', { name: 'Add note' }))
    expect(await screen.findByText("Couldn't save. Nothing was changed. Try again.")).toBeInTheDocument()
    expect(screen.getByLabelText('Note')).toHaveValue('Keep me')
  })
})
