import { renderHook } from '@testing-library/react'
import * as React from 'react'
import { describe, expect, it } from 'vitest'
import { iconNames } from './icons'
import { Calm } from './page'
import { FILL, INK, MARK, SOFT, STATES, TONE_STATE, stateLook, useStateLook, type StateName, type Tone } from './states'

const tones: Tone[] = ['neutral', 'accent', 'in', 'warn', 'out']
const states = Object.keys(STATES) as StateName[]

describe('the state table ("States")', () => {
  it('has the seven states of the docs, each with its icon and colour', () => {
    expect(STATES).toEqual({
      ok: { icon: 'circle-check', tone: 'in' },
      warning: { icon: 'triangle-exclamation-point', tone: 'warn' },
      error: { icon: 'circle-x', tone: 'out' },
      waiting: { icon: 'hourglass', tone: 'warn' },
      info: { icon: 'info', tone: 'accent' },
      unknown: { icon: 'circle-question-mark', tone: 'neutral' },
      scheduled: { icon: 'clock', tone: 'neutral' },
    })
  })

  it.each(states)('%s has an icon that is in the icon registry and a tone', (state) => {
    expect(iconNames).toContain(STATES[state].icon)
    expect(tones).toContain(STATES[state].tone)
  })

  it('a tone stands for its state: in is ok, warn is warning, out is error, accent is info', () => {
    expect(TONE_STATE).toEqual({ neutral: 'unknown', accent: 'info', in: 'ok', warn: 'warning', out: 'error' })
    for (const tone of tones) expect(STATES[TONE_STATE[tone]].tone).toBe(tone)
  })

  it('every class table has an entry for each tone, built from the tokens', () => {
    for (const tone of tones) {
      expect(SOFT[tone]).toMatch(/^bg-/)
      expect(INK[tone]).toMatch(/^text-/)
      expect(MARK[tone]).toMatch(/^text-/)
      expect(FILL[tone]).toMatch(/^bg-/)
    }
    // Text on a soft fill is always the ink, never the raw state colour.
    expect(INK.warn).toBe('text-warn-ink')
    expect(SOFT.warn).toBe('bg-warn-soft')
    expect(SOFT.neutral).toBe('bg-surface-2')
    expect(INK.neutral).toBe('text-fg-2')
    expect(MARK.neutral).toBe('text-fg-3')
    expect(FILL.neutral).toBe('bg-fg-3')
  })

  it('no class table entry uses an opacity modifier (the soft tokens replace bg-warn/12)', () => {
    for (const table of [SOFT, INK, MARK, FILL]) {
      for (const cls of Object.values(table)) expect(cls).not.toContain('/')
    }
  })
})

describe('stateLook', () => {
  it.each(states)('gives the icon and tone the kit draws for %s', (state) => {
    expect(stateLook(state)).toEqual(STATES[state])
  })
})

describe('useStateLook', () => {
  const calm = ({ children }: { children: React.ReactNode }) => <Calm>{children}</Calm>

  it('outside Calm draws every tone and state as the table says', () => {
    const { result } = renderHook(() => useStateLook())
    for (const tone of tones) expect(result.current.tone(tone)).toBe(tone)
    for (const state of states) expect(result.current.state(state)).toEqual(STATES[state])
  })

  it('inside Calm the out tone and the error state take the warning look; nothing else changes', () => {
    const { result } = renderHook(() => useStateLook(), { wrapper: calm })
    expect(result.current.tone('out')).toBe('warn')
    expect(result.current.state('error')).toEqual(STATES.warning)
    for (const tone of tones.filter((t) => t !== 'out')) expect(result.current.tone(tone)).toBe(tone)
    for (const state of states.filter((s) => s !== 'error')) expect(result.current.state(state)).toEqual(STATES[state])
    // So no state or tone drawn inside Calm reaches an out class.
    for (const tone of tones) expect(SOFT[result.current.tone(tone)]).not.toMatch(/out/)
    for (const state of states) expect(INK[result.current.state(state).tone]).not.toMatch(/out/)
  })
})
