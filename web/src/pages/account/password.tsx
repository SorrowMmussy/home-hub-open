import { Button, Notice, PasswordField, SheetSection, toast } from '@homehub/sdk'
import { useRef, useState, type FormEvent } from 'react'
import { calls, codeOf, isStatus, useAction } from '../../family/api'
import { MIN_PASSWORD } from '../../family/ui'
import { failMessage } from './fail'

/** "Password": current, new and repeated. Checked when sent; a refused send puts focus on the first wrong box. */
export function PasswordSection() {
  const [current, setCurrent] = useState('')
  const [next, setNext] = useState('')
  const [repeat, setRepeat] = useState('')
  const [checked, setChecked] = useState(false)
  const change = useAction(calls.changePassword)
  const currentRef = useRef<HTMLInputElement | null>(null)
  const nextRef = useRef<HTMLInputElement | null>(null)
  const repeatRef = useRef<HTMLInputElement | null>(null)
  const tooShort = next.length < MIN_PASSWORD
  const mismatch = next !== repeat
  const badCurrent = codeOf(change.error) === 'bad_password'
  const other = change.error != null && !badCurrent

  async function onSubmit(event: FormEvent) {
    event.preventDefault()
    setChecked(true)
    if (change.pending) return
    const wrong = !current ? currentRef : tooShort ? nextRef : mismatch ? repeatRef : null
    if (wrong) {
      wrong.current?.focus()
      return
    }
    const result = await change.run(current, next)
    if (result.ok) {
      setCurrent('')
      setNext('')
      setRepeat('')
      setChecked(false)
      toast({ title: 'Password changed', description: 'Your other devices are signed out.' })
    } else if (codeOf(result.error) === 'bad_password') {
      currentRef.current?.focus()
    }
  }

  return (
    <SheetSection title="Password" aside="Changing it signs out your other devices">
      <form onSubmit={onSubmit} aria-label="Change password" noValidate className="flex max-w-md flex-col items-start gap-4">
        <PasswordField
          ref={currentRef}
          label="Current password"
          autoComplete="current-password"
          value={current}
          onChange={(e) => {
            setCurrent(e.target.value)
            // The server's "not your password" is about the old text; a new try clears it.
            if (badCurrent) change.reset()
          }}
          error={badCurrent ? 'That is not your current password.' : checked && !current ? 'Type your current password.' : null}
          className="w-full"
        />
        <PasswordField
          ref={nextRef}
          label="New password"
          autoComplete="new-password"
          value={next}
          onChange={(e) => setNext(e.target.value)}
          hint={checked && tooShort ? undefined : `${MIN_PASSWORD} characters or more.`}
          error={checked && tooShort ? `Use ${MIN_PASSWORD} characters or more.` : null}
          className="w-full"
        />
        <PasswordField
          ref={repeatRef}
          label="Repeat new password"
          autoComplete="new-password"
          value={repeat}
          onChange={(e) => setRepeat(e.target.value)}
          error={checked && !tooShort && mismatch ? 'The two passwords are not the same.' : null}
          className="w-full"
        />
        {other ? (
          <Notice tone="out" className="w-full">
            {isStatus(change.error, 422) ? `Use ${MIN_PASSWORD} to 1024 characters.` : failMessage(change.error)}
          </Notice>
        ) : null}
        <Button type="submit" variant="secondary" loading={change.pending}>
          Change password
        </Button>
      </form>
    </SheetSection>
  )
}
