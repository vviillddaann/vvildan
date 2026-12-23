import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { I18nProvider } from '@lingui/react'
import './index.css'
import App from './App.jsx'
import { activateLocale, i18n } from './i18n'

// Telegram may be unreachable (e.g. blocked in Russia). Never wait on it for
// regular browser visits, and give up quickly if it does not answer.
function loadTelegramSdk(timeoutMs = 3000) {
  const insideTelegram = /tgWebAppData|tgWebAppVersion/.test(window.location.hash)
  if (!insideTelegram || window.Telegram?.WebApp) return Promise.resolve()
  return new Promise((resolve) => {
    const script = document.createElement('script')
    const done = () => { clearTimeout(timer); resolve() }
    const timer = setTimeout(done, timeoutMs)
    script.src = 'https://telegram.org/js/telegram-web-app.js?63'
    script.async = true
    script.onload = done
    script.onerror = done
    document.head.appendChild(script)
  })
}

Promise.all([activateLocale(), loadTelegramSdk()]).then(() => {
  createRoot(document.getElementById('root')).render(
    <StrictMode>
      <I18nProvider i18n={i18n}>
        <App />
      </I18nProvider>
    </StrictMode>,
  )
})
