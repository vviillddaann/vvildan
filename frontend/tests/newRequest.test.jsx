import { screen, waitFor } from '@testing-library/react'
import { addDays, format } from 'date-fns'
import { describe, expect, it } from 'vitest'
import { failure, fakeBackend, page } from './backend'
import { dubai, kazan, request, searchResult } from './data'
import { renderApp } from './render'

// The date pickers refuse past days, so the dates are counted from today.
const inTenDays = addDays(new Date(), 10)
const inTwelveDays = addDays(new Date(), 12)
const typed = (date) => format(date, 'MM/dd/yyyy')
const sent = (date) => format(date, 'yyyy-MM-dd')

const search = ({ params }) => [kazan, dubai]
  .filter((city) => city.name.toLowerCase().startsWith(params.q.toLowerCase()))
  .map(searchResult)

const creations = (calls) => calls.filter((call) => call.route === 'POST /api/requests')

async function chooseCity(user, field, city) {
  await user.type(screen.getByRole('combobox', { name: field }), city.name.slice(0, 3))
  await user.click(await screen.findByRole('option', { name: `${city.name}, ${city.country_name}` }))
}

async function enterDate(user, field, date) {
  await user.type(screen.getByLabelText(field), typed(date))
  await user.keyboard('{Escape}')
}

const addAnother = (field) => screen.queryByRole('button', { name: `${field}: Enter a city` })

const submit = (user) => user.click(screen.getByRole('button', { name: 'Submit request' }))

describe('new request', () => {
  it('sends what a sender filled in and clears the form', async () => {
    const saved = []
    const calls = fakeBackend({
      'GET /api/search': search,
      'GET /api/requests': () => page(saved),
      'POST /api/requests': () => {
        saved.push(request())
        return request()
      },
    })
    const user = renderApp()

    await enterDate(user, 'From date', inTenDays)
    await enterDate(user, 'To date', inTwelveDays)
    await chooseCity(user, 'Departure city', kazan)
    await chooseCity(user, 'Arrival city', dubai)
    expect(calls.find((call) => call.route === 'GET /api/search').params)
      .toEqual({ q: 'Kaz', language: 'en' })
    expect(addAnother('Departure city')).toBeInTheDocument()
    await user.type(screen.getByLabelText('Baggage comments'), 'Documents')
    await submit(user)

    await waitFor(() => expect(window.alert).toHaveBeenCalledWith('Form submitted!'))
    expect(creations(calls)).toEqual([expect.objectContaining({
      authorization: 'Bearer test-token',
      body: {
        role: 'sender',
        dateFrom: sent(inTenDays),
        dateTo: sent(inTwelveDays),
        departureCityIds: [kazan.id],
        arrivalCityIds: [dubai.id],
        baggageComments: 'Documents',
      },
    })])
    expect(screen.getByLabelText('From date')).toHaveValue('')
    expect(screen.getByLabelText('Baggage comments')).toHaveValue('')
    expect(screen.queryByText('Kazan, Russia')).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'My Requests' }))
    expect(screen.getByRole('button', { name: /#7/ })).toHaveTextContent('Kazan → Dubai')
  })

  it('sends a courier one date and one city each way', async () => {
    const calls = fakeBackend({
      'GET /api/search': search,
      'POST /api/requests': request({ role: 'courier' }),
    })
    const user = renderApp()

    await user.selectOptions(await screen.findByLabelText('Role'), 'courier')
    await enterDate(user, 'Date', inTenDays)
    await chooseCity(user, 'Departure city', kazan)
    await chooseCity(user, 'Arrival city', dubai)
    expect(addAnother('Departure city')).not.toBeInTheDocument()
    expect(addAnother('Arrival city')).not.toBeInTheDocument()
    await submit(user)

    await waitFor(() => expect(creations(calls)).toHaveLength(1))
    expect(creations(calls)[0].body).toMatchObject({
      role: 'courier',
      dateFrom: sent(inTenDays),
      dateTo: sent(inTenDays),
      departureCityIds: [kazan.id],
      arrivalCityIds: [dubai.id],
    })
  })

  it('keeps the comment within what the API accepts', async () => {
    const calls = fakeBackend({
      'GET /api/search': search,
      'POST /api/requests': request(),
    })
    const user = renderApp()
    // The longest comment `RequestCreateSchema` takes.
    const longest = 'a'.repeat(512)

    await enterDate(user, 'From date', inTenDays)
    await chooseCity(user, 'Departure city', kazan)
    await chooseCity(user, 'Arrival city', dubai)
    await user.click(screen.getByLabelText('Baggage comments'))
    await user.paste(`${longest}b`)
    expect(screen.getByLabelText('Baggage comments')).toHaveValue(longest)
    await submit(user)

    await waitFor(() => expect(creations(calls)).toHaveLength(1))
    expect(creations(calls)[0].body.baggageComments).toBe(longest)
  })

  it('asks a sender for a date before sending anything', async () => {
    const calls = fakeBackend({ 'GET /api/search': search })
    const user = renderApp()

    await chooseCity(user, 'Departure city', kazan)
    await chooseCity(user, 'Arrival city', dubai)
    await submit(user)

    expect(window.alert).toHaveBeenCalledWith('Please select a start date / Please select an end date')
    expect(creations(calls)).toEqual([])
  })

  it('says why the server refused and keeps the form', async () => {
    fakeBackend({
      'GET /api/search': search,
      'POST /api/requests': failure(422, 'Too many active requests'),
    })
    const user = renderApp()

    await enterDate(user, 'From date', inTenDays)
    await chooseCity(user, 'Departure city', kazan)
    await chooseCity(user, 'Arrival city', dubai)
    await submit(user)

    await waitFor(() => expect(window.alert).toHaveBeenCalledWith('Too many active requests'))
    expect(screen.getByLabelText('From date')).toHaveValue(typed(inTenDays))
    expect(screen.getByText('Kazan, Russia')).toBeInTheDocument()
  })

  // Validation errors have a list as `detail`, and some errors an object.
  it.each([
    ['a list', [{ loc: ['body', 'dateFrom'], msg: 'Field required', type: 'missing' }]],
    ['an object', { missing_city_ids: [kazan.id] }],
    ['missing', undefined],
  ])('shows a readable message when the reason of a refusal is %s', async (_, detail) => {
    fakeBackend({
      'GET /api/search': search,
      'POST /api/requests': failure(422, detail),
    })
    const user = renderApp()

    await enterDate(user, 'From date', inTenDays)
    await chooseCity(user, 'Departure city', kazan)
    await chooseCity(user, 'Arrival city', dubai)
    await submit(user)

    await waitFor(() => expect(window.alert).toHaveBeenCalledWith('Could not submit your request.'))
  })
})
