import { Page, PresentToggle, usePageTitle } from '@homehub/sdk'
import { ActionsFamily } from '../kit/actions'
import { ChartsFamily } from '../kit/charts'
import { DataFamily } from '../kit/data'
import { FeedbackFamily } from '../kit/feedback'
import { FormsFamily } from '../kit/forms'
import { Contents, useHashScroll } from '../kit/gallery'
import { StructureFamily } from '../kit/structure'
import { TokensFamily } from '../kit/tokens'
import { WidgetsFamily } from '../kit/widgets'

/**
 * The kit gallery: every kit component in every state and tone, with made-up, fixed data and no
 * requests. Not in the menu. A sample can be linked to by its anchor (`/kit#data-table`).
 */
export default function KitPage() {
  usePageTitle('Kit')
  useHashScroll()
  return (
    <Page
      title="Kit"
      subtitle="Every part of the design kit in each of its states, with made-up data. Module pages copy from here."
      actions={<PresentToggle />}
    >
      <div className="grid min-w-0 grid-cols-1 gap-(--grid-gap) lg:grid-cols-[minmax(0,1fr)_11rem] lg:gap-x-8">
        <Contents />
        <div className="flex min-w-0 flex-col gap-(--grid-gap) lg:col-start-1 lg:row-start-1">
          <TokensFamily />
          <StructureFamily />
          <DataFamily />
          <ActionsFamily />
          <FormsFamily />
          <FeedbackFamily />
          <WidgetsFamily />
          <ChartsFamily />
        </div>
      </div>
    </Page>
  )
}
