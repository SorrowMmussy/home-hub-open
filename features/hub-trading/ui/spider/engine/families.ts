// Source families: the 40-odd sources are shown as a handful of clusters. One table, matched by exact
// name first and by prefix second, so a new "cnbc-something" feed lands in the right family without
// touching this file. A family is one cluster on the stage; a large one (US news) is split into two or
// three clusters of the same hue, by publisher (groupClusters).

export type FamilyId = 'us-official' | 'central-banks' | 'macro' | 'energy' | 'filings' | 'us-news' | 'world-news' | 'social' | 'other'

export type Rgb = [number, number, number]

export type Family = {
  id: FamilyId
  /** Cluster label on the stage. */
  label: string
  /** One or two words for tight places (table headers, phone). */
  short: string
  hue: Rgb
  /** Exact source names (win over every prefix). */
  names: string[]
  /** Name prefixes ("cnbc-" matches cnbc-top). */
  prefixes: string[]
}

/** Table order: the order of the panels, and the order clusters are handed to the layout in. */
export const FAMILIES: Family[] = [
  {
    id: 'us-official',
    label: 'US Fed & agencies',
    short: 'US official',
    hue: [53, 232, 211],
    names: ['fomc', 'sec-press', 'whitehouse-news'],
    prefixes: ['fed-', 'cftc-', 'sec-', 'whitehouse', 'treasury-'],
  },
  {
    id: 'central-banks',
    label: 'Central banks',
    short: 'Central banks',
    hue: [176, 148, 255],
    names: [],
    prefixes: ['ecb-', 'boe-', 'boj-', 'boc-', 'snb-', 'bis-', 'rba-', 'pboc-'],
  },
  {
    id: 'macro',
    label: 'Macro calendar',
    short: 'Macro',
    hue: [246, 178, 60],
    names: ['bea', 'fred', 'census', 'bls', 'treasury', 'ecb-meetings'],
    prefixes: [],
  },
  {
    id: 'energy',
    label: 'Energy',
    short: 'Energy',
    hue: [255, 138, 76],
    names: [],
    prefixes: ['eia-', 'opec'],
  },
  {
    id: 'filings',
    label: 'Filings',
    short: 'Filings',
    hue: [222, 236, 255],
    names: ['edgar'],
    prefixes: ['edgar-'],
  },
  {
    id: 'us-news',
    label: 'US news',
    short: 'US news',
    hue: [255, 110, 164],
    names: ['seekingalpha'],
    prefixes: ['cnbc-', 'marketwatch-', 'wsj-', 'bloomberg-', 'seekingalpha-', 'investing-', 'nyt-'],
  },
  {
    id: 'world-news',
    label: 'World news',
    short: 'World news',
    hue: [96, 190, 255],
    names: ['gdelt'],
    prefixes: ['ft-', 'bbc-', 'guardian-', 'reuters-', 'gdelt-'],
  },
  {
    id: 'social',
    label: 'Social',
    short: 'Social',
    hue: [138, 232, 128],
    names: ['reddit'],
    prefixes: ['reddit-', 'social-'],
  },
  {
    id: 'other',
    label: 'Other feeds',
    short: 'Other',
    hue: [150, 176, 186],
    names: [],
    prefixes: [],
  },
]

const BY_ID = new Map(FAMILIES.map((f) => [f.id, f]))
const EXACT = new Map(FAMILIES.flatMap((f) => f.names.map((n) => [n, f.id] as const)))
// Longest prefix first, so "ecb-meetings"-style special cases could also be expressed as prefixes.
const PREFIXES = FAMILIES.flatMap((f) => f.prefixes.map((p) => [p, f.id] as const)).sort((a, b) => b[0].length - a[0].length)

/**
 * The family of a source. Unknown names: a calendar source joins the macro calendar, anything else
 * (a custom headline feed from HUB_TRADING_FEEDS, say) goes to "Other feeds".
 */
export function familyOf(name: string, kind?: string | null): FamilyId {
  const key = name.toLowerCase()
  const exact = EXACT.get(key)
  if (exact) return exact
  for (const [prefix, id] of PREFIXES) if (key.startsWith(prefix)) return id
  return kind === 'calendar' ? 'macro' : 'other'
}

export function family(id: FamilyId): Family {
  return BY_ID.get(id) ?? (FAMILIES[FAMILIES.length - 1] as Family)
}

export type FamilyGroup = { family: Family; sources: string[] }

/** Sources grouped by family, in table order; families without a source are left out. */
export function groupByFamily(names: string[], kinds: Record<string, string | undefined> = {}): FamilyGroup[] {
  const buckets = new Map<FamilyId, string[]>()
  for (const name of names) {
    const id = familyOf(name, kinds[name])
    const list = buckets.get(id) ?? []
    if (!list.includes(name)) list.push(name)
    buckets.set(id, list)
  }
  return FAMILIES.filter((f) => buckets.has(f.id)).map((f) => ({ family: f, sources: buckets.get(f.id) ?? [] }))
}

/** One cluster on the stage: a family, or a part of a large one. */
export type ClusterGroup = {
  /** The family's id, or `family/publisher` for a part ("us-news/cnbc"). */
  id: string
  family: Family
  /** "US news · CNBC" (a whole family: its label). */
  label: string
  short: string
  sources: string[]
}

/** A family with at least this many sources is shown as several clusters. */
export const SPLIT_FROM = 8
/** About this many sources per cluster when a family is split (into 2 or 3). */
const SPLIT_SIZE = 5

/** The publisher of a source: what stands before the first dash ("cnbc-top" -> "cnbc"). */
export function publisherOf(name: string): string {
  const key = name.toLowerCase()
  const dash = key.indexOf('-')
  return dash > 0 ? key.slice(0, dash) : key
}

const publisherName = (p: string) => (p.length <= 4 ? p.toUpperCase() : p.charAt(0).toUpperCase() + p.slice(1))

/**
 * The clusters of the stage: one per family, and two or three for a large family. A split keeps a
 * publisher's feeds together: publishers go, largest first, to the part that is smallest so far, so
 * the parts come out about even and the same sources always give the same parts. A part is named
 * after its largest publisher ("CNBC", "Marketwatch +2").
 */
export function groupClusters(names: string[], kinds: Record<string, string | undefined> = {}): ClusterGroup[] {
  const out: ClusterGroup[] = []
  for (const g of groupByFamily(names, kinds)) {
    const whole: ClusterGroup = { id: g.family.id, family: g.family, label: g.family.label, short: g.family.short, sources: g.sources }
    if (g.sources.length < SPLIT_FROM) {
      out.push(whole)
      continue
    }
    const byPublisher = new Map<string, string[]>()
    for (const name of g.sources) {
      const p = publisherOf(name)
      byPublisher.set(p, [...(byPublisher.get(p) ?? []), name])
    }
    const parts = Math.min(3, Math.max(2, Math.round(g.sources.length / SPLIT_SIZE)), byPublisher.size)
    if (parts < 2) {
      out.push(whole)
      continue
    }
    const publishers = [...byPublisher.entries()].sort((a, b) => b[1].length - a[1].length || a[0].localeCompare(b[0]))
    const bins: { publishers: string[]; sources: string[] }[] = Array.from({ length: parts }, () => ({ publishers: [], sources: [] }))
    for (const [p, list] of publishers) {
      let least = bins[0] as (typeof bins)[number]
      for (const bin of bins) if (bin.sources.length < least.sources.length) least = bin
      least.publishers.push(p)
      least.sources.push(...list)
    }
    for (const bin of bins) {
      const lead = bin.publishers[0] as string
      const sub = publisherName(lead) + (bin.publishers.length > 1 ? ` +${bin.publishers.length - 1}` : '')
      // Sources keep the order they were given in.
      const sources = g.sources.filter((s) => bin.sources.includes(s))
      out.push({ id: `${g.family.id}/${lead}`, family: g.family, label: `${g.family.label} · ${sub}`, short: sub, sources })
    }
  }
  return out
}

export const rgba = (rgb: Rgb, a: number) => `rgba(${rgb[0]},${rgb[1]},${rgb[2]},${a})`
