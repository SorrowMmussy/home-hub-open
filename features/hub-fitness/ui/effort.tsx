// "How hard was it?": one
// optional answer, 1 to 10, no preset: the kit's Scale. Ten boxes in one row from 768, two rows of
// five below, 44 px on touch. Skipping costs no tap: nothing is chosen until the member taps
// a number, and a second tap on it takes it back.
import { Notice, Scale, SheetSection } from '@homehub/sdk'
import { useSetRpe } from './hooks'
import type { Workout } from './types'

/** Session RPE words (Foster's CR-10 scale, the anchors only), lower case: the kit names a box
 *  with the word as written ("7 of 10, very hard"). */
export const EFFORT_WORDS: Record<number, string> = { 1: 'very easy', 3: 'moderate', 5: 'hard', 7: 'very hard', 10: 'as hard as it gets' }

/** A box's name: "7 of 10, very hard", "8 of 10" (the kit's Scale writes the same). */
export function effortLabel(n: number): string {
  const word = EFFORT_WORDS[n]
  return word ? `${n} of 10, ${word}` : `${n} of 10`
}

/** Ten boxes in a radio group; tapping the chosen one again takes the answer back. */
export function EffortPicker({ value, onChange, label = 'How hard was it?' }: { value: number | null; onChange: (v: number | null) => void; label?: string }) {
  return (
    <div data-testid="effort">
      <Scale
        label={label}
        optional
        min={1}
        max={10}
        value={value}
        onValueChange={onChange}
        clearable
        labels={EFFORT_WORDS}
        optionProps={(n) => ({ 'data-testid': `effort-${n}` })}
      />
    </div>
  )
}

/** The answer on a session after the fact (a bot session, or one finished without it):
 *  saved at once, rolled back on error. */
export function EffortRow({ w }: { w: Workout }) {
  const save = useSetRpe(w.id)
  return (
    <SheetSection data-testid="effort-row" aria-label="How hard was it?">
      <div className="flex flex-col gap-3">
        <EffortPicker value={w.rpe ?? null} onChange={(v) => save.mutate(v)} />
        {save.isError && <Notice tone="out">Couldn&apos;t save. Changed back.</Notice>}
      </div>
    </SheetSection>
  )
}
