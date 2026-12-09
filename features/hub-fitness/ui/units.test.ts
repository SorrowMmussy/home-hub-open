// Number and unit formatting.
import { describe, expect, it } from 'vitest'
import { LEVEL_WORDS, MINUS, amountText, approx, bodyKg, clock, displayAmount, formatAmount, grams, int, kcal, levelWord, load, minutes, money, packLine, parseDecimal, rate, roundTo } from './units'

describe('the training level', () => {
  it('says Beginner, Intermediate, Advanced for the stored values', () => {
    expect(levelWord('new')).toBe('Beginner')
    expect(levelWord('some')).toBe('Intermediate')
    expect(levelWord('experienced')).toBe('Advanced')
    expect(Object.keys(LEVEL_WORDS)).toEqual(['new', 'some', 'experienced'])
  })
})

describe('numbers (5.4)', () => {
  it('rounds kcal to 10 with an en-GB thousands comma', () => {
    expect(kcal(2346)).toBe('2,350 kcal')
    expect(kcal(1314)).toBe('1,310 kcal')
    expect(kcal(5)).toBe('10 kcal')
  })
  it('uses the real minus sign', () => {
    expect(int(-473)).toBe(`${MINUS}473`)
    expect(rate(-0.43)).toBe(`${MINUS}0.4 kg a week`)
    expect(rate(0.2)).toBe('+0.2 kg a week')
    expect(money(-4)).toBe(`${MINUS}€4.00`)
  })
  it('shows grams whole, body weight with one decimal, loads without a trailing .0', () => {
    expect(grams(170.4)).toBe('170 g')
    expect(bodyKg(85.6)).toBe('85.6 kg')
    expect(bodyKg(86)).toBe('86.0 kg')
    expect(load(82.5)).toBe('82.5')
    expect(load(80)).toBe('80')
  })
  it('puts € first, with cents or whole euros, and ≈ on estimates only', () => {
    expect(money(47.8)).toBe('€47.80')
    expect(money(52.49, false)).toBe('€52')
    expect(money(52.5, false)).toBe('€53')
    expect(approx(7.49)).toBe('≈ €7.49')
    expect(approx(7.29, false)).toBe('€7.29')
  })
  it('rounds half up like the backend', () => {
    expect(roundTo(2345, 10)).toBe(2350)
    expect(roundTo(2344.9, 10)).toBe(2340)
  })
})

describe('amounts (6.1)', () => {
  it('rounds scaled amounts by band', () => {
    expect(displayAmount(7.4, 'g')).toBe(7)
    expect(displayAmount(42, 'g')).toBe(40)
    expect(displayAmount(43, 'g')).toBe(45)
    expect(displayAmount(653, 'g')).toBe(650)
    expect(displayAmount(1234, 'g')).toBe(1250)
    expect(displayAmount(2.4, 'pcs')).toBe(2)
    expect(displayAmount(0.3, 'pcs')).toBe(1)
  })
  it('writes units the way the shelf does', () => {
    expect(formatAmount(850, 'g')).toBe('850 g')
    expect(formatAmount(1200, 'g')).toBe('1.2 kg')
    expect(formatAmount(1000, 'g')).toBe('1 kg')
    expect(formatAmount(1500, 'ml')).toBe('1.5 l')
    expect(formatAmount(3, 'pcs')).toBe('3 pcs')
    expect(formatAmount(1, 'pcs')).toBe('1 pc')
    expect(amountText(2, 'g', 'salt')).toBe('to taste')
    expect(amountText(5, 'g', 'salt')).toBe('5 g')
  })
  it('writes packs as count × size', () => {
    expect(packLine([{ amount: 400, count: 2, label: '400 g' }], 'g')).toBe('2 × 400 g')
    expect(packLine([{ amount: 1000, count: 1, label: '' }], 'g')).toBe('1 × 1 kg')
  })
})

describe('time and input', () => {
  it('formats minutes and the timer', () => {
    expect(minutes(25)).toBe('25 min')
    expect(minutes(70)).toBe('1 h 10 min')
    expect(clock(102)).toBe('1:42')
    expect(clock(4.2)).toBe('0:05')
  })
  it('accepts a comma or a dot', () => {
    expect(parseDecimal('2,19')).toBe(2.19)
    expect(parseDecimal(' 85.6 ')).toBe(85.6)
    expect(parseDecimal('2,1,9')).toBeUndefined()
    expect(parseDecimal('abc')).toBeUndefined()
  })
})
