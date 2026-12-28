import { screen, waitFor, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { failure, fakeBackend } from './backend'
import { amina, message, request } from './data'
import { renderApp } from './render'

const dialogs = [{ id: 3, other_user: amina, latest_message: message(), unread_count: 1 }]
const thread = (...messages) => ({ id: 3, other_user: amina, messages: [message(), ...messages] })
const reply = message({ id: 2, body: 'Yes, I can', is_mine: true })
const replyField = () => screen.getByPlaceholderText('Write your message...')
const match = {
  id: 4,
  status: 'proposed',
  created_at: '2030-03-01T10:00:00Z',
  is_new: false,
  is_candidate: true,
  own_request: request(),
  matching_request: request({ id: 9, role: 'courier' }),
  matching_user: amina,
}
// A validation error, as the API sends it.
const invalid = failure(422, [{ loc: ['body', 'body'], msg: 'String should have at least 1 character' }])

async function openMessages() {
  const user = renderApp()
  await user.click(await screen.findByRole('button', { name: /^Messages/ }))
  return user
}

async function openThread() {
  const user = await openMessages()
  await user.click(await screen.findByRole('button', { name: /Amina/ }))
  await screen.findByText('@amina_test')
  return user
}

describe('messages', () => {
  it('lists dialogs and marks an opened one as read', async () => {
    let unread = 1
    fakeBackend({
      'GET /api/messages': () => [{ ...dialogs[0], unread_count: unread }],
      'GET /api/messages/3': () => {
        unread = 0
        return thread()
      },
    })
    const user = await openMessages()

    const card = await screen.findByRole('button', { name: /Amina/ })
    expect(card).toHaveTextContent('Can you take a parcel?')
    expect(screen.getByRole('status', { name: 'Unread messages' })).toBeInTheDocument()

    await user.click(card)
    expect(await screen.findByText('@amina_test')).toBeInTheDocument()
    await waitFor(() => expect(
      screen.queryByRole('status', { name: 'Unread messages' }),
    ).not.toBeInTheDocument())
  })

  it('sends a reply and empties the field', async () => {
    const calls = fakeBackend({
      'GET /api/messages': dialogs,
      'GET /api/messages/3': thread(),
      'POST /api/messages/3': thread(reply),
    })
    const user = await openThread()

    await user.type(replyField(), 'Yes, I can ')
    await user.click(screen.getByRole('button', { name: 'Send' }))

    await waitFor(() => expect(replyField()).toHaveValue(''))
    expect(screen.getByText('Yes, I can')).toBeInTheDocument()
    expect(calls.find((call) => call.route === 'POST /api/messages/3').body).toEqual({ body: 'Yes, I can' })
  })

  it('keeps the text when a reply fails', async () => {
    fakeBackend({
      'GET /api/messages': dialogs,
      'GET /api/messages/3': thread(),
      'POST /api/messages/3': failure(500),
    })
    const user = await openThread()

    await user.type(replyField(), 'Yes, I can')
    await user.click(screen.getByRole('button', { name: 'Send' }))

    await waitFor(() => expect(window.alert).toHaveBeenCalledWith('Could not send your message.'))
    expect(replyField()).toHaveValue('Yes, I can')
  })

  it('shows a readable message when the API refuses a reply', async () => {
    fakeBackend({
      'GET /api/messages': dialogs,
      'GET /api/messages/3': thread(),
      'POST /api/messages/3': invalid,
    })
    const user = await openThread()

    await user.type(replyField(), 'Yes, I can')
    await user.click(screen.getByRole('button', { name: 'Send' }))

    await waitFor(() => expect(window.alert).toHaveBeenCalledWith('Could not send your message.'))
  })

  it('shows a readable message when the API refuses a message to a match', async () => {
    fakeBackend({ 'GET /api/matches': [match], 'POST /api/messages/from-match': invalid })
    const user = renderApp()

    await user.click(await screen.findByRole('button', { name: 'Matches' }))
    await user.click(await screen.findByRole('button', { name: 'Write message' }))
    const composer = screen.getByRole('dialog', { name: 'Message to Amina' })
    await user.type(within(composer).getByRole('textbox'), 'Yes, I can')
    await user.click(within(composer).getByRole('button', { name: 'Send' }))

    await waitFor(() => expect(window.alert).toHaveBeenCalledWith('Could not send your message.'))
  })

  it('starts a conversation from a match', async () => {
    const calls = fakeBackend({
      'GET /api/matches': [match],
      'POST /api/messages/from-match': thread(reply),
      'GET /api/messages/3': thread(reply),
    })
    const user = renderApp()

    await user.click(await screen.findByRole('button', { name: 'Matches' }))
    await user.click(await screen.findByRole('button', { name: 'Write message' }))
    const composer = screen.getByRole('dialog', { name: 'Message to Amina' })
    await user.type(within(composer).getByRole('textbox'), 'Yes, I can')
    await user.click(within(composer).getByRole('button', { name: 'Send' }))

    expect(await screen.findByText('@amina_test')).toBeInTheDocument()
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(screen.getByText('Yes, I can')).toBeInTheDocument()
    expect(calls.find((call) => call.route === 'POST /api/messages/from-match').body).toEqual({
      own_request_id: 7,
      matching_request_id: 9,
      body: 'Yes, I can',
    })
  })

  it('says when the messages could not be loaded', async () => {
    fakeBackend({ 'GET /api/messages': failure(500) })
    await openMessages()

    expect(await screen.findByText('Could not load your messages.')).toBeInTheDocument()
  })
})
