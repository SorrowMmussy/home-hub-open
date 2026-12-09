// Blocking and tiny on purpose: sets the theme before first paint (no flash).
// Mirrors src/theme.tsx. DARK_IDS must list every dark-base theme in src/themes.ts;
// src/theme.test.tsx fails if the two drift apart.
;(function () {
  var DARK_IDS = [
    'dark', 'ember', 'ruby', 'forest', 'midnight', 'violet', 'copper', 'slate', 'teal', 'amber',
    'indigo', 'aurora', 'nebula',
  ]
  var LIGHT_IDS = ['light', 'sage', 'apricot', 'lavender', 'sky', 'rose', 'sand']
  var id = 'dark'
  try {
    var saved = localStorage.getItem('hh-theme')
    if (saved === 'system') {
      var mq = window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)')
      id = mq && mq.matches ? 'dark' : 'light'
    } else if (DARK_IDS.indexOf(saved) !== -1 || LIGHT_IDS.indexOf(saved) !== -1) {
      id = saved
    }
  } catch (e) {
    /* storage blocked: keep the default */
  }
  var isDark = DARK_IDS.indexOf(id) !== -1
  var root = document.documentElement
  root.setAttribute('data-theme', id)
  root.classList.toggle('dark', isDark)
  root.style.colorScheme = isDark ? 'dark' : 'light'
})()
