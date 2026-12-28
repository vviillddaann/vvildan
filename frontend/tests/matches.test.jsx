import { screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { fakeBackend } from './backend'
import { amina, dubai, kazan, request } from './data'
import { renderApp } from './render'

describe('matches', () => {
  it('names the other person and describes the request they matched', async () => {
    fakeBackend({
      'GET /api/matches': [{
        id: 4,
        status: 'proposed',
        created_at: '2030-03-01T10:00:00Z',
        is_new: false,
        is_candidate: true,
        own_request: request(),
        matching_request: request({ id: 9, role: 'courier', departure_cities: [dubai], arrival_cities: [kazan] }),
        matching_user: amina,
      }],
    })
    const user = renderApp()

    await user.click(await screen.findByRole('button', { name: 'Matches' }))

    expect(await screen.findByText('Amina')).toBeInTheDocument()
    expect(screen.getByText(/^Your request: Kazan → Dubai, .*2030/)).toBeInTheDocument()
    expect(screen.queryByText(/Matched with|#7/)).not.toBeInTheDocument()
  })
})
