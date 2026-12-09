import { Button, EmptyState, ErrorState, Field, Input, Notice, PasswordField, Skeleton, useIsTouch, usePageTitle } from '@homehub/sdk'
import { useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { resetSession } from '../auth'
import { calls, codeOf, isStatus, useAction, waitMessage } from '../family/api'
import { MIN_PASSWORD } from '../family/ui'
import { AuthFrame, AuthTitle } from './AuthFrame'

const USERNAME = /^[a-z0-9][a-z0-9._-]{1,31}$/

type Invite = { kind: 'join' | 'reset'; username: string | null }
type Load = { state: 'loading' } | { state: 'gone' } | { state: 'failed' } | { state: 'ready'; invite: Invite }

/** The link was used, ran out or was taken back. A whole-page state, so it is announced. */
function Gone() {
  return (
    <EmptyState
      size="page"
      level={1}
      role="alert"
      title="This link no longer works"
      body="Each link works once and only for a while. Ask the person who sent it for a new one."
      action={
        <Button variant="secondary" to="/login">
          Go to sign in
        </Button>
      }
    />
  )
}

/** Password and repeat, with the rule shown before the first error. */
function usePasswordPair() {
  const [password, setPassword] = useState('')
  const [repeat, setRepeat] = useState('')
  const [checked, setChecked] = useState(false)
  const passwordRef = useRef<HTMLInputElement | null>(null)
  const repeatRef = useRef<HTMLInputElement | null>(null)
  const tooShort = password.length < MIN_PASSWORD
  const mismatch = repeat !== password
  return {
    password,
    valid: !tooShort && !mismatch,
    /** Shows the errors from now on; gives the first field that has one. */
    check: (): HTMLInputElement | null => {
      setChecked(true)
      return tooShort ? passwordRef.current : mismatch ? repeatRef.current : null
    },
    fields: (
      <>
        <PasswordField
          ref={passwordRef}
          label="Password"
          name="new-password"
          autoComplete="new-password"
          required
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          hint={checked && tooShort ? undefined : `${MIN_PASSWORD} characters or more.`}
          error={checked && tooShort ? `Use ${MIN_PASSWORD} characters or more.` : null}
        />
        <PasswordField
          ref={repeatRef}
          label="Repeat password"
          name="repeat-password"
          autoComplete="new-password"
          required
          value={repeat}
          onChange={(e) => setRepeat(e.target.value)}
          error={checked && !tooShort && mismatch ? 'The two passwords are not the same.' : null}
        />
      </>
    ),
  }
}

function JoinForm({ token, kind, username: resetName }: { token: string } & Invite) {
  const qc = useQueryClient()
  const navigate = useNavigate()
  const [username, setUsername] = useState('')
  const [name, setName] = useState('')
  const [checked, setChecked] = useState(false)
  const [taken, setTaken] = useState<string | null>(null)
  const usernameRef = useRef<HTMLInputElement | null>(null)
  const pair = usePasswordPair()
  const accept = useAction(calls.acceptInvite)
  const [gone, setGone] = useState(false)
  const isJoin = kind === 'join'
  // Not on touch: the keyboard would jump up before the person chose to type.
  const touch = useIsTouch()
  // Spaces around the name are a slip of the keyboard, not part of it, as on the sign-in page.
  const cleanName = username.trim()
  const badName = isJoin && !USERNAME.test(cleanName)

  async function onSubmit(event: FormEvent) {
    event.preventDefault()
    if (accept.pending) return
    setChecked(true)
    const firstBadPassword = pair.check()
    if (badName || !pair.valid) {
      // A refused press takes the person to the first field with an error.
      const first = badName ? usernameRef.current : firstBadPassword
      first?.focus()
      return
    }
    const body = isJoin
      ? { username: cleanName, password: pair.password, ...(name.trim() ? { display_name: name.trim() } : {}) }
      : { password: pair.password }
    const result = await accept.run(token, body)
    if (!result.ok) {
      if (codeOf(result.error) === 'username_taken') {
        setTaken(cleanName)
        usernameRef.current?.focus()
      }
      if (isStatus(result.error, 404)) setGone(true)
      return
    }
    resetSession(qc, result.data)
    // Replace, so the link (and its token) is not left in the browser history.
    navigate('/', { replace: true })
  }

  if (gone) return <Gone />

  const isTaken = taken !== null && taken === cleanName
  const usernameError = isTaken
    ? 'That username is taken. Pick another one.'
    : checked && badName
      ? 'Use 2 to 32 lowercase letters, digits, dots or dashes, starting with a letter or digit.'
      : null
  // The rule's own error says the hint again in full, so the hint steps aside for it (as the password's does).
  const usernameHint = usernameError && !isTaken ? undefined : 'Lowercase letters, digits, dots and dashes.'
  const err = accept.error
  const formError =
    !err || codeOf(err) === 'username_taken' || isStatus(err, 404)
      ? null
      : isStatus(err, 429)
        ? waitMessage(err)
        : isStatus(err, 422)
          ? 'Something in the form is not accepted. Check the fields and try again.'
          : isStatus(err, 0)
            ? 'Cannot reach the Hub. Check your connection and try again.'
            : 'That did not work. Try again.'

  return (
    <>
      <AuthTitle
        title={isJoin ? 'Join Home Hub' : `New password for ${resetName ?? 'your account'}`}
        lead={isJoin ? 'Pick a username and a password.' : 'Pick a new password. Your other devices are signed out.'}
      />
      <form onSubmit={onSubmit} className="flex flex-col gap-5" aria-label={isJoin ? 'Join' : 'New password'} noValidate>
        {isJoin && (
          <>
            <Field label="Username" hint={usernameHint} error={usernameError}>
              <Input
                ref={usernameRef}
                name="username"
                autoComplete="username"
                autoCapitalize="none"
                spellCheck={false}
                required
                autoFocus={!touch}
                value={username}
                onChange={(e) => setUsername(e.target.value.toLowerCase())}
              />
            </Field>
            <Field label="Name" optional hint="How others see you. Leave it empty to use the username.">
              <Input name="name" autoComplete="name" value={name} maxLength={64} onChange={(e) => setName(e.target.value)} />
            </Field>
          </>
        )}
        {pair.fields}
        {formError ? <Notice tone="out">{formError}</Notice> : null}
        <Button type="submit" variant="primary" block loading={accept.pending}>
          {isJoin ? 'Join' : 'Save password'}
        </Button>
      </form>
      {isJoin && <p className="text-meta text-fg-3">The person who runs this Hub can technically reach its data.</p>}
    </>
  )
}

/**
 * `/join/:token`: a one-time link from the owner, to join the Hub or to set a new password. The
 * token stays in this page's state and the address bar; it is never cached or stored, and the page
 * leaves the history entry on success.
 */
export default function JoinPage() {
  const { token = '' } = useParams()
  // One frame for every state of the link, so the panel is drawn once.
  return (
    <AuthFrame>
      <Invitation key={token} token={token} />
    </AuthFrame>
  )
}

/** While the link is checked: the shape of the form that is coming. */
function Loading() {
  return (
    <div role="status" aria-label="Loading" className="flex flex-col gap-7">
      <div className="flex flex-col gap-2">
        <Skeleton className="h-7 w-44" />
        <Skeleton className="h-5 w-64 max-w-full" />
      </div>
      <div className="flex flex-col gap-5">
        {[0, 1, 2].map((i) => (
          <div key={i} className="flex flex-col gap-1.5">
            <Skeleton className="h-4 w-20" />
            <Skeleton className="h-(--control-h) w-full rounded-lg" />
          </div>
        ))}
        <Skeleton className="h-(--control-h) w-full rounded-lg" />
      </div>
    </div>
  )
}

function Invitation({ token }: { token: string }) {
  const [load, setLoad] = useState<Load>({ state: 'loading' })
  const [attempt, setAttempt] = useState(0)
  usePageTitle(load.state !== 'ready' ? 'Invitation' : load.invite.kind === 'join' ? 'Join' : 'New password')

  useEffect(() => {
    let live = true
    calls.inspectInvite(token).then(
      (invite) => live && setLoad({ state: 'ready', invite }),
      (error: unknown) => live && setLoad({ state: isStatus(error, 404) ? 'gone' : 'failed' }),
    )
    return () => {
      live = false
    }
  }, [token, attempt])

  if (load.state === 'gone') return <Gone />
  if (load.state === 'ready') return <JoinForm token={token} {...load.invite} />
  return (
    <>
      {/* Neither state draws a title of its own, and the page keeps its one h1. */}
      <h1 className="sr-only">Invitation</h1>
      {load.state === 'loading' ? (
        <Loading />
      ) : (
        <ErrorState
          size="page"
          focus
          title="Cannot reach the Hub"
          body="Check your connection and try again."
          onRetry={() => {
            setLoad({ state: 'loading' })
            setAttempt((n) => n + 1)
          }}
        />
      )}
    </>
  )
}
