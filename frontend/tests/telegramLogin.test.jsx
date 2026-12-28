import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import TelegramLogin from '../src/TelegramLogin'
import { fakeBackend } from './backend'

describe('browser login', () => {
  afterEach(() => { delete window.Telegram })

  // Without `write` the bot cannot message someone who never started it.
  it('asks to let the bot message the user', async () => {
    const auth = vi.fn()
    window.Telegram = { Login: { auth, close: () => {} } }
    fakeBackend({ 'GET /api/auth/telegram/config': { client_id: 1, nonce: 'n', bot_username: 'bot' } })
    const user = userEvent.setup()

    render(<TelegramLogin onLogin={() => {}} registrationMessage="" />)
    const button = screen.getByRole('button', { name: 'Log in with Telegram' })
    await waitFor(() => expect(button).toBeEnabled())
    await user.click(button)

    expect(auth).toHaveBeenCalledWith(
      expect.objectContaining({ scope: ['profile', 'write'] }), expect.any(Function),
    )
  })
})
