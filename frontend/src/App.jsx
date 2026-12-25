import { useEffect, useState } from 'react'
import { useMutation, useQuery } from '@tanstack/react-query'
import { api } from './api'
import { logout } from './auth'
import ListsPanel from './components/ListsPanel'
import ListView from './components/ListView'

export default function App() {
  const [selectedId, setSelectedId] = useState(null)
  const [error, setError] = useState('')

  // Also creates our profile row on the first visit, so others can find you.
  // Fetched only once: a refetch right after the account is deleted would create it again.
  const me = useQuery({ queryKey: ['me'], queryFn: api.me, staleTime: Infinity })

  const deleteAccount = useMutation({
    mutationFn: api.deleteMe,
    // Leave the app completely (see main.jsx), so nothing keeps using the old login
    onSuccess: () => window.location.replace('/?account-deleted'),
  })

  function confirmDelete() {
    const sure = window.confirm(
      'Delete your account?\n\n' +
      'This removes your login and all lists you own, also for the people you share them with. ' +
      'It cannot be undone.'
    )
    if (sure) deleteAccount.mutate()
  }

  useEffect(() => {
    const onError = (event) => setError(event.detail)
    window.addEventListener('app-error', onError)
    return () => window.removeEventListener('app-error', onError)
  }, [])

  useEffect(() => {
    if (!error) return
    const timer = setTimeout(() => setError(''), 6000)
    return () => clearTimeout(timer)
  }, [error])

  return (
    <div className="app">
      <header>
        <h1>Grocery list</h1>
        <div className="row">
          <span>{me.data?.username}</span>
          <button className="secondary small" onClick={logout}>Log out</button>
          <button
            className="danger small"
            onClick={confirmDelete}
            disabled={deleteAccount.isPending || deleteAccount.isSuccess}
          >
            {deleteAccount.isPending ? 'Deleting…' : 'Delete account'}
          </button>
        </div>
      </header>

      {error && (
        <div className="banner" role="alert">
          <span>{error}</span>
          <button className="icon" aria-label="Dismiss" onClick={() => setError('')}>✕</button>
        </div>
      )}

      <div className="layout">
        <ListsPanel selectedId={selectedId} onSelect={setSelectedId} />
        {selectedId ? (
          <ListView key={selectedId} listId={selectedId} onClose={() => setSelectedId(null)} />
        ) : (
          <section className="panel muted">Pick a list on the left, or start a new one.</section>
        )}
      </div>
    </div>
  )
}
