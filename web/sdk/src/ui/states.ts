import { useCalm } from './context'

/*
 * One icon and one colour per state, the same in every module ("States").
 * Badge, Notice, StatusDot, a tab's mark and a field's error all read this table, so nobody
 * picks an icon or a colour for a state by hand.
 */

/** The colour families a state or a label can wear. */
export type Tone = 'neutral' | 'accent' | 'in' | 'warn' | 'out'

/** A state by name: what `Badge state` and a tab's `mark` take. */
export type StateName = 'ok' | 'warning' | 'error' | 'waiting' | 'info' | 'unknown' | 'scheduled'

export const STATES: Record<StateName, { icon: string; tone: Tone }> = {
  ok: { icon: 'circle-check', tone: 'in' },
  warning: { icon: 'triangle-exclamation-point', tone: 'warn' },
  error: { icon: 'circle-x', tone: 'out' },
  waiting: { icon: 'hourglass', tone: 'warn' },
  info: { icon: 'info', tone: 'accent' },
  unknown: { icon: 'circle-question-mark', tone: 'neutral' },
  scheduled: { icon: 'clock', tone: 'neutral' },
}

/** The state a tone stands for where a component takes a tone (Notice, StatusDot). */
export const TONE_STATE: Record<Tone, StateName> = {
  neutral: 'unknown',
  accent: 'info',
  in: 'ok',
  warn: 'warning',
  out: 'error',
}

/** Soft fill behind a badge, a notice or a selected thing. */
export const SOFT: Record<Tone, string> = {
  neutral: 'bg-surface-2',
  accent: 'bg-accent-soft',
  in: 'bg-in-soft',
  warn: 'bg-warn-soft',
  out: 'bg-out-soft',
}

/** Text on a soft fill or on a surface: always the ink, never the raw state colour. */
export const INK: Record<Tone, string> = {
  neutral: 'text-fg-2',
  accent: 'text-accent-ink',
  in: 'text-in-ink',
  warn: 'text-warn-ink',
  out: 'text-out-ink',
}

/** An icon that shows a state: the raw colour (it is a mark, not text). */
export const MARK: Record<Tone, string> = {
  neutral: 'text-fg-3',
  accent: 'text-accent',
  in: 'text-in',
  warn: 'text-warn',
  out: 'text-out',
}

/** A dot or a bar that shows a state. */
export const FILL: Record<Tone, string> = {
  neutral: 'bg-fg-3',
  accent: 'bg-accent',
  in: 'bg-in',
  warn: 'bg-warn',
  out: 'bg-out',
}

/**
 * Inside `<Calm>` nothing is drawn red: the error state and the `out` tone take the warning colours and
 * the warning icon. The kit picks other classes there, it does not repaint, so no `out` class is printed.
 */
export function useStateLook(): {
  tone: (tone: Tone) => Tone
  state: (state: StateName) => { icon: string; tone: Tone }
} {
  const calm = useCalm()
  return {
    tone: (tone) => (calm && tone === 'out' ? 'warn' : tone),
    state: (state) => (calm && state === 'error' ? STATES.warning : STATES[state]),
  }
}

/** The icon and tone the kit draws for a state, for a module composite that must match (a week grid's marks). */
export function stateLook(state: StateName): { icon: string; tone: Tone } {
  return STATES[state]
}
