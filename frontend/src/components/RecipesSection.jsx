import { useState } from 'react'
import { useIsMutating, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, refreshList } from '../api'

const MAX_SERVINGS = 100

export default function RecipesSection({ list, canEdit }) {
  const queryClient = useQueryClient()
  const key = ['recipes', list.id]
  const recipes = useQuery({ queryKey: key, queryFn: () => api.getRecipes(list.id), refetchInterval: 5000 })

  // null = the user has not typed anything yet
  const [typed, setTyped] = useState(null)
  const imported = recipes.data?.some((recipe) => recipe.url === list.recipe_link)
  const suggestion = recipes.data && !imported ? (list.recipe_link ?? '') : ''
  const link = typed ?? suggestion

  // item-service changes the items a moment after recipe-service has answered, so look twice
  const refresh = () => {
    queryClient.invalidateQueries({ queryKey: key })
    refreshList(queryClient, list.id)
    setTimeout(() => refreshList(queryClient, list.id), 1500)
  }

  const add = useMutation({
    mutationFn: (url) => api.importRecipe(list.id, url),
    onSuccess: () => {
      setTyped(null)
      refresh()
    },
  })

  if (!canEdit && !recipes.data?.length) return null

  return (
    <div className="section">
      <h3>Recipes</h3>

      {canEdit && (
        <form
          className="row"
          onSubmit={(event) => {
            event.preventDefault()
            if (link.trim()) add.mutate(link.trim())
          }}
        >
          <input
            className="grow"
            type="url"
            value={link}
            onChange={(e) => setTyped(e.target.value)}
            placeholder="Link to a recipe, https://"
            maxLength={2000}
            aria-label="Link to a recipe"
          />
          <button type="submit" disabled={add.isPending}>
            {add.isPending ? 'Importing…' : 'Import recipe'}
          </button>
        </form>
      )}

      {recipes.isError && !recipes.data && <p className="problem">Could not load the recipes.</p>}
      {recipes.data?.map((recipe) => (
        <Recipe key={recipe.id} recipe={recipe} queryKey={key} canEdit={canEdit} refresh={refresh} />
      ))}
    </div>
  )
}

function Recipe({ recipe, queryKey, canEdit, refresh }) {
  const queryClient = useQueryClient()
  const mutationKey = ['servings', recipe.id]
  const saving = useIsMutating({ mutationKey }) > 0

  // The number changes on the screen first. Several quick clicks are sent one at a time, in order.
  const scale = useMutation({
    mutationKey,
    scope: { id: `servings-${recipe.id}` },
    mutationFn: (servings) => api.updateRecipe(recipe.id, { servings }),
    onMutate: async (servings) => {
      await queryClient.cancelQueries({ queryKey })
      queryClient.setQueryData(queryKey, (old) =>
        old?.map((r) => (r.id === recipe.id ? { ...r, servings } : r))
      )
    },
    // After the last click, fetch what the server has (this also undoes a change that failed)
    onSettled: () => {
      if (queryClient.isMutating({ mutationKey }) === 1) refresh()
    },
  })

  const remove = useMutation({ mutationFn: () => api.deleteRecipe(recipe.id), onSuccess: refresh })

  function confirmRemove() {
    const sure = window.confirm(`Remove "${recipe.title}" and its ingredients from this list?`)
    if (sure) remove.mutate()
  }

  return (
    <article className="recipe">
      <div className="recipe-head">
        <div>
          <h4>{recipe.title}</h4>
          <a className="small" href={recipe.url} target="_blank" rel="noopener noreferrer">
            {new URL(recipe.url).hostname}
          </a>
        </div>
        {recipe.servings === null ? (
          <span className="muted small">Number of servings unknown</span>
        ) : (
          <div className="row" role="group" aria-label={`Number of servings for ${recipe.title}`}>
            {canEdit && (
              <button
                className="secondary small"
                aria-label="Fewer servings"
                disabled={recipe.servings <= 1}
                onClick={() => scale.mutate(recipe.servings - 1)}
              >
                −
              </button>
            )}
            <span className="servings" aria-live="polite" aria-busy={saving}>
              {recipe.servings} {recipe.servings === 1 ? 'serving' : 'servings'}
            </span>
            {canEdit && (
              <button
                className="secondary small"
                aria-label="More servings"
                disabled={recipe.servings >= MAX_SERVINGS}
                onClick={() => scale.mutate(recipe.servings + 1)}
              >
                +
              </button>
            )}
          </div>
        )}
      </div>

      {recipe.servings !== recipe.original_servings && (
        <p className="muted small">
          The original recipe is for {recipe.original_servings} {recipe.original_servings === 1 ? 'serving' : 'servings'}. Amounts in the instructions are not recalculated.
        </p>
      )}

      {recipe.instructions.length > 0 && (
        <details>
          <summary>Instructions</summary>
          <ol>
            {recipe.instructions.map((step, index) => (
              <li key={index}>{step}</li>
            ))}
          </ol>
        </details>
      )}

      {canEdit && (
        <button className="danger small" disabled={remove.isPending} onClick={confirmRemove}>
          Remove recipe
        </button>
      )}
    </article>
  )
}
