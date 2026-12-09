// The Home widget "Contrarian": one request (`GET /holdings`), the value
// with the cash weight and the profit or loss, then up to 5 holdings (sell signals first, then nearest
// to the sell point) and "N more". Core draws the cell and its head (icon, title, link); the kit's
// `Widget` draws loading, error and empty. Its own lazy chunk: it imports no screen and not the app.
import { Delta, MetaList, Meter, Money, Row, Rows, Stat, TextLink, Widget } from '@homehub/sdk'
import { useHoldings } from './api'
import { Eur, StatusBadge, stageChip } from './blocks'
import { count, pct, plural, toGo, weight } from './format'
import type { HoldingRow, Sleeve } from './types'

const ROOT = '/trading/contrarian'
const MAX = 5

/** Sell signals on top, then the lowest distance to the sell point. */
export function widgetOrder(rows: HoldingRow[]): HoldingRow[] {
  const far = (r: HoldingRow) => r.to_sell_pct ?? Number.POSITIVE_INFINITY
  return [...rows].sort((a, b) => Number(b.stage === 'sell_signal') - Number(a.stage === 'sell_signal') || far(a) - far(b))
}

/** "+€392 (+50.0%)": a gain up in the `in` tone, a loss down in the neutral tone (never red). */
function ProfitOrLoss({ sleeve }: { sleeve: Sleeve }) {
  const eur = sleeve.pnl_eur ?? 0
  const share = sleeve.pnl_pct === null ? '' : ` (${pct(sleeve.pnl_pct)})`
  return (
    <Delta direction={eur > 0 ? 'up' : eur < 0 ? 'down' : 'flat'} tone={eur > 0 ? 'in' : 'neutral'}>
      <Money amount={eur} whole sign={eur > 0 ? 'always' : 'auto'} />
      {share}
    </Delta>
  )
}

function HoldingLine({ row }: { row: HoldingRow }) {
  const signal = row.stage === 'sell_signal'
  const gain = row.pnl_pct !== null && row.pnl_pct > 0
  const left = !row.price ? 'No price yet' : row.sell_point === null ? 'No sell point yet' : toGo(row.to_sell_pct)
  const distance = signal ? <StatusBadge kind={stageChip(row.stage, row.signal) ?? 'sell_point'} /> : left
  const meter = !signal && row.price && row.sell_point !== null
  return (
    <Row
      data-testid="widget-row"
      href={`${ROOT}/company/${encodeURIComponent(row.company.symbol)}`}
      title={<span className="block truncate">{row.company.name}</span>}
      // One width for every value, so the meters under the names end in one line.
      value={row.pnl_pct === null ? undefined : <span className={gain ? 'inline-block min-w-18 text-right text-in-ink' : 'inline-block min-w-18 text-right text-fg'}>{pct(row.pnl_pct)}</span>}
      description={<MetaList items={[row.price ? `Weight ${weight(row.weight)}` : null, distance]} />}
      below={
        meter ? (
          <Meter
            thin
            value={Math.min(Math.max(row.progress ?? 0, 0), 1)}
            max={1}
            label={`${row.company.symbol}, to the sell point`}
            labelHidden
            valueHidden
            valueText={left}
          />
        ) : undefined
      }
    />
  )
}

export default function ContrarianWidget() {
  const holdings = useHoldings()
  const data = holdings.data
  const rows = data?.rows ?? []
  const loading = holdings.isLoading
  const shown = widgetOrder(rows).slice(0, MAX)
  const more = rows.length - shown.length
  return (
    <Widget
      data-testid="contrarian-widget"
      data-first-load={loading ? '' : undefined}
      aside={rows.length > 0 ? plural(rows.length, 'holding') : undefined}
      loading={loading}
      error={holdings.isError ? { title: "Couldn't load holdings", onRetry: () => void holdings.refetch() } : undefined}
      empty={data && rows.length === 0 ? { title: 'No holdings yet', action: { label: 'Open Contrarian', to: ROOT } } : undefined}
    >
      {data && rows.length > 0 ? (
        <>
          <Stat
            size="md"
            label="Value"
            value={<Eur value={data.sleeve.value_eur} whole />}
            note={<MetaList items={[data.sleeve.has_budget ? `Cash ${weight(data.sleeve.cash_weight)}` : 'Cash not set', data.sleeve.pnl_eur !== null ? <ProfitOrLoss key="pnl" sleeve={data.sleeve} /> : null]} />}
            data-testid="widget-summary"
          />
          <Rows aria-label="Holdings">
            {shown.map((r) => (
              <HoldingLine key={r.position_id} row={r} />
            ))}
          </Rows>
          {more > 0 ? (
            <TextLink to={ROOT} standalone className="self-start">
              {count(more)} more
            </TextLink>
          ) : null}
        </>
      ) : null}
    </Widget>
  )
}
