// Exercise help: the picture in a fixed 2:1 box, our own steps,
// the cues, one plain video link and the picture credits. Used by the exercise page (in its
// "How to do it" disclosure) and by the logger's Menu › How to (a dialog). Nothing from YouTube
// loads in the page: the video is a plain link, opened in a new tab.
import { Button, Dialog, DialogActions, DialogClose, DialogContent, ErrorState, Facts, Row, Rows, Skeleton, SkeletonRows, TextLink } from '@homehub/sdk'
import { useState } from 'react'
import { focusDialogStart } from './blocks'
import { useCredits, useExercise } from './hooks'
import type { Credit, Credits, ExerciseDetail, ExerciseMedia } from './types'
import { int, plural } from './units'

const LICENCE_NAMES: Record<string, string> = { 'CC-BY-SA-4.0': 'CC BY-SA 4.0' }

/** "40 s", "2:15" (the bot's `render_media.length`); null when YouTube did not say. */
export function videoLength(seconds: number | null | undefined): string | null {
  if (!seconds || seconds <= 0) return null
  if (seconds < 60) return `${int(seconds)} s`
  return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, '0')}`
}

/** "Video: Nuffield Health, 40 s" (the channel is always named). */
export function videoText(v: NonNullable<ExerciseMedia['video']>): string {
  return ['Video: ' + v.channel, videoLength(v.seconds)].filter(Boolean).join(', ')
}

/** "The picture shows the dumbbell reverse lunge: the same movement." (the bot's wording). */
export function pictureNote(image: ExerciseMedia['image']): string | null {
  if (!image) return null
  if (image.of) return `The picture shows the ${image.of.name_en.toLowerCase()}: the same movement.`
  if (image.shows) return `The picture shows it ${image.shows}.`
  return null
}

/** The file name a picture's URL ends in (the credits are keyed by it). */
function fileOf(url: string): string {
  return url.split('/').pop() ?? url
}

/**
 * The picture, start on the left and end on the right, in a box of a fixed 2:1 shape: the box has
 * its size before the picture loads and when there is none, so nothing below it moves.
 */
export function PictureBox({ image, loading = false }: { image: ExerciseMedia['image'] | undefined; loading?: boolean }) {
  return (
    <div className="relative aspect-[2/1] w-full overflow-hidden rounded-lg border border-line bg-surface-2" data-testid="picture-box">
      {loading ? (
        <Skeleton className="absolute inset-0 rounded-none" />
      ) : image ? (
        // Line drawings on white: the same in every theme (the drawing is the licensed work).
        <img src={image.url} alt={image.alt} width={image.w} height={image.h} loading="lazy" decoding="async" className="absolute inset-0 size-full object-contain" />
      ) : (
        <p className="absolute inset-0 flex items-center justify-center px-4 text-center text-meta text-fg-2">No picture for this exercise yet.</p>
      )}
    </div>
  )
}

/** A plain link: opens YouTube in a new tab, sends no referrer. */
export function VideoLink({ video }: { video: NonNullable<ExerciseMedia['video']> }) {
  return (
    <TextLink href={video.url} external standalone rel="noopener noreferrer" title={video.title} aria-label={`${videoText(video)}: ${video.title}`} data-testid="video-link">
      {videoText(video)}
    </TextLink>
  )
}

/** The steps as a numbered list, then the cues ("Keep in mind"). */
export function StepsAndCues({ steps, cues }: { steps: string[]; cues: string[] }) {
  return (
    <div className="flex flex-col gap-3 text-body text-fg">
      {steps.length > 0 && (
        <ol className="flex list-decimal flex-col gap-1 pl-5" data-testid="steps">
          {steps.map((s) => (
            <li key={s}>{s}</li>
          ))}
        </ol>
      )}
      {cues.length > 0 && (
        <div className="flex flex-col gap-1">
          <p className="text-meta font-medium text-fg-2">Keep in mind</p>
          <ul className="flex list-disc flex-col gap-1 pl-5 text-meta text-fg-2" data-testid="cues">
            {cues.map((c) => (
              <li key={c}>{c}</li>
            ))}
          </ul>
        </div>
      )}
    </div>
  )
}

/** The line under the picture: what it shows (or how to read it), and the credits button. */
export function PictureLine({ media, onCredits }: { media: ExerciseMedia | null | undefined; onCredits: () => void }) {
  const note = pictureNote(media?.image ?? null)
  return (
    <div className="flex min-h-9 flex-wrap items-center justify-between gap-x-3">
      <p className="min-w-0 flex-1 text-meta text-fg-2">{note ?? (media?.image ? 'Start on the left, end on the right.' : ' ')}</p>
      {media?.image && (
        <Button size="sm" variant="ghost" onClick={onCredits}>
          Picture credits
        </Button>
      )}
    </div>
  )
}

/* --------------------------------------------------------------------- credits */

/** `github.com/owner/repo` of a source link (the project, not one file), as the bot writes it. */
export function projectOf(url: string): string {
  try {
    const u = new URL(url)
    return [u.hostname, ...u.pathname.split('/').filter(Boolean).slice(0, 2)].join('/')
  } catch {
    return url
  }
}

/** One line per author and project, most pictures first (the bot's `/credits`). */
export function authors(items: Credit[]): { author: string; project: string; url: string; n: number }[] {
  const by = new Map<string, { author: string; project: string; url: string; n: number }>()
  for (const r of items) {
    const project = projectOf(r.source_url)
    const key = `${r.author}|${project}`
    const row = by.get(key) ?? { author: r.author, project, url: `https://${project}`, n: 0 }
    row.n += 1
    by.set(key, row)
  }
  return [...by.values()].sort((a, b) => b.n - a.n || a.author.localeCompare(b.author))
}

/** A link out of the Hub that sends no referrer. */
function Out({ href, children }: { href: string; children: string }) {
  return (
    <TextLink href={href} external rel="noopener noreferrer">
      {children}
    </TextLink>
  )
}

/** Where a picture comes from: its source, the drawing it was traced from, and the licence. */
function CreditLinks({ r }: { r: Credit }) {
  return (
    <span className="flex flex-wrap gap-x-4 gap-y-1">
      <Out href={r.source_url}>Source</Out>
      {r.after_url && <Out href={r.after_url}>Traced from</Out>}
      <Out href={r.licence_url}>{LICENCE_NAMES[r.licence] ?? r.licence}</Out>
    </span>
  )
}

function CreditsBody({ data, file }: { data: Credits; file: string | null }) {
  const [all, setAll] = useState(false)
  const mine = file ? data.items.find((r) => r.file === file) : undefined
  return (
    <div className="flex flex-col gap-6">
      {mine && (
        <section aria-labelledby="credit-this-heading" className="flex flex-col gap-3">
          <h3 id="credit-this-heading" className="text-body font-semibold text-fg">
            This picture
          </h3>
          <Facts
            data-testid="credit-this"
            items={[
              { label: 'Picture', value: `“${mine.title}” by ${mine.author}` },
              { label: 'Links', value: <CreditLinks r={mine} /> },
              { label: 'Changes', value: mine.changes },
            ]}
          />
        </section>
      )}
      <section aria-labelledby="credit-all-heading" className="flex flex-col gap-3">
        <h3 id="credit-all-heading" className="text-body font-semibold text-fg">
          All {plural(data.items.length, 'picture')}
        </h3>
        <Rows aria-label="All authors">
          {authors(data.items).map((a) => (
            <Row key={`${a.author}|${a.project}`} title={a.author} description={<Out href={a.url}>{a.project}</Out>} value={plural(a.n, 'picture')} />
          ))}
        </Rows>
        <p className="text-meta text-fg-2">
          Licence: <Out href={data.licence_url}>CC BY-SA 4.0</Out>. Changed by us: two frames drawn dark on white, cropped and set side by side. The changed pictures stay under the same licence.
        </p>
        <p className="text-meta text-fg-2">Steps and names are our own words. Video links open YouTube; nothing is sent to YouTube unless you tap one.</p>
        <div>
          <Button size="sm" variant="ghost" aria-expanded={all} onClick={() => setAll(!all)}>
            {all ? 'Hide every picture' : 'Show every picture'}
          </Button>
        </div>
        {all && (
          <Rows data-testid="credit-list" aria-label="Every picture">
            {data.items.map((r) => (
              <li key={r.file} className="flex flex-col gap-1 py-2 text-meta text-fg-2">
                <span className="text-body text-fg">
                  “{r.title}” by {r.author}
                </span>
                <CreditLinks r={r} />
                <span>Changes: {r.changes}</span>
              </li>
            ))}
          </Rows>
        )}
      </section>
    </div>
  )
}

/** "Picture credits" (`GET /catalog/credits`, loaded when it opens): this picture first, then all. */
export function CreditsDialog({ open, onClose, image }: { open: boolean; onClose: () => void; image: ExerciseMedia['image'] | undefined }) {
  const credits = useCredits(open)
  return (
    <Dialog open={open} onOpenChange={(o) => !o && onClose()}>
      {open && (
        // Opens on its heading: the first controls are links out of the Hub.
        <DialogContent title="Picture credits" size="md" onOpenAutoFocus={(e) => focusDialogStart(e)}>
          {credits.isError ? (
            <ErrorState title="Couldn't load the credits." onRetry={() => void credits.refetch()} />
          ) : !credits.data ? (
            <SkeletonRows count={6} />
          ) : (
            <CreditsBody data={credits.data} file={image ? fileOf(image.url) : null} />
          )}
          <DialogActions>
            <DialogClose asChild>
              <Button variant="secondary">Close</Button>
            </DialogClose>
          </DialogActions>
        </DialogContent>
      )}
    </Dialog>
  )
}

/* ------------------------------------------------------------ the whole block */

/** Picture, its line, the steps and cues, the video link: the logger's "How to" dialog body. */
export function HowToBody({ detail }: { detail: ExerciseDetail }) {
  const [credits, setCredits] = useState(false)
  const m = detail.media
  return (
    <div className="flex flex-col gap-3" data-testid="how-to">
      <div className="flex flex-col gap-1">
        <PictureBox image={m?.image} />
        <PictureLine media={m} onCredits={() => setCredits(true)} />
      </div>
      <StepsAndCues steps={m?.steps ?? []} cues={detail.exercise.cues} />
      {m?.video && (
        <div>
          <VideoLink video={m.video} />
        </div>
      )}
      <CreditsDialog open={credits} onClose={() => setCredits(false)} image={m?.image} />
    </div>
  )
}

/** Menu › How to in the logger: the same block as the exercise page, in a dialog. */
export function HowToDialog({ exerciseId, name, open, onClose }: { exerciseId: string; name: string; open: boolean; onClose: () => void }) {
  return (
    <Dialog open={open} onOpenChange={(o) => !o && onClose()}>
      {open && (
        <DialogContent title={`How to: ${name}`} size="md" onOpenAutoFocus={(e) => focusDialogStart(e)}>
          <HowToLoader exerciseId={exerciseId} />
          <DialogActions>
            <DialogClose asChild>
              <Button variant="secondary">Close</Button>
            </DialogClose>
          </DialogActions>
        </DialogContent>
      )}
    </Dialog>
  )
}

function HowToLoader({ exerciseId }: { exerciseId: string }) {
  const detail = useExercise(exerciseId)
  if (detail.isError) return <ErrorState title="Couldn't load how to do it." onRetry={() => void detail.refetch()} />
  if (!detail.data)
    return (
      <div className="flex flex-col gap-3" aria-busy="true" aria-label="Loading how to do it">
        <PictureBox image={undefined} loading />
        <SkeletonRows count={4} />
      </div>
    )
  return <HowToBody detail={detail.data} />
}
