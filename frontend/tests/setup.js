import '@testing-library/jest-dom/vitest'
import { cleanup, configure } from '@testing-library/react'
import { afterEach, beforeEach, expect, vi } from 'vitest'
import { activateLocale } from '../src/i18n'
import { resetBackend } from './backend'

configure({ asyncUtilTimeout: 5000 })
// jsdom reports an English browser, so the tests read the English texts.
await activateLocale()
// jsdom has no layout, so it does not implement scrolling.
Element.prototype.scrollIntoView = () => {}

beforeEach(() => {
  vi.spyOn(window, 'alert').mockImplementation(() => {})
})

afterEach(() => {
  cleanup()
  localStorage.clear()
  // The app logs a failed request and carries on, so a request nobody expected fails here.
  expect(resetBackend()).toEqual([])
})
