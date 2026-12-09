import { describe, expect, it } from 'vitest'
import { MOCK_SOURCES } from '../mock'
import { FAMILIES, family, familyOf, groupByFamily, groupClusters, publisherOf } from './families'

describe('source families', () => {
  it('puts every source of a real install in its family', () => {
    const want: Record<string, string[]> = {
      'us-official': ['fomc', 'cftc-cot', 'fed-press', 'fed-speeches', 'cftc-press', 'sec-press', 'whitehouse-news'],
      'central-banks': ['ecb-press', 'boe-news', 'boe-speeches', 'boj-news', 'boc-press', 'boc-speeches', 'snb-press', 'snb-speeches', 'bis-speeches'],
      macro: ['bea', 'fred', 'treasury', 'census', 'ecb-meetings'],
      energy: ['eia-petroleum', 'eia-today', 'eia-press'],
      filings: ['edgar'],
      'us-news': [
        'cnbc-top', 'cnbc-economy', 'cnbc-finance', 'cnbc-investing', 'cnbc-earnings', 'cnbc-tech', 'marketwatch-top', 'marketwatch-bulletins',
        'wsj-markets', 'wsj-business', 'bloomberg-markets', 'seekingalpha-news', 'investing-stocks', 'nyt-business', 'nyt-economy',
      ],
      'world-news': ['ft-markets', 'bbc-business', 'guardian-business', 'gdelt'],
    }
    const groups = groupByFamily(MOCK_SOURCES, {})
    expect(MOCK_SOURCES).toHaveLength(44)
    expect(groups.map((g) => g.family.id)).toEqual(Object.keys(want))
    for (const g of groups) expect([...g.sources].sort()).toEqual([...(want[g.family.id] ?? [])].sort())
    expect(groups.reduce((n, g) => n + g.sources.length, 0)).toBe(44)
  })

  it('lets an exact name win over a prefix', () => {
    expect(familyOf('ecb-meetings')).toBe('macro')
    expect(familyOf('ecb-press')).toBe('central-banks')
    expect(familyOf('treasury')).toBe('macro')
    expect(familyOf('bls')).toBe('macro')
    expect(familyOf('BLS')).toBe('macro')
  })

  it('sorts new sources by their prefix, and unknown ones by their kind', () => {
    expect(familyOf('cnbc-crypto')).toBe('us-news')
    expect(familyOf('reddit-wallstreetbets')).toBe('social')
    expect(familyOf('eia-natgas')).toBe('energy')
    expect(familyOf('ism-report', 'calendar')).toBe('macro')
    expect(familyOf('my-custom-feed', 'news')).toBe('other')
    expect(familyOf('my-custom-feed')).toBe('other')
  })

  it('has a few families, each with its own colour, and leaves empty ones out', () => {
    expect(FAMILIES.length).toBeLessThanOrEqual(9)
    expect(new Set(FAMILIES.map((f) => f.hue.join(','))).size).toBe(FAMILIES.length)
    expect(groupByFamily(['gdelt', 'gdelt', 'bea']).map((g) => g.family.id)).toEqual(['macro', 'world-news'])
    expect(groupByFamily([])).toEqual([])
    expect(family('social').label).toBe('Social')
  })
})

describe('clusters: a family, or a part of a large one', () => {
  it('shows a small family as one cluster and splits a large one by publisher', () => {
    const clusters = groupClusters(MOCK_SOURCES)
    expect(clusters.map((c) => `${c.id} ${c.sources.length}`)).toEqual([
      'us-official 7',
      'central-banks/boc 5',
      'central-banks/boe 4',
      'macro 5',
      'energy 3',
      'filings 1',
      'us-news/cnbc 6',
      'us-news/marketwatch 5',
      'us-news/nyt 4',
      'world-news 4',
    ])
    // Every source is in exactly one cluster.
    expect(clusters.flatMap((c) => c.sources).sort()).toEqual([...MOCK_SOURCES].sort())
    // A publisher's feeds stay together.
    for (const c of clusters) {
      for (const other of clusters) {
        if (c === other) continue
        expect(c.sources.map(publisherOf).filter((p) => other.sources.map(publisherOf).includes(p) && c.family === other.family)).toEqual([])
      }
    }
  })

  it('names a part after its largest publisher, and keeps the family for the colour', () => {
    const clusters = groupClusters(MOCK_SOURCES)
    const by = (id: string) => clusters.find((c) => c.id === id)!
    expect(by('us-news/cnbc')).toMatchObject({ label: 'US news · CNBC', short: 'CNBC', family: family('us-news') })
    expect(by('us-news/marketwatch')).toMatchObject({ label: 'US news · Marketwatch +2', short: 'Marketwatch +2' })
    expect(by('macro')).toMatchObject({ label: 'Macro calendar', short: 'Macro' })
    expect(by('us-news/cnbc').sources).toEqual(['cnbc-top', 'cnbc-economy', 'cnbc-finance', 'cnbc-investing', 'cnbc-earnings', 'cnbc-tech'])
  })

  it('gives the same parts for the same sources, in any order, and does not split a family of one publisher', () => {
    const shuffled = [...MOCK_SOURCES].reverse()
    expect(groupClusters(shuffled).map((c) => [c.id, [...c.sources].sort()])).toEqual(groupClusters(MOCK_SOURCES).map((c) => [c.id, [...c.sources].sort()]))
    const cnbc = Array.from({ length: 9 }, (_, i) => `cnbc-feed${i}`)
    expect(groupClusters(cnbc).map((c) => c.id)).toEqual(['us-news'])
    expect(groupClusters(['bea', 'fred']).map((c) => c.id)).toEqual(['macro'])
    expect(groupClusters([])).toEqual([])
    expect(publisherOf('CNBC-Top')).toBe('cnbc')
    expect(publisherOf('gdelt')).toBe('gdelt')
  })
})

