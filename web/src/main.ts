import { createApp, watch } from 'vue'
import { createRouter, createWebHistory } from 'vue-router'
import { installLanguage } from './webLanguage'
import App from './App.vue'
import './style.css'
import './assistant.css'
import './speech.css'
import './memory.css'
import './calendar.css'
import './payroll.css'
import './documents.css'
import './appearance.css'
import './membership.css'
import './admin.css'
import './workspace.css'
import { redirectLegacyAdminSettings } from './adminNavigation'
import { applyAppearance, watchSystemTheme } from './theme'
import { installDialogs } from './dialogs'
import { installErrorReporting } from './errorReporting'
import { ui } from './api'
import UiButton from './components/ui/UiButton.vue'
import UiCheckbox from './components/ui/UiCheckbox.vue'
import UiDatePicker from './components/ui/UiDatePicker.vue'
import UiDialog from './components/ui/UiDialog.vue'
import UiField from './components/ui/UiField.vue'
import UiInput from './components/ui/UiInput.vue'
import UiLoadState from './components/ui/UiLoadState.vue'
import UiSelect from './components/ui/UiSelect.vue'
const stopLanguage = await installLanguage()
if (import.meta.hot) import.meta.hot.dispose(stopLanguage)
const stopSystemTheme = watchSystemTheme(dark => { ui.systemDark = dark })
if (import.meta.hot) import.meta.hot.dispose(stopSystemTheme)
watch([() => ui.user?.user_id, () => ui.user?.theme_color, () => ui.user?.theme_mode, () => ui.themePreview, () => ui.systemDark], () => {
  const preview = ui.themePreview
  const ownPreview = ui.user && preview && preview.userId === ui.user.user_id ? preview : null
  applyAppearance(ownPreview?.color || ui.user?.theme_color, ownPreview?.mode || ui.user?.theme_mode, ui.systemDark)
}, { immediate: true, flush:'sync' })
const router = createRouter({ history: createWebHistory('/app/'), routes: [{ path: '/:page?', component: App }], scrollBehavior: () => ({ top: 0 }) })
router.beforeEach(to => { ui.error = ''; ui.message = ''; return redirectLegacyAdminSettings(to) })
const app = createApp(App).use(router)
const stopReporting = watch(() => ui.user?.error_reporting === true, (enabled, _, onCleanup) => {
  if (enabled) onCleanup(installErrorReporting(app))
}, { immediate: true, flush: 'sync' })
if (import.meta.hot) import.meta.hot.dispose(stopReporting)
app
  .component('UiButton', UiButton).component('UiCheckbox', UiCheckbox)
  .component('UiDialog', UiDialog)
  .component('UiLoadState', UiLoadState)
  .component('UiDatePicker', UiDatePicker).component('UiField', UiField)
  .component('UiInput', UiInput).component('UiSelect', UiSelect).mount('#app')

installDialogs()
