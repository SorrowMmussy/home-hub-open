// One thing to buy, in the Today section and on the Shopping list. A kit `Row` cannot hold it: the
// title opens the day's editor while the row also carries a link and a button.
import { Badge, Button, Money, TextLink, cn, focusRing } from '@homehub/sdk'
import type { ReactNode } from 'react'
import type { GiftLine } from './api'
import { buyByLabel, giftRef, giftRefInline } from './lib'

/** "by 3 Dec": a warning badge once the date has come (`due`), quiet text before that. */
export function BuyBy({ date, due, className }: { date: string; due: boolean; className?: string }) {
  const words = buyByLabel(date)
  return due ? (
    <Badge state="warning" data-due="true" data-buy-by="" className={className}>
      {words}
    </Badge>
  ) : (
    <span data-buy-by="" className={cn('text-micro tabular-nums text-fg-3', className)}>
      {words}
    </span>
  )
}

export type BuyRowProps = {
  line: Pick<GiftLine, 'day' | 'gift_name' | 'price_cents' | 'link_url' | 'buy_by'>
  currency: string
  /** One quiet line under the title: the shop, or the day and how it is bought. */
  description?: ReactNode
  /** The buy-by date has come: it shows as a warning badge. */
  due: boolean
  /** Leave the buy-by out (a gift that is ordered already). */
  noBuyBy?: boolean
  /** "Mark bought", "Mark ordered", "Mark arrived". */
  mark: string
  busy?: boolean
  disabled?: boolean
  onMark: () => void
  onOpen: () => void
}

export function BuyRow({ line, currency, description, due, noBuyBy, mark, busy, disabled, onMark, onOpen }: BuyRowProps) {
  const name = giftRefInline(line)
  return (
    <li data-day={line.day} className="flex min-h-12 flex-col gap-2 py-2.5 md:flex-row md:items-center md:gap-4">
      <div className="min-w-0 flex-1">
        <button
          type="button"
          onClick={onOpen}
          className={cn(
            'cursor-pointer rounded-sm text-left text-body font-medium wrap-break-word text-fg underline-offset-3 hover:underline',
            focusRing,
          )}
        >
          {giftRef(line)}
        </button>
        {description ? <p className="text-meta wrap-break-word text-fg-3">{description}</p> : null}
      </div>
      {/* On a wide screen the parts sit in columns, so they line up from row to row; on a phone they
          wrap on one line under the title, with no gap where a part is missing. */}
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2 md:shrink-0 md:flex-nowrap">
        {noBuyBy ? null : (
          <span className="md:flex md:w-24 md:justify-end">
            <BuyBy date={line.buy_by} due={due} />
          </span>
        )}
        {line.link_url ? (
          <span className="md:w-12">
            <TextLink href={line.link_url} external standalone aria-label={`Open the link for ${name}`} className="text-meta">
              Link
            </TextLink>
          </span>
        ) : (
          <span aria-hidden="true" className="hidden md:block md:w-12" />
        )}
        {line.price_cents !== null ? (
          <span className="text-body tabular-nums text-fg md:w-18 md:text-right">
            <Money cents={line.price_cents} currency={currency} />
          </span>
        ) : (
          <span aria-hidden="true" className="hidden md:block md:w-18" />
        )}
        <Button
          size="sm"
          variant="secondary"
          loading={busy}
          disabled={disabled}
          onClick={onMark}
          aria-label={`${mark}, ${name}`}
          className="md:min-w-28"
        >
          {mark}
        </Button>
      </div>
    </li>
  )
}
