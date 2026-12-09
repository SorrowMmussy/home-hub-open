// Fixtures for the UI tests: real responses of the synthetic demo seed (seed-demo) on
// 2026-11-25, trimmed. Every person, number and date here is made up.
import type { Alternative, Credits, DeviceActivity, ExerciseDetail, GroupMe, GroupOut, Insights, LinkCode, Meta, Notify, NotifyEmail, PlanOut, Profile, ProgramOut, ProgressOut, RememberedSwap, ShoppingOut, Suggestion, Suggestions, TargetsOut, TodayOut, TomorrowPreview, Watch, Workout, WorkoutPlan, WorkoutWeek } from './types'

export const today: TodayOut = {
 "date": "2026-11-25",
 "profile": true,
 "targets": {
  "kcal": 2350,
  "protein_g": 170,
  "fat_g": 70,
  "carbs_g": 260
 },
 "eaten": {
  "kcal": 513,
  "protein_g": 47,
  "fat_g": 5,
  "carbs_g": 69
 },
 "meals": [
  {
   "slot": "breakfast",
   "slot_label": "Breakfast",
   "recipe_id": "quark-oat-bowl",
   "short_en": "Quark oat banana bowl",
   "kind": "cook",
   "portion": 1.0,
   "kcal": 513,
   "protein_g": 47,
   "leftover_from": null,
   "leftover_from_day": null,
   "status": "eaten",
   "log": {
    "kcal": 513,
    "protein_g": 47,
    "label": null
   }
  },
  {
   "slot": "lunch",
   "slot_label": "Lunch",
   "recipe_id": "hake-frozen-veg",
   "short_en": "Hake, veg & rice",
   "kind": "cook",
   "portion": 1.75,
   "kcal": 895,
   "protein_g": 70,
   "leftover_from": null,
   "leftover_from_day": null,
   "status": "planned",
   "log": null
  },
  {
   "slot": "snack",
   "slot_label": "Snack",
   "recipe_id": "cocoa-quark-cream",
   "short_en": "Cocoa quark cream",
   "kind": "cook",
   "portion": 1.0,
   "kcal": 258,
   "protein_g": 31,
   "leftover_from": null,
   "leftover_from_day": null,
   "status": "planned",
   "log": null
  },
  {
   "slot": "dinner",
   "slot_label": "Dinner",
   "recipe_id": "pork-loin-cabbage",
   "short_en": "Pork loin, braised cabbage",
   "kind": "cook",
   "portion": 1.5,
   "kcal": 733,
   "protein_g": 56,
   "leftover_from": null,
   "leftover_from_day": null,
   "status": "planned",
   "log": null
  }
 ],
 "extras": [],
 "workout": {
  "state": "planned",
  "name": "Lower A",
  "exercises": 6,
  "est_min": 50,
  "workout_id": null,
  "program_day_id": 2,
  "names": [
   "Barbell back squat",
   "Romanian deadlift",
   "Leg press",
   "Leg curl (lying or seated machine)",
   "Standing calf raise (machine)",
   "Plank"
  ],
  "is_deload": false
 },
 "weight": {
  "today_kg": null,
  "last_kg": 86.0,
  "last_date": "2026-11-24",
  "trend_kg": 86.28,
  "rate_kg_week": -0.2
 },
 "badges": {
  "progress": 1,
  "workouts": 1
 },
 "plan_week": "2026-W48",
 "has_plan": true
}

export const plan: PlanOut = {
 "week": "2026-W48",
 "version": 1,
 "seed": 3689654135,
 "created_at": "2026-11-23T07:00:00",
 "shop_id": "lidl",
 "generator_version": "mealplan-1",
 "targets": {
  "kcal": 2350,
  "protein_g": 170
 },
 "targets_changed_since": null,
 "days": [
  {
   "date": "2026-11-23",
   "kcal": 2345,
   "protein_g": 185,
   "fat_g": 77,
   "carbs_g": 213,
   "fibre_g": 32,
   "flags": [],
   "gap": {
    "kcal": -5,
    "protein_g": 15
   },
   "entries": [
    {
     "slot": "breakfast",
     "slot_label": "Breakfast",
     "kind": "cook",
     "recipe_id": "cottage-pancakes-oat",
     "short_en": "Oat-quark pancakes",
     "portion": 1.25,
     "cook_portions": 1.25,
     "feeds": null,
     "leftover_of": null,
     "locked": false,
     "kcal": 503,
     "protein_g": 41,
     "log": {
      "status": "eaten",
      "kcal": 503,
      "protein_g": 41
     },
     "retired": false
    },
    {
     "slot": "lunch",
     "slot_label": "Lunch",
     "kind": "cook",
     "recipe_id": "turkey-bolognese",
     "short_en": "Turkey bolognese",
     "portion": 1.25,
     "cook_portions": 1.25,
     "feeds": null,
     "leftover_of": null,
     "locked": false,
     "kcal": 896,
     "protein_g": 70,
     "log": {
      "status": "eaten",
      "kcal": 896,
      "protein_g": 70
     },
     "retired": false
    },
    {
     "slot": "snack",
     "slot_label": "Snack",
     "kind": "cook",
     "recipe_id": "kefir-quark-shake",
     "short_en": "Kefir quark shake",
     "portion": 0.75,
     "cook_portions": 0.75,
     "feeds": null,
     "leftover_of": null,
     "locked": false,
     "kcal": 214,
     "protein_g": 20,
     "log": {
      "status": "eaten",
      "kcal": 214,
      "protein_g": 20
     },
     "retired": false
    },
    {
     "slot": "dinner",
     "slot_label": "Dinner",
     "kind": "cook",
     "recipe_id": "liver-onions",
     "short_en": "Liver, onions & buckwheat",
     "portion": 1.25,
     "cook_portions": 2.75,
     "feeds": {
      "date": "2026-11-24",
      "slot": "lunch"
     },
     "leftover_of": null,
     "locked": false,
     "kcal": 732,
     "protein_g": 54,
     "log": {
      "status": "eaten",
      "kcal": 732,
      "protein_g": 54
     },
     "retired": false
    }
   ]
  },
  {
   "date": "2026-11-24",
   "kcal": 2337,
   "protein_g": 201,
   "fat_g": 68,
   "carbs_g": 215,
   "fibre_g": 35,
   "flags": [],
   "gap": {
    "kcal": -13,
    "protein_g": 31
   },
   "entries": [
    {
     "slot": "breakfast",
     "slot_label": "Breakfast",
     "kind": "cook",
     "recipe_id": "quark-oat-bowl",
     "short_en": "Quark oat banana bowl",
     "portion": 0.75,
     "cook_portions": 0.75,
     "feeds": null,
     "leftover_of": null,
     "locked": false,
     "kcal": 398,
     "protein_g": 36,
     "log": {
      "status": "eaten",
      "kcal": 398,
      "protein_g": 36
     },
     "retired": false
    },
    {
     "slot": "lunch",
     "slot_label": "Lunch",
     "kind": "leftover",
     "recipe_id": "liver-onions",
     "short_en": "Liver, onions & buckwheat",
     "portion": 1.5,
     "cook_portions": 2.75,
     "feeds": null,
     "leftover_of": {
      "date": "2026-11-23",
      "slot": "dinner"
     },
     "locked": false,
     "kcal": 879,
     "protein_g": 65,
     "log": {
      "status": "eaten",
      "kcal": 879,
      "protein_g": 65
     },
     "retired": false
    },
    {
     "slot": "snack",
     "slot_label": "Snack",
     "kind": "cook",
     "recipe_id": "quark-apple-snack",
     "short_en": "Quark, apple & cinnamon",
     "portion": 1.0,
     "cook_portions": 1.0,
     "feeds": null,
     "leftover_of": null,
     "locked": false,
     "kcal": 215,
     "protein_g": 28,
     "log": {
      "status": "eaten",
      "kcal": 215,
      "protein_g": 28
     },
     "retired": false
    },
    {
     "slot": "dinner",
     "slot_label": "Dinner",
     "kind": "cook",
     "recipe_id": "turkey-buckwheat-skillet",
     "short_en": "Turkey buckwheat skillet",
     "portion": 1.5,
     "cook_portions": 1.5,
     "feeds": null,
     "leftover_of": null,
     "locked": false,
     "kcal": 845,
     "protein_g": 72,
     "log": {
      "status": "eaten",
      "kcal": 845,
      "protein_g": 72
     },
     "retired": false
    }
   ]
  },
  {
   "date": "2026-11-25",
   "kcal": 2399,
   "protein_g": 205,
   "fat_g": 49,
   "carbs_g": 266,
   "fibre_g": 42,
   "flags": [],
   "gap": {
    "kcal": 49,
    "protein_g": 35
   },
   "entries": [
    {
     "slot": "breakfast",
     "slot_label": "Breakfast",
     "kind": "cook",
     "recipe_id": "quark-oat-bowl",
     "short_en": "Quark oat banana bowl",
     "portion": 1.0,
     "cook_portions": 1.0,
     "feeds": null,
     "leftover_of": null,
     "locked": false,
     "kcal": 513,
     "protein_g": 47,
     "log": {
      "status": "eaten",
      "kcal": 513,
      "protein_g": 47
     },
     "retired": false
    },
    {
     "slot": "lunch",
     "slot_label": "Lunch",
     "kind": "cook",
     "recipe_id": "hake-frozen-veg",
     "short_en": "Hake, veg & rice",
     "portion": 1.75,
     "cook_portions": 1.75,
     "feeds": null,
     "leftover_of": null,
     "locked": false,
     "kcal": 895,
     "protein_g": 70,
     "log": null,
     "retired": false
    },
    {
     "slot": "snack",
     "slot_label": "Snack",
     "kind": "cook",
     "recipe_id": "cocoa-quark-cream",
     "short_en": "Cocoa quark cream",
     "portion": 1.0,
     "cook_portions": 1.0,
     "feeds": null,
     "leftover_of": null,
     "locked": false,
     "kcal": 258,
     "protein_g": 31,
     "log": null,
     "retired": false
    },
    {
     "slot": "dinner",
     "slot_label": "Dinner",
     "kind": "cook",
     "recipe_id": "pork-loin-cabbage",
     "short_en": "Pork loin, braised cabbage",
     "portion": 1.5,
     "cook_portions": 3.0,
     "feeds": {
      "date": "2026-11-26",
      "slot": "lunch"
     },
     "leftover_of": null,
     "locked": false,
     "kcal": 733,
     "protein_g": 56,
     "log": null,
     "retired": false
    }
   ]
  },
  {
   "date": "2026-11-26",
   "kcal": 2379,
   "protein_g": 187,
   "fat_g": 81,
   "carbs_g": 204,
   "fibre_g": 36,
   "flags": [],
   "gap": {
    "kcal": 29,
    "protein_g": 17
   },
   "entries": [
    {
     "slot": "breakfast",
     "slot_label": "Breakfast",
     "kind": "cook",
     "recipe_id": "cottage-pancakes-oat",
     "short_en": "Oat-quark pancakes",
     "portion": 1.25,
     "cook_portions": 1.25,
     "feeds": null,
     "leftover_of": null,
     "locked": false,
     "kcal": 503,
     "protein_g": 41,
     "log": null,
     "retired": false
    },
    {
     "slot": "lunch",
     "slot_label": "Lunch",
     "kind": "leftover",
     "recipe_id": "pork-loin-cabbage",
     "short_en": "Pork loin, braised cabbage",
     "portion": 1.5,
     "cook_portions": 3.0,
     "feeds": null,
     "leftover_of": {
      "date": "2026-11-25",
      "slot": "dinner"
     },
     "locked": false,
     "kcal": 733,
     "protein_g": 56,
     "log": null,
     "retired": false
    },
    {
     "slot": "snack",
     "slot_label": "Snack",
     "kind": "cook",
     "recipe_id": "kefir-quark-shake",
     "short_en": "Kefir quark shake",
     "portion": 1.0,
     "cook_portions": 1.0,
     "feeds": null,
     "leftover_of": null,
     "locked": false,
     "kcal": 281,
     "protein_g": 26,
     "log": null,
     "retired": false
    },
    {
     "slot": "dinner",
     "slot_label": "Dinner",
     "kind": "cook",
     "recipe_id": "liver-onions",
     "short_en": "Liver, onions & buckwheat",
     "portion": 1.5,
     "cook_portions": 3.0,
     "feeds": {
      "date": "2026-11-27",
      "slot": "lunch"
     },
     "leftover_of": null,
     "locked": false,
     "kcal": 863,
     "protein_g": 64,
     "log": null,
     "retired": false
    }
   ]
  },
  {
   "date": "2026-11-27",
   "kcal": 2360,
   "protein_g": 197,
   "fat_g": 70,
   "carbs_g": 221,
   "fibre_g": 33,
   "flags": [],
   "gap": {
    "kcal": 10,
    "protein_g": 27
   },
   "entries": [
    {
     "slot": "breakfast",
     "slot_label": "Breakfast",
     "kind": "cook",
     "recipe_id": "quark-oat-bowl",
     "short_en": "Quark oat banana bowl",
     "portion": 1.0,
     "cook_portions": 1.0,
     "feeds": null,
     "leftover_of": null,
     "locked": false,
     "kcal": 513,
     "protein_g": 47,
     "log": null,
     "retired": false
    },
    {
     "slot": "lunch",
     "slot_label": "Lunch",
     "kind": "leftover",
     "recipe_id": "liver-onions",
     "short_en": "Liver, onions & buckwheat",
     "portion": 1.5,
     "cook_portions": 3.0,
     "feeds": null,
     "leftover_of": {
      "date": "2026-11-26",
      "slot": "dinner"
     },
     "locked": false,
     "kcal": 863,
     "protein_g": 64,
     "log": null,
     "retired": false
    },
    {
     "slot": "snack",
     "slot_label": "Snack",
     "kind": "cook",
     "recipe_id": "kefir-quark-shake",
     "short_en": "Kefir quark shake",
     "portion": 1.0,
     "cook_portions": 1.0,
     "feeds": null,
     "leftover_of": null,
     "locked": false,
     "kcal": 281,
     "protein_g": 26,
     "log": null,
     "retired": false
    },
    {
     "slot": "dinner",
     "slot_label": "Dinner",
     "kind": "cook",
     "recipe_id": "turkey-buckwheat-skillet",
     "short_en": "Turkey buckwheat skillet",
     "portion": 1.25,
     "cook_portions": 1.25,
     "feeds": null,
     "leftover_of": null,
     "locked": false,
     "kcal": 704,
     "protein_g": 60,
     "log": null,
     "retired": false
    }
   ]
  },
  {
   "date": "2026-11-28",
   "kcal": 2365,
   "protein_g": 193,
   "fat_g": 60,
   "carbs_g": 246,
   "fibre_g": 35,
   "flags": [],
   "gap": {
    "kcal": 15,
    "protein_g": 23
   },
   "entries": [
    {
     "slot": "breakfast",
     "slot_label": "Breakfast",
     "kind": "cook",
     "recipe_id": "grikiu-blynai",
     "short_en": "Buckwheat pancakes",
     "portion": 1.0,
     "cook_portions": 1.0,
     "feeds": null,
     "leftover_of": null,
     "locked": false,
     "kcal": 517,
     "protein_g": 29,
     "log": null,
     "retired": false
    },
    {
     "slot": "lunch",
     "slot_label": "Lunch",
     "kind": "cook",
     "recipe_id": "hake-frozen-veg",
     "short_en": "Hake, veg & rice",
     "portion": 1.5,
     "cook_portions": 1.5,
     "feeds": null,
     "leftover_of": null,
     "locked": false,
     "kcal": 750,
     "protein_g": 59,
     "log": null,
     "retired": false
    },
    {
     "slot": "snack",
     "slot_label": "Snack",
     "kind": "cook",
     "recipe_id": "quark-apple-snack",
     "short_en": "Quark, apple & cinnamon",
     "portion": 1.75,
     "cook_portions": 1.75,
     "feeds": null,
     "leftover_of": null,
     "locked": false,
     "kcal": 382,
     "protein_g": 50,
     "log": null,
     "retired": false
    },
    {
     "slot": "dinner",
     "slot_label": "Dinner",
     "kind": "cook",
     "recipe_id": "turkey-bolognese",
     "short_en": "Turkey bolognese",
     "portion": 1.0,
     "cook_portions": 2.0,
     "feeds": {
      "date": "2026-11-29",
      "slot": "lunch"
     },
     "leftover_of": null,
     "locked": false,
     "kcal": 717,
     "protein_g": 56,
     "log": null,
     "retired": false
    }
   ]
  },
  {
   "date": "2026-11-29",
   "kcal": 2368,
   "protein_g": 201,
   "fat_g": 70,
   "carbs_g": 218,
   "fibre_g": 39,
   "flags": [],
   "gap": {
    "kcal": 18,
    "protein_g": 31
   },
   "entries": [
    {
     "slot": "breakfast",
     "slot_label": "Breakfast",
     "kind": "cook",
     "recipe_id": "cottage-pancakes-oat",
     "short_en": "Oat-quark pancakes",
     "portion": 1.25,
     "cook_portions": 1.25,
     "feeds": null,
     "leftover_of": null,
     "locked": false,
     "kcal": 503,
     "protein_g": 41,
     "log": null,
     "retired": false
    },
    {
     "slot": "lunch",
     "slot_label": "Lunch",
     "kind": "leftover",
     "recipe_id": "turkey-bolognese",
     "short_en": "Turkey bolognese",
     "portion": 1.0,
     "cook_portions": 2.0,
     "feeds": null,
     "leftover_of": {
      "date": "2026-11-28",
      "slot": "dinner"
     },
     "locked": false,
     "kcal": 717,
     "protein_g": 56,
     "log": null,
     "retired": false
    },
    {
     "slot": "snack",
     "slot_label": "Snack",
     "kind": "cook",
     "recipe_id": "cocoa-quark-cream",
     "short_en": "Cocoa quark cream",
     "portion": 1.5,
     "cook_portions": 1.5,
     "feeds": null,
     "leftover_of": null,
     "locked": false,
     "kcal": 403,
     "protein_g": 47,
     "log": null,
     "retired": false
    },
    {
     "slot": "dinner",
     "slot_label": "Dinner",
     "kind": "cook",
     "recipe_id": "pork-loin-cabbage",
     "short_en": "Pork loin, braised cabbage",
     "portion": 1.5,
     "cook_portions": 1.5,
     "feeds": null,
     "leftover_of": null,
     "locked": false,
     "kcal": 745,
     "protein_g": 57,
     "log": null,
     "retired": false
    }
   ]
  }
 ],
 "summary": {
  "cost_eur": 54.5,
  "budget_eur": 55.0,
  "over_budget_eur": 0.0,
  "avg_kcal": 2365,
  "avg_protein_g": 196,
  "items_to_buy": 25,
  "locked": 0,
  "leftovers": 4,
  "estimate": true,
  "own_prices": 0,
  "observed_prices": 0,
  "observed_on": null
 },
 "warnings": [],
 "can_undo": false,
 "weeks": {
  "first": "2026-W44",
  "last": "2026-W52"
 }
}

export const emptyPlan: PlanOut = {
 "week": "2026-W49",
 "plan": null,
 "plan_from": "2026-11-30",
 "weeks": {
  "first": "2026-W44",
  "last": "2026-W52"
 }
}

export const shopping: ShoppingOut = {
 "week": "2026-W48",
 "days": [
  3,
  4,
  5,
  6,
  7
 ],
 "shop_id": "lidl",
 "as_of": "2026-11-01",
 "has_plan": true,
 "totals": {
  "to_buy_eur": 47.5,
  "items": 9,
  "checked": 0,
  "at_home": 0,
  "estimate_share": 1.0,
  "estimate": true,
  "own_prices": 0,
  "observed_prices": 0,
  "observed_on": null
 },
 "shops": [
  {
   "shop_id": "lidl",
   "name": "Lidl",
   "total_eur": 47.5,
   "elsewhere": 0,
   "cheapest": true,
   "about_same": false,
   "leaflet_url": "https://www.lidl.lt/c/kainu-leidiniai/s10020254"
  },
  {
   "shop_id": "maxima",
   "name": "Maxima",
   "total_eur": 50.0,
   "elsewhere": 0,
   "cheapest": false,
   "about_same": false,
   "leaflet_url": "https://www.maxima.lt/leidiniai"
  },
  {
   "shop_id": "rimi",
   "name": "Rimi",
   "total_eur": 52.5,
   "elsewhere": 0,
   "cheapest": false,
   "about_same": false,
   "leaflet_url": "https://www.rimi.lt/akcijos"
  }
 ],
 "sections": [
  {
   "id": "produce",
   "name": "Fruit & veg",
   "items": [
    {
     "ingredient_id": "cabbage-white",
     "name_lt": "Baltagūžiai kopūstai",
     "name_en": "White cabbage",
     "section": "produce",
     "need": 900.0,
     "unit": "g",
     "piece_g": null,
     "packs": [],
     "bought": 1000.0,
     "leftover": 100.0,
     "leftover_warn": false,
     "price_eur": 1.42,
     "unit_price_eur": 1.42,
     "price_source": "estimate",
     "price_as_of": "2026-11-01",
     "used_in": [
      "Pork loin, braised cabbage"
     ],
     "used_in_more": 0,
     "checked": false,
     "checked_amount": null,
     "at_home": false,
     "grew_by": null,
     "no_longer_needed": false,
     "available": true
    },
    {
     "ingredient_id": "bananas",
     "name_lt": "Bananai",
     "name_en": "Bananas",
     "section": "produce",
     "need": 660.0,
     "unit": "g",
     "piece_g": 120,
     "packs": [],
     "bought": 720.0,
     "leftover": 60.0,
     "leftover_warn": true,
     "price_eur": 1.03,
     "unit_price_eur": 1.42,
     "price_source": "estimate",
     "price_as_of": "2026-11-01",
     "used_in": [
      "Cocoa quark cream",
      "Quark oat banana bowl"
     ],
     "used_in_more": 2,
     "checked": false,
     "checked_amount": null,
     "at_home": false,
     "grew_by": null,
     "no_longer_needed": false,
     "available": true
    },
    {
     "ingredient_id": "potatoes",
     "name_lt": "Bulvės",
     "name_en": "Potatoes",
     "section": "produce",
     "need": 680.0,
     "unit": "g",
     "piece_g": null,
     "packs": [],
     "bought": 700.0,
     "leftover": 20.0,
     "leftover_warn": false,
     "price_eur": 0.67,
     "unit_price_eur": 0.95,
     "price_source": "estimate",
     "price_as_of": "2026-11-01",
     "used_in": [
      "Pork loin, braised cabbage"
     ],
     "used_in_more": 0,
     "checked": false,
     "checked_amount": null,
     "at_home": false,
     "grew_by": null,
     "no_longer_needed": false,
     "available": true
    }
   ]
  },
  {
   "id": "meat-fish",
   "name": "Meat & fish",
   "items": [
    {
     "ingredient_id": "minced-turkey",
     "name_lt": "Kalakutienos faršas",
     "name_en": "Turkey mince",
     "section": "meat-fish",
     "need": 650.0,
     "unit": "g",
     "piece_g": null,
     "packs": [
      {
       "amount": 400.0,
       "count": 2,
       "label": "400 g"
      }
     ],
     "bought": 800.0,
     "leftover": 150.0,
     "leftover_warn": true,
     "price_eur": 5.32,
     "unit_price_eur": 6.65,
     "price_source": "estimate",
     "price_as_of": "2026-11-01",
     "used_in": [
      "Turkey buckwheat skillet",
      "Turkey bolognese"
     ],
     "used_in_more": 0,
     "checked": false,
     "checked_amount": null,
     "at_home": false,
     "grew_by": null,
     "no_longer_needed": false,
     "available": true
    },
    {
     "ingredient_id": "pork-loin",
     "name_lt": "Kiaulienos nugarinė be kaulo",
     "name_en": "Pork loin, boneless",
     "section": "meat-fish",
     "need": 680.0,
     "unit": "g",
     "piece_g": null,
     "packs": [],
     "bought": 700.0,
     "leftover": 20.0,
     "leftover_warn": false,
     "price_eur": 3.99,
     "unit_price_eur": 5.7,
     "price_source": "estimate",
     "price_as_of": "2026-11-01",
     "used_in": [
      "Pork loin, braised cabbage"
     ],
     "used_in_more": 0,
     "checked": false,
     "checked_amount": null,
     "at_home": false,
     "grew_by": null,
     "no_longer_needed": false,
     "available": true
    },
    {
     "ingredient_id": "chicken-liver",
     "name_lt": "Vištų kepenėlės",
     "name_en": "Chicken liver",
     "section": "meat-fish",
     "need": 600.0,
     "unit": "g",
     "piece_g": null,
     "packs": [
      {
       "amount": 400.0,
       "count": 2,
       "label": "400 g"
      }
     ],
     "bought": 800.0,
     "leftover": 200.0,
     "leftover_warn": true,
     "price_eur": 3.04,
     "unit_price_eur": 3.8,
     "price_source": "estimate",
     "price_as_of": "2026-11-01",
     "used_in": [
      "Liver, onions & buckwheat"
     ],
     "used_in_more": 0,
     "checked": false,
     "checked_amount": null,
     "at_home": false,
     "grew_by": null,
     "no_longer_needed": false,
     "available": true
    }
   ]
  },
  {
   "id": "dairy-eggs",
   "name": "Dairy & eggs",
   "items": [
    {
     "ingredient_id": "sour-cream",
     "name_lt": "Grietinė (20–30 %)",
     "name_en": "Sour cream 20-30%",
     "section": "dairy-eggs",
     "need": 95.0,
     "unit": "g",
     "piece_g": null,
     "packs": [
      {
       "amount": 200.0,
       "count": 1,
       "label": "200 g"
      }
     ],
     "bought": 200.0,
     "leftover": 105.0,
     "leftover_warn": false,
     "price_eur": 1.33,
     "unit_price_eur": 6.65,
     "price_source": "estimate",
     "price_as_of": "2026-11-01",
     "used_in": [
      "Liver, onions & buckwheat",
      "Buckwheat pancakes"
     ],
     "used_in_more": 0,
     "checked": false,
     "checked_amount": null,
     "at_home": false,
     "grew_by": null,
     "no_longer_needed": false,
     "available": true
    },
    {
     "ingredient_id": "kefir",
     "name_lt": "Kefyras 2,5 %",
     "name_en": "Kefir 2.5%",
     "section": "dairy-eggs",
     "need": 600.0,
     "unit": "ml",
     "piece_g": null,
     "packs": [
      {
       "amount": 950.0,
       "count": 1,
       "label": "950 ml"
      }
     ],
     "bought": 950.0,
     "leftover": 350.0,
     "leftover_warn": true,
     "price_eur": 1.35,
     "unit_price_eur": 1.42,
     "price_source": "estimate",
     "price_as_of": "2026-11-01",
     "used_in": [
      "Kefir quark shake"
     ],
     "used_in_more": 0,
     "checked": false,
     "checked_amount": null,
     "at_home": false,
     "grew_by": null,
     "no_longer_needed": false,
     "available": true
    },
    {
     "ingredient_id": "eggs",
     "name_lt": "Kiaušiniai (M)",
     "name_en": "Eggs, medium",
     "section": "dairy-eggs",
     "need": 3.0,
     "unit": "pcs",
     "piece_g": 50,
     "packs": [
      {
       "amount": 6.0,
       "count": 1,
       "label": "6 pcs"
      }
     ],
     "bought": 6.0,
     "leftover": 3.0,
     "leftover_warn": false,
     "price_eur": 1.42,
     "unit_price_eur": 0.24,
     "price_source": "estimate",
     "price_as_of": "2026-11-01",
     "used_in": [
      "Oat-quark pancakes",
      "Buckwheat pancakes"
     ],
     "used_in_more": 0,
     "checked": false,
     "checked_amount": null,
     "at_home": false,
     "grew_by": null,
     "no_longer_needed": false,
     "available": true
    }
   ]
  }
 ],
 "cupboard": [
  {
   "ingredient_id": "olive-oil",
   "name_lt": "Alyvuogių aliejus (extra virgin)",
   "name_en": "Olive oil, extra virgin",
   "buy_staple": false,
   "checked": false,
   "price_eur": null
  },
  {
   "ingredient_id": "salt",
   "name_lt": "Druska (joduota)",
   "name_en": "Salt (iodised)",
   "buy_staple": false,
   "checked": false,
   "price_eur": null
  }
 ],
 "at_home": []
}

export const workout: Workout = {
 "id": 17,
 "date": "2026-11-25",
 "kind": "strength",
 "name": "Upper A",
 "status": "in_progress",
 "is_deload": false,
 "started_at": "2026-11-25T16:00:00",
 "finished_at": null,
 "exercises": [
  {
   "id": 97,
   "order": 0,
   "exercise_id": "bench-press",
   "name_en": "Barbell bench press",
   "measure": "reps",
   "load": "external",
   "step_kg": 2.5,
   "sets_planned": 3,
   "rep_lo": 5,
   "rep_hi": 8,
   "rest_s": 180,
   "note": null,
   "swapped_from": null,
   "last": {
    "date": "2026-11-16",
    "sets": "70 × 6, 6, 6"
   },
   "suggestion": null,
   "sets": [
    {
     "client_id": "demo-17-97-0",
     "set_index": 0,
     "weight_kg": 70.0,
     "reps": 6,
     "seconds": null,
     "done": false,
     "done_at": null,
     "is_warmup": false,
     "prefill": true
    },
    {
     "client_id": "demo-17-97-1",
     "set_index": 1,
     "weight_kg": 70.0,
     "reps": 6,
     "seconds": null,
     "done": false,
     "done_at": null,
     "is_warmup": false,
     "prefill": true
    },
    {
     "client_id": "demo-17-97-2",
     "set_index": 2,
     "weight_kg": 70.0,
     "reps": 6,
     "seconds": null,
     "done": false,
     "done_at": null,
     "is_warmup": false,
     "prefill": true
    }
   ]
  },
  {
   "id": 98,
   "order": 1,
   "exercise_id": "barbell-row",
   "name_en": "Barbell bent-over row",
   "measure": "reps",
   "load": "external",
   "step_kg": 2.5,
   "sets_planned": 3,
   "rep_lo": 6,
   "rep_hi": 10,
   "rest_s": 150,
   "note": null,
   "swapped_from": null,
   "last": {
    "date": "2026-11-16",
    "sets": "27.5 × 10, 10, 10"
   },
   "suggestion": null,
   "sets": [
    {
     "client_id": "demo-17-98-0",
     "set_index": 0,
     "weight_kg": 30.0,
     "reps": 10,
     "seconds": null,
     "done": false,
     "done_at": null,
     "is_warmup": false,
     "prefill": true
    },
    {
     "client_id": "demo-17-98-1",
     "set_index": 1,
     "weight_kg": 30.0,
     "reps": 10,
     "seconds": null,
     "done": false,
     "done_at": null,
     "is_warmup": false,
     "prefill": true
    },
    {
     "client_id": "demo-17-98-2",
     "set_index": 2,
     "weight_kg": 30.0,
     "reps": 10,
     "seconds": null,
     "done": false,
     "done_at": null,
     "is_warmup": false,
     "prefill": true
    }
   ]
  }
 ]
}

export const progress: ProgressOut = {
 "range": "12w",
 "weight": {
  "items": [
   {
    "date": "2026-10-21",
    "kg": 87.0,
    "trend_kg": 87.0
   },
   {
    "date": "2026-10-22",
    "kg": 87.0,
    "trend_kg": 87.0
   },
   {
    "date": "2026-10-23",
    "kg": 86.9,
    "trend_kg": 86.99
   },
   {
    "date": "2026-10-24",
    "kg": 86.9,
    "trend_kg": 86.98
   },
   {
    "date": "2026-10-25",
    "kg": 86.9,
    "trend_kg": 86.97
   },
   {
    "date": "2026-10-26",
    "kg": 86.9,
    "trend_kg": 86.97
   },
   {
    "date": "2026-10-27",
    "kg": 86.8,
    "trend_kg": 86.95
   },
   {
    "date": "2026-10-28",
    "kg": 86.8,
    "trend_kg": 86.93
   },
   {
    "date": "2026-10-29",
    "kg": 86.8,
    "trend_kg": 86.92
   },
   {
    "date": "2026-10-30",
    "kg": 86.7,
    "trend_kg": 86.9
   },
   {
    "date": "2026-10-31",
    "kg": 86.7,
    "trend_kg": 86.88
   },
   {
    "date": "2026-11-01",
    "kg": 86.7,
    "trend_kg": 86.86
   },
   {
    "date": "2026-11-02",
    "kg": 86.7,
    "trend_kg": 86.84
   },
   {
    "date": "2026-11-03",
    "kg": 86.6,
    "trend_kg": 86.82
   },
   {
    "date": "2026-11-04",
    "kg": 86.6,
    "trend_kg": 86.8
   },
   {
    "date": "2026-11-05",
    "kg": 86.6,
    "trend_kg": 86.78
   },
   {
    "date": "2026-11-06",
    "kg": 86.5,
    "trend_kg": 86.75
   },
   {
    "date": "2026-11-07",
    "kg": 86.5,
    "trend_kg": 86.73
   },
   {
    "date": "2026-11-08",
    "kg": 86.5,
    "trend_kg": 86.7
   },
   {
    "date": "2026-11-09",
    "kg": 86.5,
    "trend_kg": 86.68
   },
   {
    "date": "2026-11-10",
    "kg": 86.4,
    "trend_kg": 86.65
   },
   {
    "date": "2026-11-11",
    "kg": 86.4,
    "trend_kg": 86.63
   },
   {
    "date": "2026-11-12",
    "kg": 86.4,
    "trend_kg": 86.61
   },
   {
    "date": "2026-11-13",
    "kg": 86.3,
    "trend_kg": 86.58
   },
   {
    "date": "2026-11-14",
    "kg": 86.3,
    "trend_kg": 86.55
   },
   {
    "date": "2026-11-15",
    "kg": 86.3,
    "trend_kg": 86.52
   },
   {
    "date": "2026-11-16",
    "kg": 86.3,
    "trend_kg": 86.5
   },
   {
    "date": "2026-11-17",
    "kg": 86.2,
    "trend_kg": 86.47
   },
   {
    "date": "2026-11-18",
    "kg": 86.2,
    "trend_kg": 86.44
   },
   {
    "date": "2026-11-19",
    "kg": 86.2,
    "trend_kg": 86.42
   },
   {
    "date": "2026-11-20",
    "kg": 86.1,
    "trend_kg": 86.39
   },
   {
    "date": "2026-11-21",
    "kg": 86.1,
    "trend_kg": 86.36
   },
   {
    "date": "2026-11-22",
    "kg": 86.1,
    "trend_kg": 86.33
   },
   {
    "date": "2026-11-23",
    "kg": 86.1,
    "trend_kg": 86.31
   },
   {
    "date": "2026-11-24",
    "kg": 86.0,
    "trend_kg": 86.28
   }
  ],
  "trend": 86.28,
  "last_kg": 86.0,
  "rate_kg_week": -0.2,
  "goal_rate_kg_week": -0.43,
  "status": "slower",
  "enough_data": true,
  "weighins_in_window": 27,
  "weighins_missing": 0,
  "days_missing": 0
 },
 "volume": {
  "week": "2026-W48",
  "groups": [
   {
    "id": "chest",
    "done": 4.5,
    "planned_rest": 5.0,
    "band": [
     10,
     20
    ]
   },
   {
    "id": "back",
    "done": 6.0,
    "planned_rest": 8.0,
    "band": [
     10,
     20
    ]
   },
   {
    "id": "shoulders",
    "done": 6.0,
    "planned_rest": 10.5,
    "band": [
     10,
     20
    ]
   },
   {
    "id": "biceps",
    "done": 5.0,
    "planned_rest": 3.0,
    "band": [
     10,
     20
    ]
   },
   {
    "id": "triceps",
    "done": 5.0,
    "planned_rest": 1.5,
    "band": [
     10,
     20
    ]
   },
   {
    "id": "quads",
    "done": 0.0,
    "planned_rest": 11.5,
    "band": [
     10,
     20
    ]
   },
   {
    "id": "hamstrings",
    "done": 0.0,
    "planned_rest": 9.5,
    "band": [
     10,
     20
    ]
   },
   {
    "id": "glutes",
    "done": 0.0,
    "planned_rest": 18.0,
    "band": [
     10,
     20
    ]
   },
   {
    "id": "calves",
    "done": 0.0,
    "planned_rest": 5.0,
    "band": [
     10,
     20
    ]
   },
   {
    "id": "core",
    "done": 1.5,
    "planned_rest": 7.0,
    "band": [
     10,
     20
    ]
   }
  ]
 },
 "adherence": {
  "meals_eaten": 27,
  "meals_planned": 28,
  "protein_days": 7,
  "days": 7,
  "workouts_done": 4,
  "workouts_planned": 4,
  "avg_kcal": 2330,
  "vs_last_week": 0
 },
 "records": [
  {
   "date": "2026-11-23",
   "exercise_id": "triceps-pushdown",
   "name_en": "Cable triceps pushdown",
   "kind": "weight",
   "set": {
    "weight_kg": 40.0,
    "reps": 15
   },
   "e1rm": 0
  },
  {
   "date": "2026-11-23",
   "exercise_id": "barbell-curl",
   "name_en": "Barbell curl",
   "kind": "weight",
   "set": {
    "weight_kg": 30.0,
    "reps": 15
   },
   "e1rm": 0
  },
  {
   "date": "2026-11-23",
   "exercise_id": "lat-pulldown",
   "name_en": "Lat pulldown",
   "kind": "e1rm",
   "set": {
    "weight_kg": 40.0,
    "reps": 12
   },
   "e1rm": 56.0
  },
  {
   "date": "2026-11-23",
   "exercise_id": "overhead-press",
   "name_en": "Standing barbell overhead press",
   "kind": "e1rm",
   "set": {
    "weight_kg": 30.0,
    "reps": 12
   },
   "e1rm": 42.0
  },
  {
   "date": "2026-11-23",
   "exercise_id": "barbell-row",
   "name_en": "Barbell bent-over row",
   "kind": "e1rm",
   "set": {
    "weight_kg": 30.0,
    "reps": 10
   },
   "e1rm": 40.0
  }
 ]
}

export const suggestions: Suggestions = {
 "items": [
  {
   "id": 1,
   "kind": "kcal",
   "key": "kcal:2026-W48",
   "payload": {
    "from_kg": 86.77,
    "to_kg": 86.03,
    "span_days": 26,
    "rate_kg_week": -0.2,
    "goal_rate_kg_week": -0.43,
    "logged_share": 0.96,
    "logged": 54,
    "planned": 56,
    "current_kcal": 2350,
    "new_kcal": 2200,
    "delta": -150,
    "protein_g": 170,
    "fat_g": 70,
    "carbs_g": 225,
    "rail": null,
    "tdee": 2829.2
   },
   "created_at": "2026-11-25T12:30:50.272784"
  },
  {
   "id": 2,
   "kind": "deload",
   "key": "deload:2026-W48",
   "payload": {
    "stalled": [
     "bench-press",
     "back-squat"
    ],
    "names": [
     "Barbell bench press",
     "Barbell back squat"
    ],
    "training_weeks": 5,
    "reason": "stalled",
    "deload_days": 7
   },
   "created_at": "2026-11-25T12:30:50.324826"
  }
 ]
}

export const profile: Profile = {
 "sex": "m",
 "birth_year": 1990,
 "height_cm": 182.0,
 "weight_kg": 86.0,
 "activity": "moderate",
 "goal": "lose",
 "pace": "steady",
 "training_days": 4,
 "training_weekdays": [
  1,
  3,
  5,
  6
 ],
 "session_min": 60,
 "experience": "some",
 "equipment": [
  "gym"
 ],
 "diet": "omnivore",
 "exclude_groups": [],
 "exclude_ingredients": [],
 "max_cook_min": 30,
 "meals_per_day": 4,
 "weekly_budget_eur": 55.0,
 "shops": [
  "lidl",
  "maxima",
  "rimi"
 ],
 "protein_g_per_kg": null,
 "meal_prep": true,
 "wake_lock": true,
 "vibrate": true,
 "version": 1,
 "updated_at": "2026-10-26T07:00:00",
 "age": 36,
 "current_weight_kg": 86.28
}

export const workoutPlan: WorkoutPlan = {
 "state": "planned",
 "program_day_id": 2,
 "is_deload": false,
 "day": {
  "name": "Lower A",
  "est_min": 50,
  "exercises": [
   {
    "exercise_id": "back-squat",
    "name_en": "Barbell back squat",
    "sets": 3,
    "rep_lo": 6,
    "rep_hi": 8,
    "rest_s": 180,
    "measure": "reps",
    "target_weight_kg": 80.0,
    "target_reps": [
     6,
     6,
     6
    ],
    "suggestion": null,
    "last": {
     "date": "2026-11-18",
     "sets": "80 × 6, 6, 6"
    }
   },
   {
    "exercise_id": "romanian-deadlift",
    "name_en": "Romanian deadlift",
    "sets": 3,
    "rep_lo": 8,
    "rep_hi": 10,
    "rest_s": 150,
    "measure": "reps",
    "target_weight_kg": 30.0,
    "target_reps": [
     8,
     8,
     8
    ],
    "suggestion": {
     "kind": "increase",
     "text": "You hit 10 on every set last time. 30 kg today."
    },
    "last": {
     "date": "2026-11-18",
     "sets": "27.5 × 10, 10, 10"
    }
   },
   {
    "exercise_id": "leg-press",
    "name_en": "Leg press",
    "sets": 2,
    "rep_lo": 10,
    "rep_hi": 12,
    "rest_s": 120,
    "measure": "reps",
    "target_weight_kg": 40.0,
    "target_reps": [
     10,
     10
    ],
    "suggestion": {
     "kind": "increase",
     "text": "You hit 12 on every set last time. 40 kg today."
    },
    "last": {
     "date": "2026-11-18",
     "sets": "35 × 12, 12"
    }
   },
   {
    "exercise_id": "leg-curl",
    "name_en": "Leg curl (lying or seated machine)",
    "sets": 2,
    "rep_lo": 10,
    "rep_hi": 15,
    "rest_s": 75,
    "measure": "reps",
    "target_weight_kg": 40.0,
    "target_reps": [
     10,
     10
    ],
    "suggestion": {
     "kind": "increase",
     "text": "You hit 15 on every set last time. 40 kg today."
    },
    "last": {
     "date": "2026-11-18",
     "sets": "35 × 15, 15"
    }
   },
   {
    "exercise_id": "machine-calf-raise",
    "name_en": "Standing calf raise (machine)",
    "sets": 2,
    "rep_lo": 10,
    "rep_hi": 15,
    "rest_s": 60,
    "measure": "reps",
    "target_weight_kg": 40.0,
    "target_reps": [
     10,
     10
    ],
    "suggestion": {
     "kind": "increase",
     "text": "You hit 15 on every set last time. 40 kg today."
    },
    "last": {
     "date": "2026-11-18",
     "sets": "35 × 15, 15"
    }
   },
   {
    "exercise_id": "plank",
    "name_en": "Plank",
    "sets": 2,
    "rep_lo": 30,
    "rep_hi": 60,
    "rest_s": 60,
    "measure": "seconds",
    "target_weight_kg": null,
    "target_reps": [
     50,
     50
    ],
    "suggestion": null,
    "last": {
     "date": "2026-11-18",
     "sets": "45 s, 45 s"
    }
   }
  ]
 },
 "next": {
  "date": "2026-11-27",
  "name": "Upper B"
 }
}

export const workoutWeek: WorkoutWeek = {
 "week": "2026-W48",
 "days": [
  {
   "date": "2026-11-23",
   "weekday": "Mon",
   "name": "Upper A",
   "state": "done",
   "workout_id": 17
  },
  {
   "date": "2026-11-24",
   "weekday": "Tue",
   "name": null,
   "state": "rest",
   "workout_id": null
  },
  {
   "date": "2026-11-25",
   "weekday": "Wed",
   "name": "Lower A",
   "state": "today",
   "workout_id": null
  },
  {
   "date": "2026-11-26",
   "weekday": "Thu",
   "name": null,
   "state": "rest",
   "workout_id": null
  },
  {
   "date": "2026-11-27",
   "weekday": "Fri",
   "name": "Upper B",
   "state": "planned",
   "workout_id": null
  },
  {
   "date": "2026-11-28",
   "weekday": "Sat",
   "name": "Lower B",
   "state": "planned",
   "workout_id": null
  },
  {
   "date": "2026-11-29",
   "weekday": "Sun",
   "name": null,
   "state": "rest",
   "workout_id": null
  }
 ]
}

export const program: ProgramOut = {
 "program": {
  "id": 1,
  "template": "upper_lower",
  "name": "Upper / lower",
  "days_per_week": 4,
  "equipment": [
   "gym"
  ],
  "experience": "some",
  "starts_on": "2026-10-26",
  "last_deload_on": null,
  "training_weeks": 5,
  "days": [
   {
    "id": 1,
    "day_index": 0,
    "name": "Upper A",
    "weekday": 1,
    "est_min": 60,
    "slots": [
     {
      "id": 1,
      "order": 0,
      "pattern": "h-push",
      "priority": 1,
      "exercise_id": "bench-press",
      "name_en": "Barbell bench press",
      "sets": 3,
      "rep_lo": 5,
      "rep_hi": 8,
      "rest_s": 180
     },
     {
      "id": 2,
      "order": 1,
      "pattern": "h-pull",
      "priority": 1,
      "exercise_id": "barbell-row",
      "name_en": "Barbell bent-over row",
      "sets": 3,
      "rep_lo": 6,
      "rep_hi": 10,
      "rest_s": 150
     },
     {
      "id": 3,
      "order": 2,
      "pattern": "v-push",
      "priority": 2,
      "exercise_id": "overhead-press",
      "name_en": "Standing barbell overhead press",
      "sets": 3,
      "rep_lo": 8,
      "rep_hi": 12,
      "rest_s": 120
     },
     {
      "id": 4,
      "order": 3,
      "pattern": "v-pull",
      "priority": 2,
      "exercise_id": "lat-pulldown",
      "name_en": "Lat pulldown",
      "sets": 3,
      "rep_lo": 8,
      "rep_hi": 12,
      "rest_s": 120
     },
     {
      "id": 5,
      "order": 4,
      "pattern": "biceps",
      "priority": 3,
      "exercise_id": "barbell-curl",
      "name_en": "Barbell curl",
      "sets": 2,
      "rep_lo": 10,
      "rep_hi": 15,
      "rest_s": 75
     },
     {
      "id": 6,
      "order": 5,
      "pattern": "triceps",
      "priority": 3,
      "exercise_id": "triceps-pushdown",
      "name_en": "Cable triceps pushdown",
      "sets": 2,
      "rep_lo": 10,
      "rep_hi": 15,
      "rest_s": 75
     }
    ]
   },
   {
    "id": 2,
    "day_index": 1,
    "name": "Lower A",
    "weekday": 3,
    "est_min": 50,
    "slots": [
     {
      "id": 7,
      "order": 0,
      "pattern": "squat",
      "priority": 1,
      "exercise_id": "back-squat",
      "name_en": "Barbell back squat",
      "sets": 3,
      "rep_lo": 6,
      "rep_hi": 8,
      "rest_s": 180
     },
     {
      "id": 8,
      "order": 1,
      "pattern": "hinge",
      "priority": 2,
      "exercise_id": "romanian-deadlift",
      "name_en": "Romanian deadlift",
      "sets": 3,
      "rep_lo": 8,
      "rep_hi": 10,
      "rest_s": 150
     },
     {
      "id": 9,
      "order": 2,
      "pattern": "squat",
      "priority": 3,
      "exercise_id": "leg-press",
      "name_en": "Leg press",
      "sets": 2,
      "rep_lo": 10,
      "rep_hi": 12,
      "rest_s": 120
     },
     {
      "id": 10,
      "order": 3,
      "pattern": "knee-flex",
      "priority": 3,
      "exercise_id": "leg-curl",
      "name_en": "Leg curl (lying or seated machine)",
      "sets": 2,
      "rep_lo": 10,
      "rep_hi": 15,
      "rest_s": 75
     },
     {
      "id": 11,
      "order": 4,
      "pattern": "calf",
      "priority": 3,
      "exercise_id": "machine-calf-raise",
      "name_en": "Standing calf raise (machine)",
      "sets": 2,
      "rep_lo": 10,
      "rep_hi": 15,
      "rest_s": 60
     },
     {
      "id": 12,
      "order": 5,
      "pattern": "core-brace",
      "priority": 3,
      "exercise_id": "plank",
      "name_en": "Plank",
      "sets": 2,
      "rep_lo": 30,
      "rep_hi": 60,
      "rest_s": 60
     }
    ]
   },
   {
    "id": 3,
    "day_index": 2,
    "name": "Upper B",
    "weekday": 5,
    "est_min": 50,
    "slots": [
     {
      "id": 13,
      "order": 0,
      "pattern": "v-pull",
      "priority": 1,
      "exercise_id": "pull-up",
      "name_en": "Pull-up",
      "sets": 3,
      "rep_lo": 8,
      "rep_hi": 12,
      "rest_s": 150
     },
     {
      "id": 14,
      "order": 1,
      "pattern": "h-push",
      "priority": 1,
      "exercise_id": "incline-dumbbell-press",
      "name_en": "Incline dumbbell press",
      "sets": 3,
      "rep_lo": 8,
      "rep_hi": 12,
      "rest_s": 150
     },
     {
      "id": 15,
      "order": 2,
      "pattern": "h-pull",
      "priority": 2,
      "exercise_id": "chest-supported-row",
      "name_en": "Chest-supported dumbbell row",
      "sets": 3,
      "rep_lo": 10,
      "rep_hi": 12,
      "rest_s": 120
     },
     {
      "id": 16,
      "order": 3,
      "pattern": "chest-iso",
      "priority": 3,
      "exercise_id": "cable-fly",
      "name_en": "Cable fly",
      "sets": 2,
      "rep_lo": 12,
      "rep_hi": 15,
      "rest_s": 75
     },
     {
      "id": 17,
      "order": 4,
      "pattern": "side-delt",
      "priority": 3,
      "exercise_id": "lateral-raise",
      "name_en": "Dumbbell lateral raise",
      "sets": 2,
      "rep_lo": 12,
      "rep_hi": 20,
      "rest_s": 60
     },
     {
      "id": 18,
      "order": 5,
      "pattern": "rear-delt",
      "priority": 3,
      "exercise_id": "face-pull",
      "name_en": "Face pull",
      "sets": 2,
      "rep_lo": 12,
      "rep_hi": 20,
      "rest_s": 60
     }
    ]
   },
   {
    "id": 4,
    "day_index": 3,
    "name": "Lower B",
    "weekday": 6,
    "est_min": 50,
    "slots": [
     {
      "id": 19,
      "order": 0,
      "pattern": "hinge",
      "priority": 1,
      "exercise_id": "deadlift",
      "name_en": "Conventional deadlift",
      "sets": 3,
      "rep_lo": 5,
      "rep_hi": 8,
      "rest_s": 180
     },
     {
      "id": 20,
      "order": 1,
      "pattern": "lunge",
      "priority": 2,
      "exercise_id": "bulgarian-split-squat",
      "name_en": "Bulgarian split squat (dumbbells)",
      "sets": 3,
      "rep_lo": 8,
      "rep_hi": 12,
      "rest_s": 120
     },
     {
      "id": 21,
      "order": 2,
      "pattern": "hip-ext",
      "priority": 2,
      "exercise_id": "hip-thrust",
      "name_en": "Barbell hip thrust",
      "sets": 3,
      "rep_lo": 8,
      "rep_hi": 12,
      "rest_s": 120
     },
     {
      "id": 22,
      "order": 3,
      "pattern": "knee-ext",
      "priority": 3,
      "exercise_id": "leg-extension",
      "name_en": "Leg extension",
      "sets": 2,
      "rep_lo": 10,
      "rep_hi": 15,
      "rest_s": 75
     },
     {
      "id": 23,
      "order": 4,
      "pattern": "calf",
      "priority": 3,
      "exercise_id": "seated-calf-raise",
      "name_en": "Seated calf raise",
      "sets": 2,
      "rep_lo": 10,
      "rep_hi": 15,
      "rest_s": 60
     },
     {
      "id": 24,
      "order": 5,
      "pattern": "core-flex",
      "priority": 3,
      "exercise_id": "cable-crunch",
      "name_en": "Kneeling cable crunch",
      "sets": 2,
      "rep_lo": 10,
      "rep_hi": 15,
      "rest_s": 60
     }
    ]
   }
  ],
  "optional_cardio_weekdays": []
 },
 "warnings": []
}

export const targets: TargetsOut = {
 "current": {
  "kcal": 2350,
  "protein_g": 170,
  "fat_g": 70,
  "carbs_g": 260,
  "fibre_g": 33,
  "effective_from": "2026-10-26"
 },
 "explanation": [
  {
   "label": "BMR (Mifflin–St Jeor)",
   "value": 1822.5,
   "unit": "kcal",
   "formula": "10·86 + 6.25·182 − 5·36 + 5"
  },
  {
   "label": "× activity (moderate)",
   "value": 2824.9,
   "unit": "kcal",
   "formula": "1,822.5 × 1.55"
  },
  {
   "label": "Goal pace",
   "value": -0.43,
   "unit": "kg/week",
   "formula": "lose steady"
  },
  {
   "label": "Daily deficit",
   "value": -473,
   "unit": "kcal",
   "formula": "−0.43 × 7,700 / 7"
  },
  {
   "label": "Daily target",
   "value": 2350,
   "unit": "kcal",
   "formula": "2,824.9 − 473, rounded to 10"
  },
  {
   "label": "Protein",
   "value": 170,
   "unit": "g",
   "formula": "2 g/kg × 86 kg"
  },
  {
   "label": "Fat",
   "value": 70,
   "unit": "g",
   "formula": "max(0.8 × 86 kg, 25 % of kcal / 9)"
  },
  {
   "label": "Carbs",
   "value": 260,
   "unit": "g",
   "formula": "(2350 − 4·170 − 9·70) / 4"
  },
  {
   "label": "Fibre (goal)",
   "value": 33,
   "unit": "g",
   "formula": "max(25, 14 g per 1,000 kcal)"
  }
 ],
 "rails": [],
 "history_count": 1
}

export const meta: Meta = {
 "catalog_version": "2026.11.1",
 "prices_as_of": "2026-11-01",
 "price_source": "rough estimate",
 "shops": [
  {
   "id": "lidl",
   "name": "Lidl",
   "leaflet_url": "https://www.lidl.lt/c/kainu-leidiniai/s10020254",
   "factor_is_estimate": true
  },
  {
   "id": "maxima",
   "name": "Maxima",
   "leaflet_url": "https://www.maxima.lt/leidiniai",
   "factor_is_estimate": true
  },
  {
   "id": "rimi",
   "name": "Rimi",
   "leaflet_url": "https://www.rimi.lt/akcijos",
   "factor_is_estimate": true
  },
  {
   "id": "iki",
   "name": "Iki",
   "leaflet_url": "https://iki.lt/akcijos/",
   "factor_is_estimate": true
  },
  {
   "id": "norfa",
   "name": "Norfa",
   "leaflet_url": "https://www.norfa.lt/akcijos/",
   "factor_is_estimate": true
  }
 ],
 "sections": [
  {
   "id": "produce",
   "name": "Fruit & veg"
  },
  {
   "id": "bakery",
   "name": "Bread"
  },
  {
   "id": "meat-fish",
   "name": "Meat & fish"
  },
  {
   "id": "dairy-eggs",
   "name": "Dairy & eggs"
  },
  {
   "id": "dry",
   "name": "Dry goods"
  },
  {
   "id": "cans-jars",
   "name": "Cans & jars"
  },
  {
   "id": "sauces-oils-spices",
   "name": "Sauces, oils & spices"
  },
  {
   "id": "frozen",
   "name": "Frozen"
  }
 ],
 "exclusion_groups": [
  {
   "id": "pork",
   "name": "Pork"
  },
  {
   "id": "beef",
   "name": "Beef"
  },
  {
   "id": "poultry",
   "name": "Poultry"
  },
  {
   "id": "fish",
   "name": "Fish"
  },
  {
   "id": "seafood",
   "name": "Seafood"
  },
  {
   "id": "dairy",
   "name": "Dairy"
  },
  {
   "id": "eggs",
   "name": "Eggs"
  },
  {
   "id": "gluten",
   "name": "Gluten"
  },
  {
   "id": "nuts",
   "name": "Nuts"
  },
  {
   "id": "soy",
   "name": "Soy"
  },
  {
   "id": "mushrooms",
   "name": "Mushrooms"
  },
  {
   "id": "offal",
   "name": "Offal"
  }
 ],
 "slot_labels": {
  "breakfast": "Breakfast",
  "snack1": "Morning snack",
  "lunch": "Lunch",
  "snack": "Snack",
  "snack_after_snack1": "Afternoon snack",
  "dinner": "Dinner"
 }
}

export const alternatives: { items: Alternative[] } = {
 "items": [
  {
   "recipe_id": "grikiu-blynai",
   "short_en": "Buckwheat pancakes",
   "portion": 1.75,
   "kcal": 881,
   "protein_g": 49,
   "active_min": 25,
   "delta_cost_eur": -1.92,
   "reason_code": "uses",
   "reason": "Uses lean quark 0.5% fat you're already buying"
  },
  {
   "recipe_id": "lentil-bolognese",
   "short_en": "Lentil bolognese",
   "portion": 1.5,
   "kcal": 885,
   "protein_g": 43,
   "active_min": 20,
   "delta_cost_eur": -0.62,
   "reason_code": "uses",
   "reason": "Uses tomato passata you're already buying"
  },
  {
   "recipe_id": "pork-buckwheat-stew",
   "short_en": "Pork goulash & buckwheat",
   "portion": 1.5,
   "kcal": 879,
   "protein_g": 48,
   "active_min": 25,
   "delta_cost_eur": -0.13,
   "reason_code": "protein",
   "reason": "Closer to your protein"
  },
  {
   "recipe_id": "lentil-quark-patties",
   "short_en": "Lentil-quark patties",
   "portion": 1.75,
   "kcal": 867,
   "protein_g": 71,
   "active_min": 30,
   "delta_cost_eur": -0.05,
   "reason_code": "uses",
   "reason": "Uses lean quark 0.5% fat you're already buying"
  },
  {
   "recipe_id": "egg-fried-rice",
   "short_en": "Egg fried rice",
   "portion": 1.75,
   "kcal": 941,
   "protein_g": 42,
   "active_min": 15,
   "delta_cost_eur": 0.85,
   "reason_code": "uses",
   "reason": "Uses eggs, medium you're already buying"
  },
  {
   "recipe_id": "chicken-buckwheat-skillet",
   "short_en": "Chicken buckwheat skillet",
   "portion": 1.5,
   "kcal": 784,
   "protein_g": 71,
   "active_min": 20,
   "delta_cost_eur": 1.29,
   "reason_code": "leftover",
   "reason": "Cook once, eat twice"
  },
  {
   "recipe_id": "drumstick-potato-tray",
   "short_en": "Drumstick potato traybake",
   "portion": 1.5,
   "kcal": 780,
   "protein_g": 55,
   "active_min": 15,
   "delta_cost_eur": 1.3,
   "reason_code": "protein",
   "reason": "Closer to your protein"
  },
  {
   "recipe_id": "pork-schnitzel-sauerkraut",
   "short_en": "Pork schnitzel & kraut",
   "portion": 1.5,
   "kcal": 806,
   "protein_g": 58,
   "active_min": 25,
   "delta_cost_eur": 1.61,
   "reason_code": "uses",
   "reason": "Uses pork loin, boneless you're already buying"
  }
 ]
}

/* --------------------------------------------------------------- Telegram group */
// Real responses of /api/fitness/group on a synthetic group (made-up names, tests/api clock
// 2026-11-30 07:30 UTC). Hand edits: has_profile true for Rasa and Tomas.

export const groupMeOwner: GroupMe = { member_id: 1, linked: true, role: 'owner', bot_username: 'example_fit_bot' }
export const groupMeUnlinked: GroupMe = { member_id: 1, linked: false, role: 'member', bot_username: 'example_fit_bot' }
export const groupMeMember: GroupMe = { member_id: 2, linked: true, role: 'member', bot_username: 'example_fit_bot' }
export const groupMeNoBot: GroupMe = { member_id: 2, linked: false, role: 'member', bot_username: null }

export const group: GroupOut = {
 "bot": {
  "configured": true,
  "running": true,
  "last_seen_at": "2026-11-30T07:29:48",
  "username": "example_fit_bot"
 },
 "me": {
  "member_id": 1,
  "linked": true,
  "role": "owner"
 },
 "chats": [
  {
   "chat_id": -1001234567890,
   "title": "Gym friends",
   "kind": "supergroup",
   "allowed": true,
   "announce_prs": true,
   "weekly_summary": false,
   "added_at": "2026-11-20T09:00:00",
   "left_at": null
  },
  {
   "chat_id": -1009876543210,
   "title": "Running club",
   "kind": "supergroup",
   "allowed": false,
   "announce_prs": true,
   "weekly_summary": true,
   "added_at": "2026-11-23T09:00:00",
   "left_at": null
  }
 ],
 "members": [
  {
   "id": 1,
   "name": "Rasa",
   "username": "rasa_example",
   "status": "active",
   "role": "owner",
   "hub": true,
   "telegram": true,
   "joined_at": "2026-11-20T09:00:00",
   "approved_at": null,
   "last_seen_at": "2026-11-30T05:30:00",
   "delete_after": null,
   "has_profile": true
  },
  {
   "id": 1000001,
   "name": "Tomas",
   "username": "tomas_example",
   "status": "active",
   "role": "member",
   "hub": false,
   "telegram": true,
   "joined_at": "2026-11-21T09:00:00",
   "approved_at": "2026-11-21T12:00:00",
   "last_seen_at": "2026-11-30T02:30:00",
   "delete_after": null,
   "has_profile": true
  },
  {
   "id": 1000002,
   "name": "Ieva",
   "username": null,
   "status": "active",
   "role": "member",
   "hub": false,
   "telegram": true,
   "joined_at": "2026-11-22T09:00:00",
   "approved_at": "2026-11-22T12:00:00",
   "last_seen_at": "2026-11-29T02:30:00",
   "delete_after": null,
   "has_profile": false
  },
  {
   "id": 1000003,
   "name": "Marius",
   "username": "marius_example",
   "status": "left",
   "role": "member",
   "hub": false,
   "telegram": true,
   "joined_at": "2026-11-23T09:00:00",
   "approved_at": "2026-11-23T12:00:00",
   "last_seen_at": "2026-11-28T02:30:00",
   "delete_after": "2026-12-27",
   "has_profile": false
  },
  {
   "id": 1000004,
   "name": "Jonas",
   "username": "jonas_example",
   "status": "removed",
   "role": "member",
   "hub": false,
   "telegram": true,
   "joined_at": "2026-11-24T09:00:00",
   "approved_at": "2026-11-24T12:00:00",
   "last_seen_at": "2026-11-27T02:30:00",
   "delete_after": "2026-12-26",
   "has_profile": false
  },
  {
   "id": 1000005,
   "name": "Lina",
   "username": "lina_example",
   "status": "pending",
   "role": "member",
   "hub": false,
   "telegram": true,
   "joined_at": "2026-11-27T09:00:00",
   "approved_at": null,
   "last_seen_at": null,
   "delete_after": null,
   "has_profile": false
  },
  {
   "id": 1000006,
   "name": "Paulius",
   "username": null,
   "status": "pending",
   "role": "member",
   "hub": false,
   "telegram": true,
   "joined_at": "2026-11-28T09:00:00",
   "approved_at": null,
   "last_seen_at": null,
   "delete_after": null,
   "has_profile": false
  }
 ],
 "llm": {
  "mode": "off",
  "month_cost_eur": 0.0,
  "cap_eur": 0.0
 }
}

export const linkCode: LinkCode = { code: '929-402-554', expires_at: '2026-11-30T07:40:00', bot_username: 'example_fit_bot' }

/* ---------------------------------------------------------------- insights, watch, notifications */
// Dumped from the demo seed on Mon 30 Nov 2026 (the API's own answers; the watch file is one
// `tests/fit_builder.py` writes from made-up numbers). Every person, number and date is made up.

export const exerciseSquat: ExerciseDetail = {
 "exercise": {
  "id": "back-squat",
  "name_en": "Barbell back squat",
  "name_lt": "Pritūpimai su štanga ant nugaros",
  "pattern": "squat",
  "equipment": [
   "barbell",
   "rack"
  ],
  "level": "intermediate",
  "measure": "reps",
  "load": "external",
  "unilateral": false,
  "step_kg": 2.5,
  "primary_muscles": [
   "quads",
   "glutes"
  ],
  "secondary_muscles": [
   "adductors",
   "lower-back",
   "abs"
  ],
  "cues": [
   "Brace core before descent",
   "Knees track over toes",
   "Hips and chest rise together",
   "Depth: hip crease at/below knee if mobility allows"
  ],
  "alternatives": [
   "goblet-squat",
   "leg-press",
   "front-squat"
  ],
  "next": "front-squat",
  "prev": "goblet-squat",
  "retired": false
 },
 "prefs": {
  "step_kg": null,
  "rep_lo": null,
  "rep_hi": null,
  "rest_s": null
 },
 "media": {
  "image": {
   "url": "/api/fitness/media/exercises/back-squat-5ca05a95.png",
   "w": 1024,
   "h": 512,
   "alt": "Barbell back squat: start on the left, end on the right",
   "shows": null,
   "of": null
  },
  "steps": [
   "Set the bar in the rack at chest height and step under it so it rests on your upper back.",
   "Hold the bar a little wider than your shoulders, lift it out and step back, feet about shoulder-width apart.",
   "Take a big breath and tighten your belly (brace your core) before you go down.",
   "Bend your knees and hips and sit down, with your knees moving in the same direction as your toes.",
   "Go down until your hip crease (the fold at the top of your legs) is at or below your knees, if your body moves that far with ease.",
   "Stand back up so your hips and chest rise together, and put the bar back in the rack when you finish."
  ],
  "steps_review": true,
  "video": {
   "url": "https://www.youtube.com/watch?v=L4LJs0VFo9w",
   "title": "High Bar Barbell Squat | Nuffield Health",
   "channel": "Nuffield Health",
   "channel_url": "https://www.youtube.com/@nuffieldhealth",
   "seconds": null
  }
 }
}

export const exerciseBorrowed: ExerciseDetail = {
 "exercise": {
  "id": "bodyweight-reverse-lunge",
  "name_en": "Bodyweight reverse lunge",
  "name_lt": "Įtūpstai atgal be svorio",
  "pattern": "lunge",
  "equipment": [
   "none"
  ],
  "level": "beginner",
  "measure": "reps",
  "load": "bodyweight",
  "unilateral": true,
  "step_kg": null,
  "primary_muscles": [
   "quads",
   "glutes"
  ],
  "secondary_muscles": [
   "hamstrings"
  ],
  "cues": [
   "Step back, not sideways",
   "Front heel stays down",
   "Push through the front foot"
  ],
  "alternatives": [
   "reverse-lunge",
   "split-squat"
  ],
  "next": "bodyweight-bulgarian-split-squat",
  "prev": "split-squat",
  "retired": false
 },
 "prefs": {
  "step_kg": null,
  "rep_lo": null,
  "rep_hi": null,
  "rest_s": null
 },
 "media": {
  "image": {
   "url": "/api/fitness/media/exercises/reverse-lunge-6058fd84.png",
   "w": 1024,
   "h": 512,
   "alt": "Dumbbell reverse lunge: start on the left, end on the right",
   "shows": null,
   "of": {
    "id": "reverse-lunge",
    "name_en": "Dumbbell reverse lunge"
   }
  },
  "steps": [
   "Stand tall with your feet hip-width apart and your hands on your hips.",
   "Take a step straight back with one foot, not out to the side.",
   "Lower your back knee towards the floor while your front heel stays down.",
   "Push through your front foot to come back to standing.",
   "Finish all reps on one leg, then switch to the other leg."
  ],
  "steps_review": true,
  "video": null
 }
}

export const exerciseNoPicture: ExerciseDetail = {
 "exercise": {
  "id": "band-chest-fly",
  "name_en": "Band chest fly",
  "name_lt": "Krūtinės suvedimas su guma",
  "pattern": "chest-iso",
  "equipment": [
   "band"
  ],
  "level": "beginner",
  "measure": "reps",
  "load": "bodyweight",
  "unilateral": false,
  "step_kg": null,
  "primary_muscles": [
   "chest"
  ],
  "secondary_muscles": [
   "front-delts"
  ],
  "cues": [
   "Anchor behind at chest height",
   "Arms wide, slight elbow bend",
   "Bring hands together"
  ],
  "alternatives": [
   "cable-fly",
   "band-chest-press"
  ],
  "next": null,
  "prev": null,
  "retired": false
 },
 "prefs": {
  "step_kg": null,
  "rep_lo": null,
  "rep_hi": null,
  "rest_s": null
 },
 "media": {
  "image": null,
  "steps": [
   "Tie the band behind you at chest height and hold one end in each hand.",
   "Step forward until the band is tight, arms out wide with a slight bend in your elbows.",
   "Bring your hands together in front of your chest.",
   "Let your arms open slowly back to the start."
  ],
  "steps_review": true,
  "video": null
 }
}

export const credits: Credits = {
 "items": [
  {
   "file": "back-squat-5ca05a95.png",
   "url": "/api/fitness/media/exercises/back-squat-5ca05a95.png",
   "exercise_id": "back-squat",
   "title": "Squat",
   "author": "Bryl Lim, after Everkinetic",
   "source_url": "https://github.com/bryllim/workout-guide/tree/aac599224bb9780305239607ef98540b7e0ce389/packages/workout-guide/assets/squat",
   "after_url": "https://github.com/everkinetic/data/blob/main/dist/svg/0122-tension.svg",
   "licence": "CC-BY-SA-4.0",
   "licence_url": "https://creativecommons.org/licenses/by-sa/4.0/",
   "changes": "Two frames drawn dark grey on white, cropped to the figure and set side by side.",
   "fetched_on": "2026-11-29"
  },
  {
   "file": "reverse-lunge-6058fd84.png",
   "url": "/api/fitness/media/exercises/reverse-lunge-6058fd84.png",
   "exercise_id": "reverse-lunge",
   "title": "Reverse Lunge",
   "author": "Bryl Lim, after Everkinetic",
   "source_url": "https://github.com/bryllim/workout-guide/tree/aac599224bb9780305239607ef98540b7e0ce389/packages/workout-guide/assets/reverse-lunge",
   "after_url": "https://github.com/everkinetic/data/blob/main/dist/svg/0129-tension.svg",
   "licence": "CC-BY-SA-4.0",
   "licence_url": "https://creativecommons.org/licenses/by-sa/4.0/",
   "changes": "Two frames drawn dark grey on white, cropped to the figure and set side by side.",
   "fetched_on": "2026-11-29"
  },
  {
   "file": "archer-push-up-0d772970.png",
   "url": "/api/fitness/media/exercises/archer-push-up-0d772970.png",
   "exercise_id": "archer-push-up",
   "title": "Archer Push-up",
   "author": "Bryl Lim",
   "source_url": "https://github.com/bryllim/workout-guide/tree/aac599224bb9780305239607ef98540b7e0ce389/packages/workout-guide/assets/archer-push-up",
   "after_url": null,
   "licence": "CC-BY-SA-4.0",
   "licence_url": "https://creativecommons.org/licenses/by-sa/4.0/",
   "changes": "Two frames drawn dark grey on white, cropped to the figure and set side by side.",
   "fetched_on": "2026-11-29"
  },
  {
   "file": "archer-push-up-0d772970.png",
   "url": "/api/fitness/media/exercises/archer-push-up-0d772970.png",
   "exercise_id": "archer-push-up",
   "title": "Archer Push-up",
   "author": "Bryl Lim",
   "source_url": "https://github.com/bryllim/workout-guide/tree/aac599224bb9780305239607ef98540b7e0ce389/packages/workout-guide/assets/archer-push-up",
   "after_url": null,
   "licence": "CC-BY-SA-4.0",
   "licence_url": "https://creativecommons.org/licenses/by-sa/4.0/",
   "changes": "Two frames drawn dark grey on white, cropped to the figure and set side by side.",
   "fetched_on": "2026-11-29"
  }
 ],
 "licence_url": "https://creativecommons.org/licenses/by-sa/4.0/"
}

export const notify: Notify = {
 "tz": null,
 "preview": "off",
 "preview_time": "18:00",
 "cards": "new",
 "recap": false,
 "ask_effort": false,
 "updated_at": null,
 "tz_default": "Europe/Vilnius",
 "telegram": {
  "linked": false,
  "can_dm": false
 },
 "email": {
  "state": "none",
  "label": "none",
  "masked": null
 }
}

export const notifyEmail: NotifyEmail = {
 "state": "none",
 "label": "none",
 "masked": null,
 "available": false,
 "consent": {
  "version": "2026-12c",
  "text": "Tomorrow's workout by email, as well as or instead of Telegram:\n• Your address is stored encrypted. The owner approves you first and sees only a masked form of it in the bot and in the Hub (like a•••@g•••.com).\n• The mail goes through Google (Gmail): they carry your address and the workout (exercises, sets, reps and target weights). The bot's own mail account keeps a copy of each mail it sends, with your address; the owner runs that account.\n• No tracking: no pixel, no rewritten links. The swap and settings links open this bot; the video links open YouTube.\n• I mail you a code once; you type it here to prove the address is yours.\n• /email off stops it at any time and deletes your address from the bot. Copies already sent stay in your inbox and in the bot's sent mail."
 }
}

export const swaps: { items: RememberedSwap[] } = {
 "items": [
  {
   "exercise_id": "barbell-row",
   "name_en": "Barbell bent-over row",
   "replacement_id": "chest-supported-row",
   "replacement_name": "Chest-supported dumbbell row",
   "created_at": "2026-11-30T07:30:00"
  }
 ]
}

export const tomorrowRest: TomorrowPreview = {
 "state": "skipped",
 "for_date": "2026-12-01",
 "reason": "rest",
 "next": {
  "date": "2026-12-02",
  "name": "Lower A"
 }
}

export const tomorrowPlanned: TomorrowPreview = {
 "state": "planned",
 "for_date": "2026-12-02",
 "day": {
  "name": "Lower A",
  "est_min": 50,
  "exercises": [
   {
    "slot_id": 7,
    "exercise_id": "back-squat",
    "name_en": "Barbell back squat",
    "name_lt": "Pritūpimai su štanga ant nugaros",
    "sets": 3,
    "rep_lo": 6,
    "rep_hi": 8,
    "rest_s": 180,
    "measure": "reps",
    "load": "external",
    "target_weight_kg": 80.0,
    "target_reps": [
     6,
     6,
     6
    ],
    "delta_kg": 0.0,
    "suggestion": null,
    "last": {
     "date": "2026-11-25",
     "sets": "80 × 6, 6, 6"
    },
    "known": true,
    "media": {
     "image": {
      "url": "/api/fitness/media/exercises/back-squat-5ca05a95.png",
      "w": 1024,
      "h": 512,
      "alt": "Barbell back squat: start on the left, end on the right",
      "shows": null,
      "of": null
     },
     "steps": [
      "Set the bar in the rack at chest height and step under it so it rests on your upper back.",
      "Hold the bar a little wider than your shoulders, lift it out and step back, feet about shoulder-width apart.",
      "Take a big breath and tighten your belly (brace your core) before you go down.",
      "Bend your knees and hips and sit down, with your knees moving in the same direction as your toes.",
      "Go down until your hip crease (the fold at the top of your legs) is at or below your knees, if your body moves that far with ease.",
      "Stand back up so your hips and chest rise together, and put the bar back in the rack when you finish."
     ],
     "steps_review": true,
     "video": {
      "url": "https://www.youtube.com/watch?v=L4LJs0VFo9w",
      "title": "High Bar Barbell Squat | Nuffield Health",
      "channel": "Nuffield Health",
      "channel_url": "https://www.youtube.com/@nuffieldhealth",
      "seconds": null
     }
    }
   },
   {
    "slot_id": 8,
    "exercise_id": "romanian-deadlift",
    "name_en": "Romanian deadlift",
    "name_lt": "Rumuniška mirties trauka",
    "sets": 3,
    "rep_lo": 8,
    "rep_hi": 10,
    "rest_s": 150,
    "measure": "reps",
    "load": "external",
    "target_weight_kg": 30.0,
    "target_reps": [
     8,
     8,
     8
    ],
    "delta_kg": 2.5,
    "suggestion": {
     "kind": "increase",
     "text": "You hit 10 on every set last time. 30 kg today."
    },
    "last": {
     "date": "2026-11-25",
     "sets": "27.5 × 10, 10, 10"
    },
    "known": true,
    "media": null
   },
   {
    "slot_id": 9,
    "exercise_id": "leg-press",
    "name_en": "Leg press",
    "name_lt": "Kojų spaudimas treniruoklyje",
    "sets": 2,
    "rep_lo": 10,
    "rep_hi": 12,
    "rest_s": 120,
    "measure": "reps",
    "load": "external",
    "target_weight_kg": 40.0,
    "target_reps": [
     10,
     10
    ],
    "delta_kg": 5.0,
    "suggestion": {
     "kind": "increase",
     "text": "You hit 12 on every set last time. 40 kg today."
    },
    "last": {
     "date": "2026-11-25",
     "sets": "35 × 12, 12"
    },
    "known": true,
    "media": null
   },
   {
    "slot_id": 10,
    "exercise_id": "leg-curl",
    "name_en": "Leg curl (lying or seated machine)",
    "name_lt": "Kojų lenkimas treniruoklyje",
    "sets": 2,
    "rep_lo": 10,
    "rep_hi": 15,
    "rest_s": 75,
    "measure": "reps",
    "load": "external",
    "target_weight_kg": 40.0,
    "target_reps": [
     10,
     10
    ],
    "delta_kg": 5.0,
    "suggestion": {
     "kind": "increase",
     "text": "You hit 15 on every set last time. 40 kg today."
    },
    "last": {
     "date": "2026-11-25",
     "sets": "35 × 15, 15"
    },
    "known": true,
    "media": null
   },
   {
    "slot_id": 11,
    "exercise_id": "machine-calf-raise",
    "name_en": "Standing calf raise (machine)",
    "name_lt": "Stovimi blauzdų kėlimai treniruoklyje",
    "sets": 2,
    "rep_lo": 10,
    "rep_hi": 15,
    "rest_s": 60,
    "measure": "reps",
    "load": "external",
    "target_weight_kg": 40.0,
    "target_reps": [
     10,
     10
    ],
    "delta_kg": 5.0,
    "suggestion": {
     "kind": "increase",
     "text": "You hit 15 on every set last time. 40 kg today."
    },
    "last": {
     "date": "2026-11-25",
     "sets": "35 × 15, 15"
    },
    "known": true,
    "media": null
   },
   {
    "slot_id": 12,
    "exercise_id": "plank",
    "name_en": "Plank",
    "name_lt": "Lenta",
    "sets": 2,
    "rep_lo": 30,
    "rep_hi": 60,
    "rest_s": 60,
    "measure": "seconds",
    "load": "bodyweight",
    "target_weight_kg": null,
    "target_reps": [
     50,
     50
    ],
    "delta_kg": null,
    "suggestion": null,
    "last": {
     "date": "2026-11-25",
     "sets": "45 s, 45 s"
    },
    "known": true,
    "media": null
   }
  ]
 },
 "is_deload": false,
 "experience": "some",
 "experience_label": "Intermediate",
 "recovery": null
}

export const insights: Insights = {
 "weeks": 8,
 "week": "2026-W49",
 "strength": [
  {
   "exercise_id": "bench-press",
   "name_en": "Barbell bench press",
   "unit": "kg",
   "now": 84.0,
   "then_4w": 84.0,
   "then_12w": null,
   "change_4w": 0.0,
   "change_4w_pct": 0.0,
   "change_12w": null,
   "change_12w_pct": null,
   "trend": "stalled",
   "sessions": 4
  },
  {
   "exercise_id": "barbell-row",
   "name_en": "Barbell bent-over row",
   "unit": "kg",
   "now": 36.67,
   "then_4w": 26.67,
   "then_12w": null,
   "change_4w": 10.0,
   "change_4w_pct": 37.5,
   "change_12w": null,
   "change_12w_pct": null,
   "trend": "up",
   "sessions": 4
  },
  {
   "exercise_id": "back-squat",
   "name_en": "Barbell back squat",
   "unit": "kg",
   "now": 96.0,
   "then_4w": null,
   "then_12w": null,
   "change_4w": null,
   "change_4w_pct": null,
   "change_12w": null,
   "change_12w_pct": null,
   "trend": "stalled",
   "sessions": 4
  },
  {
   "exercise_id": "pull-up",
   "name_en": "Pull-up",
   "unit": "reps",
   "now": 12.0,
   "then_4w": null,
   "then_12w": null,
   "change_4w": null,
   "change_4w_pct": null,
   "change_12w": null,
   "change_12w_pct": null,
   "trend": "stalled",
   "sessions": 4
  },
  {
   "exercise_id": "incline-dumbbell-press",
   "name_en": "Incline dumbbell press",
   "unit": "kg",
   "now": 36.4,
   "then_4w": null,
   "then_12w": null,
   "change_4w": null,
   "change_4w_pct": null,
   "change_12w": null,
   "change_12w_pct": null,
   "trend": "up",
   "sessions": 4
  },
  {
   "exercise_id": "deadlift",
   "name_en": "Conventional deadlift",
   "unit": "kg",
   "now": 34.83,
   "then_4w": null,
   "then_12w": null,
   "change_4w": null,
   "change_4w_pct": null,
   "change_12w": null,
   "change_12w_pct": null,
   "trend": "up",
   "sessions": 4
  }
 ],
 "volume": {
  "weeks": [
   "2026-W42",
   "2026-W43",
   "2026-W44",
   "2026-W45",
   "2026-W46",
   "2026-W47",
   "2026-W48",
   "2026-W49"
  ],
  "band": [
   10,
   20
  ],
  "groups": [
   {
    "id": "chest",
    "sets": [
     0.0,
     0.0,
     0.0,
     9.5,
     9.5,
     9.5,
     9.5,
     0.0
    ],
    "avg_4w": 9.5,
    "word": "below"
   },
   {
    "id": "back",
    "sets": [
     0.0,
     0.0,
     0.0,
     14.0,
     14.0,
     14.0,
     14.0,
     0.0
    ],
    "avg_4w": 14.0,
    "word": "in_range"
   },
   {
    "id": "shoulders",
    "sets": [
     0.0,
     0.0,
     0.0,
     16.5,
     16.5,
     16.5,
     16.5,
     0.0
    ],
    "avg_4w": 16.5,
    "word": "in_range"
   },
   {
    "id": "biceps",
    "sets": [
     0.0,
     0.0,
     0.0,
     8.0,
     8.0,
     8.0,
     8.0,
     0.0
    ],
    "avg_4w": 8.0,
    "word": "below"
   },
   {
    "id": "triceps",
    "sets": [
     0.0,
     0.0,
     0.0,
     6.5,
     6.5,
     6.5,
     6.5,
     0.0
    ],
    "avg_4w": 6.5,
    "word": "below"
   },
   {
    "id": "quads",
    "sets": [
     0.0,
     0.0,
     0.0,
     11.5,
     11.5,
     11.5,
     11.5,
     0.0
    ],
    "avg_4w": 11.5,
    "word": "in_range"
   },
   {
    "id": "hamstrings",
    "sets": [
     0.0,
     0.0,
     0.0,
     9.5,
     9.5,
     9.5,
     9.5,
     0.0
    ],
    "avg_4w": 9.5,
    "word": "below"
   },
   {
    "id": "glutes",
    "sets": [
     0.0,
     0.0,
     0.0,
     18.0,
     18.0,
     18.0,
     18.0,
     0.0
    ],
    "avg_4w": 18.0,
    "word": "in_range"
   },
   {
    "id": "calves",
    "sets": [
     0.0,
     0.0,
     0.0,
     5.0,
     5.0,
     5.0,
     5.0,
     0.0
    ],
    "avg_4w": 5.0,
    "word": "below"
   },
   {
    "id": "core",
    "sets": [
     0.0,
     0.0,
     0.0,
     8.5,
     8.5,
     8.5,
     8.5,
     0.0
    ],
    "avg_4w": 8.5,
    "word": "below"
   }
  ]
 },
 "as_planned": {
  "weeks": 4,
  "as_planned": 4,
  "items": [
   {
    "week": "2026-W45",
    "planned": 4,
    "done": 4
   },
   {
    "week": "2026-W46",
    "planned": 4,
    "done": 4
   },
   {
    "week": "2026-W47",
    "planned": 4,
    "done": 4
   },
   {
    "week": "2026-W48",
    "planned": 4,
    "done": 4
   }
  ]
 },
 "effort": {
  "weeks": [
   {
    "week": "2026-W42",
    "sessions": 0,
    "rated": 0,
    "load": null
   },
   {
    "week": "2026-W43",
    "sessions": 0,
    "rated": 0,
    "load": null
   },
   {
    "week": "2026-W44",
    "sessions": 0,
    "rated": 0,
    "load": null
   },
   {
    "week": "2026-W45",
    "sessions": 4,
    "rated": 0,
    "load": null
   },
   {
    "week": "2026-W46",
    "sessions": 4,
    "rated": 0,
    "load": null
   },
   {
    "week": "2026-W47",
    "sessions": 4,
    "rated": 0,
    "load": null
   },
   {
    "week": "2026-W48",
    "sessions": 4,
    "rated": 0,
    "load": null
   },
   {
    "week": "2026-W49",
    "sessions": 0,
    "rated": 0,
    "load": null
   }
  ],
  "last_week": null
 }
}

export const watchOn: Watch = {
 "on": true,
 "activities": 0,
 "days": 0,
 "consent": {
  "version": "2026-12",
  "text": "Keep watch data? I store totals, heart-rate zones and set times. Not the file, not where you were."
 },
 "max_bytes": 8388608
}

export const watchOff: Watch = {
 "on": false,
 "activities": 0,
 "days": 0,
 "consent": {
  "version": "2026-12",
  "text": "Keep watch data? I store totals, heart-rate zones and set times. Not the file, not where you were."
 },
 "max_bytes": 8388608
}

export const workoutWithWatch: Workout = {
 "id": 1,
 "date": "2026-11-02",
 "kind": "strength",
 "name": "Upper A",
 "status": "finished",
 "is_deload": false,
 "started_at": "2026-11-02T18:00:00",
 "finished_at": "2026-11-02T19:00:00",
 "rpe": null,
 "exercises": [
  {
   "id": 1,
   "order": 0,
   "exercise_id": "bench-press",
   "name_en": "Barbell bench press",
   "measure": "reps",
   "load": "external",
   "step_kg": 2.5,
   "sets_planned": 3,
   "rep_lo": 5,
   "rep_hi": 8,
   "rest_s": 180,
   "note": null,
   "swapped_from": null,
   "last": null,
   "suggestion": null,
   "sets": [
    {
     "client_id": "demo-1-1-0",
     "set_index": 0,
     "weight_kg": 70.0,
     "reps": 6,
     "seconds": null,
     "done": true,
     "done_at": "2026-11-02T18:00:00",
     "is_warmup": false,
     "prefill": false
    },
    {
     "client_id": "demo-1-1-1",
     "set_index": 1,
     "weight_kg": 70.0,
     "reps": 6,
     "seconds": null,
     "done": true,
     "done_at": "2026-11-02T18:00:00",
     "is_warmup": false,
     "prefill": false
    },
    {
     "client_id": "demo-1-1-2",
     "set_index": 2,
     "weight_kg": 70.0,
     "reps": 6,
     "seconds": null,
     "done": true,
     "done_at": "2026-11-02T18:00:00",
     "is_warmup": false,
     "prefill": false
    }
   ]
  },
  {
   "id": 2,
   "order": 1,
   "exercise_id": "barbell-row",
   "name_en": "Barbell bent-over row",
   "measure": "reps",
   "load": "external",
   "step_kg": 2.5,
   "sets_planned": 3,
   "rep_lo": 6,
   "rep_hi": 10,
   "rest_s": 150,
   "note": null,
   "swapped_from": null,
   "last": null,
   "suggestion": null,
   "sets": [
    {
     "client_id": "demo-1-2-0",
     "set_index": 0,
     "weight_kg": 20.0,
     "reps": 10,
     "seconds": null,
     "done": true,
     "done_at": "2026-11-02T18:00:00",
     "is_warmup": false,
     "prefill": false
    },
    {
     "client_id": "demo-1-2-1",
     "set_index": 1,
     "weight_kg": 20.0,
     "reps": 10,
     "seconds": null,
     "done": true,
     "done_at": "2026-11-02T18:00:00",
     "is_warmup": false,
     "prefill": false
    },
    {
     "client_id": "demo-1-2-2",
     "set_index": 2,
     "weight_kg": 20.0,
     "reps": 10,
     "seconds": null,
     "done": true,
     "done_at": "2026-11-02T18:00:00",
     "is_warmup": false,
     "prefill": false
    }
   ]
  },
  {
   "id": 3,
   "order": 2,
   "exercise_id": "overhead-press",
   "name_en": "Standing barbell overhead press",
   "measure": "reps",
   "load": "external",
   "step_kg": 2.5,
   "sets_planned": 3,
   "rep_lo": 8,
   "rep_hi": 12,
   "rest_s": 120,
   "note": null,
   "swapped_from": null,
   "last": null,
   "suggestion": null,
   "sets": [
    {
     "client_id": "demo-1-3-0",
     "set_index": 0,
     "weight_kg": 20.0,
     "reps": 12,
     "seconds": null,
     "done": true,
     "done_at": "2026-11-02T18:00:00",
     "is_warmup": false,
     "prefill": false
    },
    {
     "client_id": "demo-1-3-1",
     "set_index": 1,
     "weight_kg": 20.0,
     "reps": 12,
     "seconds": null,
     "done": true,
     "done_at": "2026-11-02T18:00:00",
     "is_warmup": false,
     "prefill": false
    },
    {
     "client_id": "demo-1-3-2",
     "set_index": 2,
     "weight_kg": 20.0,
     "reps": 12,
     "seconds": null,
     "done": true,
     "done_at": "2026-11-02T18:00:00",
     "is_warmup": false,
     "prefill": false
    }
   ]
  },
  {
   "id": 4,
   "order": 3,
   "exercise_id": "lat-pulldown",
   "name_en": "Lat pulldown",
   "measure": "reps",
   "load": "external",
   "step_kg": 5.0,
   "sets_planned": 3,
   "rep_lo": 8,
   "rep_hi": 12,
   "rest_s": 120,
   "note": null,
   "swapped_from": null,
   "last": null,
   "suggestion": null,
   "sets": [
    {
     "client_id": "demo-1-4-0",
     "set_index": 0,
     "weight_kg": 20.0,
     "reps": 12,
     "seconds": null,
     "done": true,
     "done_at": "2026-11-02T18:00:00",
     "is_warmup": false,
     "prefill": false
    },
    {
     "client_id": "demo-1-4-1",
     "set_index": 1,
     "weight_kg": 20.0,
     "reps": 12,
     "seconds": null,
     "done": true,
     "done_at": "2026-11-02T18:00:00",
     "is_warmup": false,
     "prefill": false
    },
    {
     "client_id": "demo-1-4-2",
     "set_index": 2,
     "weight_kg": 20.0,
     "reps": 12,
     "seconds": null,
     "done": true,
     "done_at": "2026-11-02T18:00:00",
     "is_warmup": false,
     "prefill": false
    }
   ]
  },
  {
   "id": 5,
   "order": 4,
   "exercise_id": "barbell-curl",
   "name_en": "Barbell curl",
   "measure": "reps",
   "load": "external",
   "step_kg": 2.5,
   "sets_planned": 2,
   "rep_lo": 10,
   "rep_hi": 15,
   "rest_s": 75,
   "note": null,
   "swapped_from": null,
   "last": null,
   "suggestion": null,
   "sets": [
    {
     "client_id": "demo-1-5-0",
     "set_index": 0,
     "weight_kg": 20.0,
     "reps": 15,
     "seconds": null,
     "done": true,
     "done_at": "2026-11-02T18:00:00",
     "is_warmup": false,
     "prefill": false
    },
    {
     "client_id": "demo-1-5-1",
     "set_index": 1,
     "weight_kg": 20.0,
     "reps": 15,
     "seconds": null,
     "done": true,
     "done_at": "2026-11-02T18:00:00",
     "is_warmup": false,
     "prefill": false
    }
   ]
  },
  {
   "id": 6,
   "order": 5,
   "exercise_id": "triceps-pushdown",
   "name_en": "Cable triceps pushdown",
   "measure": "reps",
   "load": "external",
   "step_kg": 5.0,
   "sets_planned": 2,
   "rep_lo": 10,
   "rep_hi": 15,
   "rest_s": 75,
   "note": null,
   "swapped_from": null,
   "last": null,
   "suggestion": null,
   "sets": [
    {
     "client_id": "demo-1-6-0",
     "set_index": 0,
     "weight_kg": 20.0,
     "reps": 15,
     "seconds": null,
     "done": true,
     "done_at": "2026-11-02T18:00:00",
     "is_warmup": false,
     "prefill": false
    },
    {
     "client_id": "demo-1-6-1",
     "set_index": 1,
     "weight_kg": 20.0,
     "reps": 15,
     "seconds": null,
     "done": true,
     "done_at": "2026-11-02T18:00:00",
     "is_warmup": false,
     "prefill": false
    }
   ]
  }
 ],
 "device": {
  "id": 1,
  "source": "fit_upload",
  "device": "Garmin Forerunner 265",
  "sport": "strength",
  "sport_label": "Strength",
  "date": "2026-11-02",
  "started_at": "2026-11-02T18:05:00",
  "duration_s": 825,
  "moving_s": null,
  "avg_hr": 118,
  "max_hr": 156,
  "kcal": 310,
  "kcal_rough": true,
  "zones": [
   240,
   300,
   180,
   60,
   0
  ],
  "aerobic_te": 2.4,
  "anaerobic_te": 1.1,
  "load": 62,
  "sets_n": 4,
  "avg_rest_s": 120,
  "planned_rest_s": 126,
  "workout_id": 1,
  "match": "auto"
 }
}

export const activityElsewhere: DeviceActivity = {
 "id": 2,
 "source": "fit_upload",
 "device": "Garmin Forerunner 265",
 "sport": "strength",
 "sport_label": "Strength",
 "date": "2026-11-26",
 "started_at": "2026-11-26T17:00:00",
 "duration_s": 825,
 "moving_s": null,
 "avg_hr": 118,
 "max_hr": 156,
 "kcal": 310,
 "kcal_rough": true,
 "zones": [
  240,
  300,
  180,
  60,
  0
 ],
 "aerobic_te": 2.4,
 "anaerobic_te": 1.1,
 "load": 62,
 "sets_n": 4,
 "avg_rest_s": 120,
 "planned_rest_s": null,
 "workout_id": null,
 "match": "none",
 "sets": [
  {
   "start_s": 300,
   "duration_s": 42,
   "kind": "active",
   "reps": 8,
   "weight_kg": 60.0
  },
  {
   "start_s": 342,
   "duration_s": 120,
   "kind": "rest",
   "reps": null,
   "weight_kg": null
  },
  {
   "start_s": 462,
   "duration_s": 40,
   "kind": "active",
   "reps": 8,
   "weight_kg": 60.0
  },
  {
   "start_s": 502,
   "duration_s": 150,
   "kind": "rest",
   "reps": null,
   "weight_kg": null
  },
  {
   "start_s": 652,
   "duration_s": 45,
   "kind": "active",
   "reps": 7,
   "weight_kg": 60.0
  },
  {
   "start_s": 697,
   "duration_s": 90,
   "kind": "rest",
   "reps": null,
   "weight_kg": null
  },
  {
   "start_s": 787,
   "duration_s": 38,
   "kind": "active",
   "reps": 10,
   "weight_kg": null
  }
 ],
 "duplicate": false,
 "candidates": []
}

/** The level suggestion as `GET /suggestions` gives it (tests/api/test_insights.py's case: a
 * Beginner with 12 training weeks and 24 sessions). */
export const levelSuggestion: Suggestion = {
 "id": 7,
 "kind": "level",
 "key": "level:new",
 "payload": { "from": "new", "to": "some", "from_label": "Beginner", "label": "Intermediate", "training_weeks": 12, "sessions": 24 },
 "created_at": "2026-11-30T07:30:00"
}

/** The owner's panel with two members waiting for the owner's yes to email (masked only). */
export const emailRequests = [
 { "member_id": 2, "name": "Tomas", "masked": "t•••@g•••.com", "asked_at": "2026-11-29T18:02:00", "stamp": 91442013553001 },
 { "member_id": 3, "name": "Rūta", "masked": "r•••@o•••.lt", "asked_at": "2026-11-30T06:40:00", "stamp": 207365114077402 }
]
