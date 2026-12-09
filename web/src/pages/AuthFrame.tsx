import { Card } from '@homehub/sdk'
import type { ReactNode } from 'react'
import Logo from '../shell/Logo'

/**
 * The one mood surface of the Hub: a soft wash of the theme's accent (`.auth-wash` in index.css), with the
 * Hub's name on a solid box. Decoration only, so it is hidden from screen readers.
 */
function WashPanel() {
  return (
    <div
      aria-hidden="true"
      data-testid="auth-panel"
      className="relative mx-3 mt-3 flex min-h-54 items-end p-3 md:my-4 md:mr-0 md:ml-4 md:p-6"
    >
      <div className="auth-wash absolute inset-0 rounded-2xl" />
      <Card className="relative max-w-84 px-4 py-3 md:px-5 md:py-4">
        <p className="flex items-center gap-2.5 text-body font-semibold">
          <Logo size={24} />
          Home Hub
        </p>
        <p className="mt-1.5 text-meta text-fg-2">Plans, tasks, health and home for the family, in one place.</p>
      </Card>
    </div>
  )
}

/** The page's `h1` and one sentence under it, at the top of the frame's column. */
export function AuthTitle({ title, lead }: { title: ReactNode; lead?: ReactNode }) {
  return (
    <div>
      <h1 className="text-title text-fg">{title}</h1>
      {lead ? <p className="mt-1 text-body text-fg-2">{lead}</p> : null}
    </div>
  )
}

/**
 * The frame of the two pages a person sees before they are signed in: sign in and the invitation link.
 * Desktop: the panel on the left, the content in a narrow column on the right, centred. Phone: the
 * panel is a band on top and the content runs under it. The content starts with an `AuthTitle`, or brings
 * its own `h1` (an `EmptyState` with `level={1}`). Every other page lives in the shell instead.
 */
export function AuthFrame({ children }: { children: ReactNode }) {
  return (
    <div className="grid min-h-dvh grid-rows-[auto_1fr] md:grid-cols-[minmax(0,11fr)_minmax(0,9fr)] md:grid-rows-1">
      <WashPanel />
      <main id="main" tabIndex={-1} className="flex min-w-0 flex-col px-(--page-x) pt-6 pb-8 md:justify-center md:py-8">
        <div className="mx-auto flex w-full max-w-md flex-col gap-7 md:max-w-76">{children}</div>
      </main>
    </div>
  )
}
