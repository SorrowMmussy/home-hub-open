import { Section, SectionHeader, Sheet, SheetSection, TextLink, cn, focusRingInset } from '@homehub/sdk'
import * as React from 'react'
import { useLocation } from 'react-router-dom'

/*
 * The frame of the kit gallery (/kit): a family is a titled section with one sheet, a sample is one
 * part of that sheet with its name, a line on what it is for, and its states side by side. Parts that
 * live on the page itself (a sheet, a page header) sit on the page background instead, because a sheet
 * never sits on a sheet. Every family and sample has an `id`, so `/kit#data-table` jumps to it.
 */

/** The families, in the order the gallery shows them. */
export const FAMILIES = [
  { id: 'tokens', title: 'Tokens' },
  { id: 'page-structure', title: 'Page structure' },
  { id: 'text-and-data', title: 'Text and data' },
  { id: 'actions', title: 'Actions' },
  { id: 'forms', title: 'Forms' },
  { id: 'feedback', title: 'Feedback' },
  { id: 'home-widgets', title: 'Home widgets' },
  { id: 'charts', title: 'Charts' },
] as const

export type FamilyId = (typeof FAMILIES)[number]['id']

/** One family of the kit: a section with an `h2` that a link can jump to. */
export function Family({ id, aside, children }: { id: FamilyId; aside?: React.ReactNode; children: React.ReactNode }) {
  const title = FAMILIES.find((family) => family.id === id)?.title ?? id
  return (
    <Section id={id} title={title} aside={aside}>
      {children}
    </Section>
  )
}

type SampleProps = {
  /** The anchor: `/kit#<id>`. */
  id: string
  title: string
  /** What it is and when to use it, in a sentence or two (the words of the kit's doc comments). */
  about?: React.ReactNode
  children: React.ReactNode
}

/** One part of the kit inside its family's sheet. */
export function Sample({ id, title, about, children }: SampleProps) {
  return (
    <SheetSection id={id} title={title}>
      {about ? <p className="max-w-2xl text-body text-fg-2">{about}</p> : null}
      <div className={cn('min-w-0', about && 'mt-6')}>{children}</div>
    </SheetSection>
  )
}

/** A part that lives on the page background (a sheet, a page header, a card): its name and words above it. */
export function PageSample({ id, title, about, children }: SampleProps) {
  return (
    <div id={id} className="flex min-w-0 flex-col gap-3 pt-3">
      <SectionHeader title={title} level={3} />
      {about ? <p className="max-w-2xl text-body text-fg-2">{about}</p> : null}
      <div className="mt-1 flex min-w-0 flex-col gap-(--grid-gap)">{children}</div>
    </div>
  )
}

const grids = { 1: 'grid-cols-1', 2: 'md:grid-cols-2', 3: 'md:grid-cols-2 xl:grid-cols-3', 4: 'sm:grid-cols-2 xl:grid-cols-4' }

/** Specimens side by side: one column on a phone, up to `columns` on a wide window. */
export function Specimens({ columns = 3, children }: { columns?: 1 | 2 | 3 | 4; children: React.ReactNode }) {
  return <div className={cn('grid min-w-0 gap-x-10 gap-y-8', grids[columns])}>{children}</div>
}

/** One state or variant, named in plain words above it. `stack` puts its pieces under each other. */
export function Specimen({
  label,
  note,
  stack,
  wide,
  children,
}: {
  label: React.ReactNode
  /** One quiet line under it: when to use it, or what to try. */
  note?: React.ReactNode
  stack?: boolean
  /** Takes the whole row of the grid. */
  wide?: boolean
  children: React.ReactNode
}) {
  return (
    <div className={cn('flex min-w-0 flex-col gap-3', wide && 'col-span-full')}>
      <p className="text-meta text-fg-2">{label}</p>
      {/* 20px between wrapped lines, so the 44px touch areas of small controls never overlap. */}
      <div className={cn('flex min-w-0', stack ? 'flex-col items-stretch gap-5' : 'flex-wrap items-center gap-x-3 gap-y-5')}>{children}</div>
      {note ? <p className="max-w-2xl text-meta text-fg-3">{note}</p> : null}
    </div>
  )
}

/**
 * A still picture of a part that may stand only once on a page (it draws the page's `h1`): it cannot be
 * focused and screen readers skip it. The live one is at the top of this page.
 */
export function Preview({ children }: { children: React.ReactNode }) {
  // `inert` as a DOM property: React 18 does not know the attribute.
  const inert = React.useCallback((node: HTMLDivElement | null) => {
    if (node) node.inert = true
  }, [])
  return (
    <div ref={inert} aria-hidden="true" data-kit-preview="" className="min-w-0">
      {children}
    </div>
  )
}

/** Opening `/kit#data-table` (or following a link to it) scrolls that sample into view. */
export function useHashScroll() {
  const { hash } = useLocation()
  React.useEffect(() => {
    if (!hash) return
    const target = document.getElementById(decodeURIComponent(hash.slice(1)))
    target?.scrollIntoView({ block: 'start' })
  }, [hash])
}

/** The family whose section is at the top of the window, for the list of families. */
function useCurrentFamily(): FamilyId {
  const [current, setCurrent] = React.useState<FamilyId>(FAMILIES[0].id)
  React.useEffect(() => {
    if (typeof IntersectionObserver === 'undefined') return
    const inView = new Map<string, boolean>()
    // A family counts while it crosses the top third of the window.
    const observer = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) inView.set(entry.target.id, entry.isIntersecting)
        const first = FAMILIES.find((family) => inView.get(family.id))
        if (first) setCurrent(first.id)
      },
      { rootMargin: '0px 0px -66% 0px' },
    )
    for (const family of FAMILIES) {
      const section = document.getElementById(family.id)
      if (section) observer.observe(section)
    }
    return () => observer.disconnect()
  }, [])
  return current
}

/**
 * The list of families. From 1024 it stands beside the gallery and stays in view; below that it is a
 * short sheet at the top, two links a row on a phone, each 44px high.
 */
export function Contents() {
  const current = useCurrentFamily()
  return (
    <>
      <div className="lg:hidden">
        <Sheet>
          <SheetSection title="On this page">
            <nav aria-label="Families of the kit">
              <ul className="grid grid-cols-2 gap-x-4 md:grid-cols-4">
                {FAMILIES.map((family) => (
                  <li key={family.id}>
                    <TextLink href={`#${family.id}`} className="min-h-11 w-full">
                      {family.title}
                    </TextLink>
                  </li>
                ))}
              </ul>
            </nav>
          </SheetSection>
        </Sheet>
      </div>
      <nav aria-label="Families of the kit" className="sticky top-8 hidden self-start lg:col-start-2 lg:row-start-1 lg:block">
        <p className="mb-2 px-3 text-meta font-medium text-fg-2">On this page</p>
        <ul className="flex flex-col gap-0.5">
          {FAMILIES.map((family) => {
            const on = current === family.id
            return (
              <li key={family.id}>
                <a
                  href={`#${family.id}`}
                  aria-current={on ? 'location' : undefined}
                  className={cn(
                    'relative flex min-h-8 items-center rounded-md px-3 text-body transition-colors hover:bg-hover touch:min-h-11',
                    // The current family: a 2px accent bar on its left edge, so it is not marked by colour alone.
                    on ? 'font-medium text-fg before:absolute before:inset-y-1.5 before:left-0 before:w-0.5 before:rounded-full before:bg-accent' : 'text-fg-2 hover:text-fg',
                    focusRingInset,
                  )}
                >
                  {family.title}
                </a>
              </li>
            )
          })}
        </ul>
      </nav>
    </>
  )
}
