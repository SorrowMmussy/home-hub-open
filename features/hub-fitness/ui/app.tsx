// Everything under /fitness: the frame and its screens. Its own chunk (index.tsx loads it lazily),
// so the Hub's first load does not carry the Fitness screens.
import { ExercisePage } from './exercise'
import { FitnessFrame, type Screens } from './frame'
import { LoggerPage } from './logger'
import { MealsPage } from './meals'
import { ProfilePage } from './profile'
import { ProgressPage } from './progress'
import { RecipePage, RecipesPage } from './recipes'
import { SetupPage } from './setup'
import { ShoppingPage } from './shopping'
import { TodayPage } from './today'
import { WorkoutsPage } from './workouts'

export const SCREENS: Screens = {
  today: TodayPage,
  meals: MealsPage,
  recipes: RecipesPage,
  recipe: RecipePage,
  shopping: ShoppingPage,
  workouts: WorkoutsPage,
  logger: LoggerPage,
  exercise: ExercisePage,
  progress: ProgressPage,
  profile: ProfilePage,
  setup: SetupPage,
}

export function FitnessApp() {
  return <FitnessFrame screens={SCREENS} />
}

export default FitnessApp
