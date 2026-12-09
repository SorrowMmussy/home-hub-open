// Browser storage of the Trading UI (Holdings' attention row, the Spider page's view settings).
// Kept per signed-in person through the SDK: keys are `hub:u<id>:trading:<name>`, so two people on
// one device never share them. The names are the old ones; the old shared keys are no longer read.
import { userStorage } from '@homehub/sdk'

export const tradingStorage = userStorage('trading')
