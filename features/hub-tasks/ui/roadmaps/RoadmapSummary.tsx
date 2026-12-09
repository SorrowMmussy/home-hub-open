// Home widget "Roadmaps": up to three projects that are not finished, the one seen last first, then
// those with the most left; each with how far it is and what comes next.
import { Meter, TextLink, Widget, useWidgetSpace } from '@homehub/sdk'
import { countLabel, lastProject, useRoadmaps, widgetProject, type ProjectSummary } from './api'

const SHOWN = 3

/** Not finished; the remembered ones first, then by most left. */
export function widgetProjects(projects: readonly ProjectSummary[], first: readonly (string | null)[]): ProjectSummary[] {
  const active = projects.filter((p) => !p.archived && (p.progress.total === 0 || p.progress.done < p.progress.total))
  const rank = (p: ProjectSummary) => {
    const at = first.indexOf(p.slug)
    return at < 0 ? first.length : at
  }
  const left = (p: ProjectSummary) => p.progress.total - p.progress.done
  return [...active].sort((a, b) => rank(a) - rank(b) || left(b) - left(a) || a.name.localeCompare(b.name))
}

export default function RoadmapSummary() {
  const space = useWidgetSpace()
  const list = useRoadmaps(space)
  const projects = widgetProjects(list.data ?? [], [widgetProject.get(), lastProject.get()])
  return (
    <Widget
      aside={projects.length > 0 ? `${projects.length} active` : undefined}
      loading={list.isPending}
      error={list.isError ? { title: "Couldn't load the roadmaps", onRetry: () => void list.refetch() } : undefined}
      empty={list.data && projects.length === 0 ? { title: list.data.length === 0 ? 'No roadmaps yet.' : 'Every roadmap is done.' } : undefined}
    >
      <ul aria-label="Roadmaps" className="flex flex-col gap-4">
        {projects.slice(0, SHOWN).map((p) => (
          <li key={p.slug} data-project={p.slug} className="flex flex-col gap-1.5">
            <div className="flex items-baseline justify-between gap-3">
              <TextLink to={`/tasks/roadmaps/${p.slug}`} standalone className="min-w-0 wrap-break-word text-fg">
                {p.name}
              </TextLink>
              <span className="shrink-0 text-meta text-fg-2 tabular-nums">
                {p.progress.done} of {p.progress.total}
              </span>
            </div>
            <Meter label={p.name} labelHidden valueHidden value={p.progress.done} max={Math.max(1, p.progress.total)} valueText={countLabel(p.progress)} thin tone="accent" />
            {p.next ? <p className="text-meta wrap-break-word text-fg-3">Next: {p.next}</p> : null}
          </li>
        ))}
      </ul>
    </Widget>
  )
}
