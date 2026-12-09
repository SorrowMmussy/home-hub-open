import { describe, expect, it } from 'vitest'
import { humanize, keyMetrics, level, parseArrays, parsePercent, parseUsage } from './present'
import type { StatusComponent } from './shared'

describe('parseUsage', () => {
  it.each([
    ['2.5 / 12.4 GB', { pct: 20, used: '2.5', total: '12.4', unit: 'GB' }],
    ['1536/5120MiB', { pct: 30, used: '1.5', total: '5', unit: 'GB' }],
    ['1.0T / 4.0T', { pct: 25, used: '1', total: '4', unit: 'TB' }],
    ['30G/52G (60%)', { pct: 60, used: '30', total: '52', unit: 'GB' }],
    ['900G / 2T', { pct: 44, used: '0.9', total: '2', unit: 'TB' }],
  ])('reads %s', (raw, want) => {
    expect(parseUsage(raw)).toEqual(want)
  })

  it.each(['3 / 4', '30 / 30', 'running', '0.32 / 0.28 / 0.32', '1 / 0 GB', ''])('leaves %j alone', (raw) => {
    expect(parseUsage(raw)).toBeNull()
  })
})

describe('parsePercent', () => {
  it('splits the share from its note', () => {
    expect(parsePercent('43% · resets Mon 09:00')).toEqual({ pct: 43, note: 'resets Mon 09:00' })
    expect(parsePercent('7%')).toEqual({ pct: 7, note: null })
    expect(parsePercent('120%')).toEqual({ pct: 100, note: null })
    expect(parsePercent('20 days')).toBeNull()
  })
})

describe('parseArrays', () => {
  it('counts healthy and degraded arrays', () => {
    expect(parseArrays('md0:[UU] md1:[U_]')).toEqual({
      total: 2,
      bad: ['md1'],
      list: [
        { name: 'md0', ok: true },
        { name: 'md1', ok: false },
      ],
    })
    expect(parseArrays('md0 is fine')).toBeNull()
  })
})

describe('humanize', () => {
  it('folds three or more unit states into one line and keeps the rest in order', () => {
    const out = humanize([
      { label: 'Timers', value: '6' },
      { label: 'a', value: 'active' },
      { label: 'b', value: 'failed' },
      { label: 'c', value: 'active' },
    ])
    expect(out).toEqual([
      { label: 'Timers', value: '6' },
      { label: 'Active', value: '2 of 3', detail: 'a: active\nb: failed\nc: active', bad: true },
    ])
  })

  it('keeps one or two unit states as they are', () => {
    expect(humanize([{ label: 'Unit', value: 'active' }])).toEqual([{ label: 'Unit', value: 'active' }])
  })

  it('flags degraded RAID and shortens percentages with a note', () => {
    expect(humanize([{ label: 'Arrays', value: 'md0:[UU] md1:[_U]' }])[0]).toMatchObject({
      value: '1 of 2 degraded',
      bad: true,
    })
    expect(humanize([{ label: 'All', value: '43% · resets Mon 09:00' }])[0]).toEqual({
      label: 'All',
      value: '43%',
      detail: 'resets Mon 09:00',
    })
  })
})

describe('keyMetrics', () => {
  const c = (summary: string, metrics: StatusComponent['metrics']): StatusComponent => ({
    id: 'x',
    group: 'G',
    name: 'X',
    state: 'operational',
    summary,
    metrics,
    checked_at: '2026-12-02T12:00:00Z',
  })

  it('skips what the summary already says and keeps at most two', () => {
    const got = keyMetrics(
      c('30/30 running', [
        { label: 'Running', value: '30 / 30' },
        { label: 'Top CPU', value: 'web 1%' },
        { label: 'A', value: '1' },
        { label: 'B', value: '2' },
      ]),
    )
    expect(got.map((m) => m.label)).toEqual(['Top CPU', 'A'])
  })

  it('drops a second metric that would not fit on one line', () => {
    const got = keyMetrics(
      c('ok', [
        { label: 'Last backup run', value: '2026-12-02 13:06 UTC' },
        { label: 'Mode', value: 'manual' },
      ]),
    )
    expect(got.map((m) => m.label)).toEqual(['Last backup run'])
    expect(keyMetrics(c('all said', []))).toEqual([])
  })
})

describe('level', () => {
  it('turns high at 80 % and critical at 95 %', () => {
    expect([level(79), level(80), level(94), level(95)]).toEqual(['ok', 'high', 'high', 'critical'])
  })
})
