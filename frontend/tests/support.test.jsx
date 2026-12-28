import { screen, waitFor } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { failure, fakeBackend } from './backend'
import { renderApp } from './render'

async function writeToSupport() {
  const user = renderApp()
  await user.click(await screen.findByRole('button', { name: 'Help' }))
  await user.type(screen.getByPlaceholderText('Write your message...'), 'Hi')
  await user.click(screen.getByRole('button', { name: 'Send' }))
}

describe('support', () => {
  it('says when too many messages were sent', async () => {
    fakeBackend({ 'POST /api/support': failure(429) })

    await writeToSupport()

    await waitFor(() => expect(window.alert).toHaveBeenCalledWith('Too many messages. Try again later'))
  })
})
