// News section: the stories about one company. The kind (About, Mentions,
// Filings) is one choice; tags are filters on top (several at once). A story is one link row (a new
// tab): its title, the day and the site, its tags; its menu beside the row has "Not about this company", which asks first (the API
// cannot take it back), then hides the story at once and puts it back if the save fails. Research
// notes, when there are any, sit above the stories.
import {
  Badge,
  Button,
  Chip,
  ChipGroup,
  EmptyState,
  ErrorState,
  IconButton,
  Menu,
  MenuItem,
  Row,
  Rows,
  Sheet,
  SheetSection,
  SkeletonRows,
} from '@homehub/sdk'
import { useState } from 'react'
import { useCompanyNews, useResearch, useWrite } from '../api'
import { ChangedBack, MetaLine, Refetch, useAnnounce, useStale } from '../blocks'
import { day } from '../format'
import type { CompanyDetail, NewsRow } from '../types'
import { plain } from '../words'
import { ConfirmDialog } from './parts'

type Kind = 'about' | 'mention' | 'filing'

const KINDS: { value: Kind; label: string }[] = [
  { value: 'about', label: 'About' },
  { value: 'mention', label: 'Mentions' },
  { value: 'filing', label: 'Filings' },
]

const SOURCE_WORDS: Record<string, string> = { gdelt: 'News search', filing: 'SEC filing', spider: 'News spider', rss: 'News feed' }

export function kindOf(r: NewsRow): Kind {
  if (r.origin === 'filing') return 'filing'
  return r.kind === 'about' ? 'about' : 'mention'
}

/** Where a story is from, as a site name ("reuters.com"), or "SEC 8-K" for a filing. */
export function sourceOf(r: NewsRow): string {
  if (r.origin === 'filing') return r.form ? `SEC ${r.form}` : 'SEC filing'
  try {
    return new URL(r.url).hostname.replace(/^www\./, '')
  } catch {
    return SOURCE_WORDS[r.origin] ?? plain(r.origin)
  }
}

function Research({ id }: { id: number }) {
  const research = useResearch(id)
  const rows = (research.data?.rows ?? []).filter((r) => r.text)
  if (rows.length === 0) return null
  return (
    <SheetSection title="Research notes" data-block="" data-testid="research-block">
      <Rows aria-label="Research notes">
        {rows.map((r) => (
          <Row
            key={r.id}
            title={plain(r.label)}
            description={day(r.created_at)}
            below={
              <span className="block text-body whitespace-pre-line text-fg">
                {(r.text ?? '')
                  .split('\n')
                  .map((line) => plain(line))
                  .join('\n')}
              </span>
            }
          />
        ))}
      </Rows>
    </SheetSection>
  )
}

function Story({ r, onDismiss }: { r: NewsRow; onDismiss: () => void }) {
  return (
    <Row
      href={r.url}
      external
      title={r.title}
      description={<MetaLine items={[day(r.published_at), sourceOf(r)]} />}
      below={
        r.tags.length > 0 ? (
          <span className="flex flex-wrap gap-1.5">
            {r.tags.map((t) =>
              t.severity === 'major' ? (
                <Badge key={t.tag} state="warning">
                  {plain(t.label)}
                </Badge>
              ) : (
                <Badge key={t.tag} tone="neutral">
                  {plain(t.label)}
                </Badge>
              ),
            )}
          </span>
        ) : undefined
      }
      action={
        <Menu trigger={<IconButton icon="ellipsis" size="sm" label={`More for: ${r.title}`} data-testid={`story-more-${r.id}`} />}>
          <MenuItem onSelect={onDismiss}>Not about this company</MenuItem>
        </Menu>
      }
    />
  )
}

export function NewsSection({ d }: { d: CompanyDetail }) {
  const id = d.company.id
  const symbol = d.company.symbol
  const news = useCompanyNews(id)
  const stale = useStale(news)
  const [kind, setKind] = useState<Kind>('about')
  const [tags, setTags] = useState<string[]>([])
  const [gone, setGone] = useState<number[]>([])
  const [asking, setAsking] = useState<NewsRow | null>(null)
  const [failed, setFailed] = useState(false)
  const announce = useAnnounce()
  const dismiss = useWrite<number>('POST', (n) => `/company-news/${n}/dismiss`, ['/companies', '/flags', '/proposals'])

  const rows = (news.data?.rows ?? []).filter((r) => !r.dismissed && !gone.includes(r.id))
  const inKind = rows.filter((r) => kindOf(r) === kind)
  const allTags = [...new Map(inKind.flatMap((r) => r.tags).map((t) => [t.tag, t])).values()]
  const shown = inKind.filter((r) => tags.length === 0 || r.tags.some((t) => tags.includes(t.tag)))

  const onDismiss = (r: NewsRow) => {
    setFailed(false)
    setGone((g) => [...g, r.id])
    dismiss.mutate(r.id, {
      onSuccess: () => announce(`Marked as not about ${symbol}`),
      onError: () => {
        setGone((g) => g.filter((x) => x !== r.id))
        setFailed(true)
      },
    })
  }

  let body
  if (news.isError) body = <ErrorState title="Couldn't load the stories" onRetry={() => void news.refetch()} />
  else if (!news.data) body = <SkeletonRows count={5} data-first-load="" />
  else if (shown.length === 0) {
    body =
      rows.length === 0 ? (
        <EmptyState title="No stories about this company in the last 30 days" data-testid="no-news" />
      ) : (
        <EmptyState
          title="No stories match these filters"
          data-testid="no-news"
          action={
            tags.length > 0 ? (
              <Button variant="secondary" size="sm" onClick={() => setTags([])}>
                Clear filters
              </Button>
            ) : undefined
          }
        />
      )
  } else {
    body = (
      <Refetch busy={stale}>
        <Rows aria-label="Stories" data-testid="stories">
          {shown.map((r) => (
            <Story key={r.id} r={r} onDismiss={() => setAsking(r)} />
          ))}
        </Rows>
      </Refetch>
    )
  }

  return (
    <Sheet>
      <Research id={id} />
      <SheetSection title="Stories" data-block="" data-testid="news-block">
        <div className="mb-3 flex flex-wrap items-center gap-x-4 gap-y-2">
          <ChipGroup
            type="single"
            label="Kind of story"
            value={kind}
            onValueChange={(v) => {
              if (!v) return
              setKind(v as Kind)
              setTags([])
            }}
          >
            {KINDS.map((k) => (
              <Chip key={k.value} value={k.value}>
                {k.label}
              </Chip>
            ))}
          </ChipGroup>
          {allTags.length > 0 ? (
            <ChipGroup label="Tags">
              {allTags.map((t) => (
                <Chip key={t.tag} pressed={tags.includes(t.tag)} onPressedChange={(on) => setTags((was) => (on ? [...was, t.tag] : was.filter((x) => x !== t.tag)))}>
                  {plain(t.label)}
                </Chip>
              ))}
            </ChipGroup>
          ) : null}
        </div>
        {failed ? <ChangedBack /> : null}
        {body}
      </SheetSection>
      <ConfirmDialog
        open={asking !== null}
        onOpenChange={(open) => !open && setAsking(null)}
        title={`Not about ${symbol}?`}
        description={`This story stops counting for ${symbol}. A thesis check that rests only on it closes as intact.`}
        confirm={`Not about ${symbol}`}
        onConfirm={() => asking && onDismiss(asking)}
        testId="not-about-dialog"
      />
    </Sheet>
  )
}
