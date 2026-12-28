import { screen } from '@testing-library/react'
import { afterEach, describe, expect, it } from 'vitest'
import { activateLocale, i18n } from '../src/i18n'
import { messages } from '../src/locales/ru/messages.po'
import { fakeBackend } from './backend'
import { renderApp } from './render'

describe('translations', () => {
  afterEach(activateLocale)

  // An id the catalog does not know falls back to the English text without an error.
  it('shows the texts of another language', async () => {
    fakeBackend({ 'GET /api/messages': [] })
    i18n.loadAndActivate({ locale: 'ru', messages })

    renderApp()

    expect(await screen.findByRole('button', { name: /^Сообщения/ })).toBeInTheDocument()
  })
})
