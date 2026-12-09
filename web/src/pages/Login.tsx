import { Button, Field, Input, Notice, PasswordField, isApiError, useIsTouch, usePageTitle } from '@homehub/sdk'
import { useId, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { Navigate, useLocation } from 'react-router-dom'
import { useLogin, useMe } from '../auth'
import { waitMessage } from '../family/api'
import { AuthFrame, AuthTitle } from './AuthFrame'

function messageFor(error: unknown): string {
  if (isApiError(error)) {
    if (error.status === 401) return 'Wrong username or password.'
    // The same words as every other refusal for too many tries (Join, Account, Household).
    if (error.status === 429) return waitMessage(error)
    if (error.status === 0) return 'Cannot reach the Hub. Check your connection and try again.'
  }
  return 'Sign in failed. Try again.'
}

export function LoginForm() {
  const login = useLogin()
  // Not on touch: the keyboard would jump up and push the page before the person chose to type.
  const touch = useIsTouch()
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const passwordRef = useRef<HTMLInputElement | null>(null)
  const errorId = useId()
  const failed = login.isError

  function onSubmit(event: FormEvent) {
    event.preventDefault()
    if (login.isPending) return
    login.mutate(
      { username: username.trim(), password },
      {
        onError: (error) => {
          // Mostly a mistyped password: focus it with the text selected, so typing again replaces it.
          // The field is described by the message, so a screen reader reads both.
          // select() alone does not move focus in every browser.
          if (isApiError(error) && error.status === 401) {
            passwordRef.current?.focus()
            passwordRef.current?.select()
          }
        },
      },
    )
  }

  const invalid = failed || undefined
  const describedBy = failed ? errorId : undefined
  return (
    <form onSubmit={onSubmit} className="flex flex-col gap-5" aria-label="Sign in">
      <Field label="Username" id="username">
        <Input
          name="username"
          autoComplete="username"
          autoCapitalize="none"
          spellCheck={false}
          required
          autoFocus={!touch}
          value={username}
          onChange={(e) => setUsername(e.target.value)}
          aria-invalid={invalid}
          aria-describedby={describedBy}
        />
      </Field>
      <PasswordField
        ref={passwordRef}
        label="Password"
        id="password"
        name="password"
        autoComplete="current-password"
        required
        value={password}
        onChange={(e) => setPassword(e.target.value)}
        aria-invalid={invalid}
        aria-describedby={describedBy}
      />
      {failed ? (
        <Notice tone="out" id={errorId}>
          {messageFor(login.error)}
        </Notice>
      ) : null}
      <Button type="submit" variant="primary" block loading={login.isPending}>
        Sign in
      </Button>
    </form>
  )
}

export default function LoginPage() {
  const me = useMe()
  const location = useLocation()
  const from = (location.state as { from?: string } | null)?.from ?? '/'
  usePageTitle('Sign in')

  if (me.data) return <Navigate to={from} replace />

  return (
    <AuthFrame>
      <AuthTitle title="Sign in" />
      <LoginForm />
      <p className="text-meta text-fg-3">
        Invited by someone in your family? Open the link in the invitation to make your account.
      </p>
    </AuthFrame>
  )
}
