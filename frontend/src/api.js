import { keycloak } from './auth'

const BASE_URL = import.meta.env.VITE_API_URL ?? 'http://localhost:8000'
const API = `${BASE_URL}/api/v2`   // v2 = microservices; the gateway/ingress routes by path prefix

async function authHeader() {
  try {
    await keycloak.updateToken(30) // refresh the token if it expires within 30 seconds
  } catch {
    keycloak.login() // the session is gone: send the user to the login page
    throw new Error('Your session expired. Redirecting to the login page.')
  }
  return { Authorization: `Bearer ${keycloak.token}` }
}

async function request(path, { method = 'GET', body } = {}) {
  const headers = await authHeader()
  if (body !== undefined) headers['Content-Type'] = 'application/json'

  const response = await fetch(`${API}${path}`, {
    method,
    headers,
    body: body === undefined ? undefined : JSON.stringify(body),
  })

  if (!response.ok) {
    const data = await response.json().catch(() => ({}))
    const error = new Error(data.error ?? `Server returned ${response.status}`)
    error.status = response.status
    throw error
  }
  return response.status === 204 ? null : response.json()
}

// In v2 the data lives in different services. These functions call them and stitch the
// answers together, so the React components still receive the same shapes as in v1.
export const api = {
  // user-service
  me: () => request('/users/me'),
  deleteMe: () => request('/users/me', { method: 'DELETE' }),
  searchUsers: (text) => request(`/users?search=${encodeURIComponent(text)}`),

  // list-service (+ item-service for the counts)
  getLists: async () => {
    const lists = await request('/lists')
    if (lists.length === 0) return lists
    const ids = lists.map((l) => l.id).join(',')
    const counts = await request(`/items/counts?list_ids=${ids}`).catch(() => ({}))
    return lists.map((l) => ({
      ...l,
      item_count: counts[l.id]?.item_count ?? 0,
      checked_count: counts[l.id]?.checked_count ?? 0,
    }))
  },
  createList: (body) => request('/lists', { method: 'POST', body }),
  getList: async (id) => {
    // two services, asked in parallel: the list and its members, and the items
    const [list, items] = await Promise.all([request(`/lists/${id}`), request(`/items?list_id=${id}`)])
    return { ...list, items }
  },
  updateList: (id, body) => request(`/lists/${id}`, { method: 'PATCH', body }),
  deleteList: (id) => request(`/lists/${id}`, { method: 'DELETE' }),

  addMember: (id, body) => request(`/lists/${id}/members`, { method: 'POST', body }),
  updateMember: (id, userId, body) =>
    request(`/lists/${id}/members/${userId}`, { method: 'PATCH', body }),
  removeMember: (id, userId) => request(`/lists/${id}/members/${userId}`, { method: 'DELETE' }),

  // item-service (items are addressed by their own id, the list id goes in the body)
  addItem: (listId, body) => request('/items', { method: 'POST', body: { ...body, list_id: listId } }),
  updateItem: (_listId, itemId, body) => request(`/items/${itemId}`, { method: 'PATCH', body }),
  deleteItem: (_listId, itemId) => request(`/items/${itemId}`, { method: 'DELETE' }),

  // recipe-service (the ingredients become items, which item-service adds a moment later)
  getRecipes: (listId) => request(`/recipes?list_id=${listId}`),
  importRecipe: (listId, url) => request('/recipes', { method: 'POST', body: { list_id: listId, url } }),
  updateRecipe: (id, body) => request(`/recipes/${id}`, { method: 'PATCH', body }),
  deleteRecipe: (id) => request(`/recipes/${id}`, { method: 'DELETE' }),

  // notification-service (no implementation yet, but the API is there)
  getNotifications: () => request('/notifications'),
  markNotificationsRead: () => request('/notifications/read', { method: 'POST' }),
}

// After a change, mark the cached data as stale so it is fetched again.
export function refreshList(queryClient, listId) {
  queryClient.invalidateQueries({ queryKey: ['list', listId] })
  queryClient.invalidateQueries({ queryKey: ['lists'] })
}
