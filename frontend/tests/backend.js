// A stand-in for the API. It replaces only the network layer of `src/api.js`, so the app's
// own URLs, parameters, bodies and interceptors stay under test.
import axios, { AxiosError } from 'axios'
import api from '../src/api'

// `src/api.js` renews the token through the plain `axios`, so both are replaced.
const clients = [api, axios]
const realAdapters = clients.map((client) => client.defaults.adapter)
let unexpected = []

class Failure {
  constructor(status, detail) {
    this.status = status
    this.detail = detail
  }
}

export const failure = (status, detail) => new Failure(status, detail)

export const page = (items, fields = {}) => (
  { items, page: 1, size: 10, total: items.length, pages: items.length ? 1 : 0, ...fields }
)

const emptyRoutes = {
  'GET /api/requests': page([]),
  'GET /api/matches': [],
  'GET /api/messages': [],
}

// `routes` maps "METHOD /url" to a response, or to a function of the call that returns one.
// Returns the calls the app makes, in order.
export function fakeBackend(routes = {}) {
  const calls = []
  const allRoutes = { ...emptyRoutes, ...routes }
  const adapter = async (config) => {
    const call = {
      route: `${config.method.toUpperCase()} ${config.url}`,
      params: config.params,
      // Uploads stay as the form they are; other bodies arrive as JSON text.
      body: typeof config.data === 'string' ? JSON.parse(config.data) : config.data,
      authorization: config.headers.Authorization,
    }
    calls.push(call)
    if (!(call.route in allRoutes)) unexpected.push(call.route)
    const route = call.route in allRoutes ? allRoutes[call.route] : failure(404)
    const result = typeof route === 'function' ? route(call) : route
    const response = { status: 200, statusText: '', headers: {}, config }
    if (result instanceof Failure) {
      throw new AxiosError('Request failed', AxiosError.ERR_BAD_REQUEST, config, null, {
        ...response,
        status: result.status,
        data: { detail: result.detail },
      })
    }
    return { ...response, data: structuredClone(result) }
  }
  clients.forEach((client) => { client.defaults.adapter = adapter })
  return calls
}

export function resetBackend() {
  clients.forEach((client, index) => { client.defaults.adapter = realAdapters[index] })
  const requests = unexpected
  unexpected = []
  return requests
}
