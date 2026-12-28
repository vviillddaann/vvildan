import { I18nProvider } from '@lingui/react'
import { render } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import App from '../src/App'
import { i18n } from '../src/i18n'

// Opens the app as a signed-in browser user and returns the user who clicks and types.
export function renderApp() {
  localStorage.setItem('access_token', 'test-token')
  const user = userEvent.setup()
  render(
    <I18nProvider i18n={i18n}>
      <App />
    </I18nProvider>,
  )
  return user
}
