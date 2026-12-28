// Test data shaped like the API's responses (the `schemas.py` files in `src/`).
export const kazan = { id: 1, name: 'Kazan', country_name: 'Russia' }
export const dubai = { id: 2, name: 'Dubai', country_name: 'UAE' }
// The city search also tells which country a city is in; a request's cities do not.
export const searchResult = (city) => ({ ...city, country_id: city.id })

export const request = (fields = {}) => ({
  id: 7,
  role: 'sender',
  date_from: '2030-03-05',
  date_to: '2030-03-09',
  departure_cities: [kazan],
  arrival_cities: [dubai],
  comment: 'Documents',
  status: 'active',
  created_at: '2030-03-01T10:00:00Z',
  can_cancel: true,
  can_reactivate: false,
  ...fields,
})

export const message = (fields = {}) => ({
  id: 1,
  body: 'Can you take a parcel?',
  created_at: '2030-03-02T10:00:00Z',
  is_mine: false,
  is_read: false,
  ...fields,
})

export const amina = { name: 'Amina', username: 'amina_test' }
