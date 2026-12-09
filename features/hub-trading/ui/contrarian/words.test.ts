// The words of the Contrarian screens: one test per rule of `plain()` and per word map.
import { describe, expect, it } from 'vitest'
import {
  alertStatus,
  budgetHint,
  criterionWords,
  evidenceLines,
  holdsAmount,
  notValuedSentence,
  notValuedShort,
  pausedWords,
  plain,
  runCounts,
  scannedSentence,
  scannerLook,
  setupNote,
  sourceName,
  tidyAmounts,
  timingWaits,
  timingWords,
} from './words'

describe('plain(): backend text in the Hub words', () => {
  it('drops the proposal id and names the cause', () => {
    expect(plain('Proposal proposal:2: sell point 48.85 → 43.96')).toBe('From the proposal: sell point $48.85 to $43.96')
    expect(plain('Accepted proposal 2: the guidance cut is real')).toBe('Accepted the proposal: the guidance cut is real')
    expect(plain('Waits for proposal 12')).toBe('Waits for the proposal')
  })

  it('drops the SEC accession number and spells out EPS', () => {
    expect(plain('First valuation, from the 10-K to 31 Dec 2025 (0000007004-26-000001): EPS base 3.12')).toBe(
      'First valuation, from the 10-K to 31 Dec 2025: earnings per share 3.12',
    )
    expect(plain('10-Q to 30 Sep 2026 (0000004242-26-000003): EPS base 4.67 → 4.91')).toBe('10-Q to 30 Sep 2026: earnings per share 4.67 to 4.91')
  })

  it('names inputs without their ids', () => {
    expect(plain('Override override:5: sell point 61.06 → 54.95')).toBe('New input: sell point $61.06 to $54.95')
    expect(plain('Override override:5 cleared: sell point 54.95 → 61.06')).toBe('Input cleared: sell point $54.95 to $61.06')
    expect(plain('Manual override:7: sell point 30.00')).toBe('Fair value set by hand: sell point $30.00')
  })

  it('writes the arrow, the dot and the comparison signs as words', () => {
    expect(plain('a → b · c')).toBe('a to b, c')
    expect(plain('STOP ORML $36.63 ≤ $40.00 · P/L −47.9% (−€147) · exit due')).toBe('Stop hit: ORML $36.63 at or below $40.00, profit or loss −47.9% (−€147), exit due')
  })

  it('puts the alert kind in sentence case, with no emoji', () => {
    expect(plain('\u{1F534} THESIS BREAK VANT · restatement · sell')).toBe('Thesis broken: VANT, restatement, sell')
    expect(plain('\u{1F7E2} GEM ALDR $73.27 · buy ≤ $80.00')).toBe('In the buy zone: ALDR $73.27, buy at or below $80.00')
    expect(plain('\u{1F7E2} BUY ZONE again HALV $24.73 ≤ $26.88')).toBe('In the buy zone again: HALV $24.73 at or below $26.88')
    expect(plain('➕ TRANCHE 2 open HALV $24.00 ≤ $24.00 · thesis gate passed · €305')).toBe('Step 2 open: HALV $24.00 at or below $24.00, thesis gate passed, €305')
    expect(plain('⚠️ RISK sleeve D paused: down 25% from its peak')).toBe('Risk: Contrarian paused: down 25% from its peak')
    expect(plain('\u{1F50E} THESIS CHECK HALV · guidance cut')).toBe('Thesis check: HALV, guidance cut')
    expect(plain('\u{1F3AF} TARGET KESW $48.85 → $43.96 · 10-Q to 30 Sep')).toBe('New sell point: KESW $48.85 to $43.96, 10-Q to 30 Sep')
  })

  it('reads the fall with the revenue multiple in words', () => {
    expect(plain('Back to its March 2021 price · revenue 2.0×')).toBe('Back to its March 2021 price, with 2 times the revenue')
    expect(plain('Under every price since May 2018 (start of data) · revenue at least 2.4×')).toBe('Under every price since May 2018 (start of data), with at least 2.4 times the revenue')
  })

  it('uses the glossary: Contrarian, step', () => {
    expect(plain('Sleeve D has no budget')).toBe('Contrarian has no budget')
    expect(plain('tranche 2 needs a price at or below the buy price $32.26')).toBe('step 2 needs a price at or below the buy price $32.26')
    expect(plain('LARGE POSITION BWHL 22% of the sleeve (limit 20%) · trim?')).toBe('Large position: BWHL 22% of Contrarian (limit 20%), trim?')
  })

  it('writes euro amounts and percents in the Hub form', () => {
    expect(plain('worst case -EUR 88, budget EUR 1,200')).toBe('worst case −€88, budget €1,200')
    expect(plain('earnings fall 6.7 % a year')).toBe('earnings fall 6.7% a year')
    expect(plain('down -5% since')).toBe('down −5% since')
    expect(plain('the 10-K to 2025-12-31')).toBe('the 10-K to 2025-12-31')
    expect(tidyAmounts('Can sleep through another 30 % drop')).toBe('Can sleep through another 30% drop')
  })

  it('knows a text that holds an amount (Present mode hides it whole)', () => {
    expect(holdsAmount('Put €500 in')).toBe(true)
    expect(holdsAmount('worst case 88 EUR')).toBe(true)
    expect(holdsAmount('bought 12 shares')).toBe(true)
    expect(holdsAmount('orders up 4 %')).toBe(false)
    expect(holdsAmount('sell point $36.63')).toBe(false)
  })

  it('leaves plain text alone, and an empty text empty', () => {
    expect(plain('The stop was hit; out as planned.')).toBe('The stop was hit; out as planned.')
    expect(plain(null)).toBe('')
  })
})

describe('word maps', () => {
  it('timing', () => {
    expect(timingWords('Mid-fall: wait')).toBe('Still falling: wait')
    expect(timingWords('After capitulation')).toBe('After a selling panic')
    expect(timingWords('Double bottom')).toBe('Bounced twice off a low')
    expect(timingWords('Something new')).toBe('Something new')
    expect(timingWords(null)).toBeNull()
    expect(timingWaits('Mid-fall: wait')).toBe(true)
    expect(timingWaits('Double bottom')).toBe(false)
  })

  it('the budget hint, the setup note and the pause', () => {
    expect(budgetHint('Budget is EUR 5,000, cash rows add up to EUR 4,000')).toEqual({ budget: 5000, recorded: 4000 })
    expect(budgetHint('something else')).toBeNull()
    expect(setupNote("Set the sleeve's budget to see cash, sizes and risk checks.")).toEqual({
      text: 'No budget set for Contrarian, so cash, sizes and risk checks are off.',
      budget: true,
    })
    expect(setupNote('Another note')).toEqual({ text: 'Contrarian has a setup note on the server.', budget: false })
    expect(setupNote(null)).toBeNull()
    expect(pausedWords('down 25% from its peak: no new buys until `risk reset D`')).toBe(
      'Contrarian is paused: down 25% from its peak. New buys wait until you restart it.',
    )
    expect(pausedWords('down 25 % from its peak')).toBe('Contrarian is paused: down 25% from its peak. New buys wait until you restart it.')
    expect(pausedWords(null)).toBe('Contrarian is paused. New buys wait until you restart it.')
  })

  it('the scanner', () => {
    const now = new Date(2026, 11, 2, 18, 0)
    expect(scannerLook('late')).toEqual({ label: 'Late', state: 'warning' })
    expect(scannerLook('idle')).toEqual({ label: 'Not run yet', state: 'scheduled' })
    expect(scannerLook('failing')).toEqual({ label: 'Failing', state: 'error' })
    expect(scannerLook('ok')).toEqual({ label: 'OK', state: 'ok' })
    const utc = new Date(Date.UTC(2025, 10, 21, 7, 12))
    const local = `${String(utc.getHours()).padStart(2, '0')}:${String(utc.getMinutes()).padStart(2, '0')}`
    expect(scannedSentence('Scanned 1842 companies · daily scan 2025-11-21 07:12 UTC', now)).toBe(`Scanned 1,842 companies on ${utc.getDate()} Nov 2025 at ${local}`)
    expect(scannedSentence('Scanned 0 companies', now)).toBe('No companies scanned yet')
    expect(scannedSentence('Scanned 35 companies', now)).toBe('Scanned 35 companies')
    expect(sourceName('api.gdeltproject.org')).toBe('News search')
    expect(sourceName('example.org')).toBe('example.org')
    expect(alertStatus('pending')).toBe('Waiting to send')
    expect(alertStatus('pending', 3)).toBe('3 tries')
    expect(alertStatus('sent')).toBe('Sent')
    expect(alertStatus('failed')).toBe("Couldn't send")
    expect(runCounts({ companies: 1842, gems: 6, note: 'x' })).toBe('1,842 companies, 6 in the buy zone')
  })

  it('no fair value', () => {
    expect(notValuedShort('not_valued:losses')).toBe('No fair value: losses')
    expect(notValuedShort('not_valued:data')).toBe('No fair value: figures missing')
    expect(notValuedShort('valued')).toBeNull()
    expect(notValuedSentence(['revenue for 2022'], 'not_valued')).toBe('No fair value yet: revenue for 2022 is missing from the filings.')
    expect(notValuedSentence(['revenue for 2022', 'debt for 2023'], 'not_valued')).toBe('No fair value yet: revenue for 2022 and debt for 2023 are missing from the filings.')
    expect(notValuedSentence([], 'not_valued')).toBe('No fair value yet: the company makes losses.')
  })

  it('the screen: plain names and values, never a raw number', () => {
    expect(criterionWords({ id: 'C1', name: 'Crashed', value: 0.62, threshold: 0.4 })).toEqual({ name: 'Price fell a lot', result: 'down 62%', needs: 'down 40% or more' })
    expect(criterionWords({ id: 'C5', name: 'Debt manageable', value: 0.84, threshold: 2.5 })).toEqual({
      name: 'Debt manageable',
      result: '0.8 years of operating profit',
      needs: '2.5 years or less',
    })
    expect(criterionWords({ id: 'C5', name: 'Debt manageable', value: null, threshold: 2.5, note: 'net cash' }).result).toBe('Net cash')
    expect(criterionWords({ id: 'C11', name: 'Valued', value: 1, threshold: 1 }).result).toBe('Yes')
    expect(evidenceLines('C1 Crashed: pass (0.62); C2 Revenue still growing: fail (0.01)')).toEqual([
      'Price fell a lot: passes (down 62%)',
      'Revenue still growing: does not pass (1% a year)',
    ])
    expect(evidenceLines('')).toEqual([])
  })
})
