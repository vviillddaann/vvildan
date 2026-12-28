import { screen, waitFor, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { failure, fakeBackend, page } from './backend'
import { request } from './data'
import { renderApp } from './render'

async function openMyRequests() {
  const user = renderApp()
  await user.click(await screen.findByRole('button', { name: 'My Requests' }))
  return user
}

const listings = (calls) => calls.filter((call) => call.route === 'GET /api/requests')

describe('my requests', () => {
  it('lists each request with its route, dates and status', async () => {
    fakeBackend({
      'GET /api/requests': page([
        request(),
        request({ id: 8, date_to: null, status: 'cancelled' }),
      ]),
    })
    await openMyRequests()

    const first = await screen.findByRole('button', { name: /#7/ })
    expect(first).toHaveTextContent('Kazan → Dubai')
    expect(first).toHaveTextContent('5 March 2030 – 9 March 2030')
    expect(first).toHaveTextContent('Active')
    const second = screen.getByRole('button', { name: /#8/ })
    expect(second).toHaveTextContent('5 March 2030 – No end date')
    expect(second).toHaveTextContent('Cancelled')
  })

  it('opens a request and cancels it', async () => {
    let current = request()
    const calls = fakeBackend({
      'GET /api/requests': () => page([current]),
      'PATCH /api/requests/7/status': () => {
        current = request({ status: 'cancelled', can_cancel: false, can_reactivate: true })
        return current
      },
    })
    const user = await openMyRequests()

    await user.click(await screen.findByRole('button', { name: /#7/ }))
    const details = screen.getByRole('dialog', { name: 'Looking for courier' })
    expect(details).toHaveTextContent('Kazan, Russia')
    expect(details).toHaveTextContent('Dubai, UAE')
    expect(details).toHaveTextContent('Documents')
    await user.click(within(details).getByRole('button', { name: 'Cancel request' }))

    expect(await within(details).findByRole('button', { name: 'Reactivate request' })).toBeEnabled()
    expect(details).toHaveTextContent('Cancelled')
    expect(calls.find((call) => call.route.startsWith('PATCH')).body).toEqual({ status: 'cancelled' })
    await user.click(within(details).getByRole('button', { name: 'Close' }))
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: /#7/ })).toHaveTextContent('Cancelled')
  })

  it('shows a readable message when a change of status is refused', async () => {
    fakeBackend({
      'GET /api/requests': page([request()]),
      'PATCH /api/requests/7/status': failure(422, [{ msg: 'Input should be a valid string' }]),
    })
    const user = await openMyRequests()

    await user.click(await screen.findByRole('button', { name: /#7/ }))
    await user.click(screen.getByRole('button', { name: 'Cancel request' }))

    await waitFor(() => expect(window.alert).toHaveBeenCalledWith('Could not update this request.'))
  })

  it('renews an expired sign-in and loads the requests', async () => {
    const calls = fakeBackend({
      'GET /api/requests': ({ authorization }) => (
        authorization === 'Bearer new-token' ? page([request()]) : failure(401)
      ),
      'POST /api/auth/refresh': { access_token: 'new-token' },
    })
    await openMyRequests()

    expect(await screen.findByRole('button', { name: /#7/ })).toBeInTheDocument()
    expect(listings(calls).map((call) => call.authorization))
      .toEqual(['Bearer test-token', 'Bearer new-token'])
  })

  it('asks the server for the chosen status and page', async () => {
    const calls = fakeBackend({
      'GET /api/requests': ({ params }) => page(
        [request({ id: params.page })],
        { page: params.page, total: 11, pages: 2 },
      ),
    })
    const user = await openMyRequests()

    await user.click(await screen.findByRole('button', { name: 'Next' }))
    expect(await screen.findByRole('button', { name: /#2/ })).toBeInTheDocument()
    expect(listings(calls).at(-1).params).toMatchObject({ page: 2 })

    await user.selectOptions(screen.getByLabelText('Status'), 'completed')
    expect(await screen.findByRole('button', { name: /#1/ })).toBeInTheDocument()
    expect(listings(calls).at(-1).params).toMatchObject({ page: 1, status: 'completed' })
  })

  it('says when there are no requests', async () => {
    fakeBackend()
    await openMyRequests()

    expect(await screen.findByText('No requests with this status.')).toBeInTheDocument()
  })

  it('says when the requests could not be loaded', async () => {
    fakeBackend({ 'GET /api/requests': failure(500) })
    await openMyRequests()

    expect(await screen.findByText('Could not load your requests.')).toBeInTheDocument()
  })
})
