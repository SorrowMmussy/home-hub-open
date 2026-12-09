// Style "globe": the globe crawler. A wireframe globe with a red core
// on twenty thin tentacles; each foot latches onto a dot of the cluster, and on a move the tentacles
// stretch between the two clusters and let go in a ripple. It is the first
// style (`order` below every other: the first style is the page's default).
import type { SpiderVariant } from '../types'
import { GlobeCrawler } from './creature'

const globe: SpiderVariant = {
  id: 'globe',
  name: 'Globe crawler',
  description: 'A wireframe globe on twenty tentacles: feet latch onto dots, stretch between clusters, let go in a ripple.',
  order: -10,
  createSpider: (ctx) => new GlobeCrawler(ctx),
}

export default globe
