import { useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Pencil, Plus } from 'lucide-react'
import { del, patch, post, type Category } from './api'
import { OWN_ICONS } from './icons'
import { CategoryIcon, DeleteButton, Dialog, ErrorText, Field, Segmented } from './ui'

const KINDS: { value: 'expense' | 'income'; label: string }[] = [
  { value: 'expense', label: 'Spending' },
  { value: 'income', label: 'Income' },
]

/** Add a category, or change one of your own. */
export function CategoryDialog({
  category,
  onClose,
  onSaved,
}: {
  category?: Category
  onClose: () => void
  onSaved: (category: Category) => void
}) {
  const queryClient = useQueryClient()
  const [name, setName] = useState(category?.name ?? '')
  const [icon, setIcon] = useState(category?.icon ?? 'tag')
  const [kind, setKind] = useState<'expense' | 'income'>('expense')

  const refresh = () => {
    queryClient.invalidateQueries({ queryKey: ['categories'] })
    queryClient.invalidateQueries({ queryKey: ['transactions'] })
    queryClient.invalidateQueries({ queryKey: ['spending'] })
  }
  const save = useMutation({
    mutationFn: () =>
      category
        ? patch<Category>(`/api/categories/${category.id}`, { name: name.trim(), icon })
        : post<Category>('/api/categories', { name: name.trim(), icon, kind }),
    onSuccess: (saved) => {
      refresh()
      onSaved(saved)
    },
  })
  const remove = useMutation({
    mutationFn: () => del(`/api/categories/${category!.id}`),
    onSuccess: () => {
      refresh()
      onClose()
    },
  })

  return (
    <Dialog title={category ? 'Change category' : 'New category'} onClose={onClose}>
      <form
        className="space-y-5"
        onSubmit={(e) => {
          e.preventDefault()
          if (name.trim() && !save.isPending) save.mutate()
        }}
      >
        <Field label="Name" htmlFor="category-name">
          <input
            id="category-name"
            className="field"
            autoFocus
            maxLength={40}
            placeholder="Gifts"
            value={name}
            onChange={(e) => setName(e.target.value)}
          />
        </Field>
        <div>
          <div className="mb-1.5 text-sm text-muted">Icon</div>
          <div role="group" aria-label="Icon" className="grid grid-cols-6 gap-2">
            {Object.entries(OWN_ICONS).map(([key, { label, Icon }]) => (
              <button
                key={key}
                type="button"
                aria-label={label}
                title={label}
                aria-pressed={key === icon}
                className={`flex h-11 items-center justify-center rounded-lg transition-colors ${
                  key === icon ? 'bg-ink text-ground' : 'bg-raised text-muted hover:text-ink'
                }`}
                onClick={() => setIcon(key)}
              >
                <Icon size={19} aria-hidden="true" />
              </button>
            ))}
          </div>
        </div>
        {!category && (
          <div>
            <div className="mb-1.5 text-sm text-muted">Used for</div>
            <Segmented label="Used for" options={KINDS} value={kind} onChange={setKind} />
          </div>
        )}
        <ErrorText error={save.error ?? remove.error} />
        <button className="btn btn-primary w-full" disabled={!name.trim() || save.isPending}>
          {save.isPending ? 'Saving…' : category ? 'Save' : 'Add category'}
        </button>
        {category && (
          <DeleteButton
            label="Delete category"
            warning={`Transactions in ${category.name} become uncategorized, and its rules are deleted.`}
            pending={remove.isPending}
            onDelete={() => remove.mutate()}
          />
        )}
      </form>
    </Dialog>
  )
}

/** All categories; your own can be changed. */
export function CategoriesDialog({
  categories,
  onClose,
}: {
  categories: Category[]
  onClose: () => void
}) {
  const [editing, setEditing] = useState<Category | 'new' | null>(null)
  if (editing) {
    return (
      <CategoryDialog
        key="edit"
        category={editing === 'new' ? undefined : editing}
        onClose={() => setEditing(null)}
        onSaved={() => setEditing(null)}
      />
    )
  }
  const own = categories.filter((c) => c.is_custom)
  const builtIn = categories.filter((c) => !c.is_custom)
  return (
    <Dialog key="list" title="Categories" onClose={onClose}>
      <button type="button" className="btn btn-primary w-full" onClick={() => setEditing('new')}>
        <Plus size={18} aria-hidden="true" />
        New category
      </button>
      {own.length > 0 && (
        <>
          <h3 className="mt-6 border-b border-line pb-2 text-sm font-medium text-muted">Yours</h3>
          {own.map((c) => (
            <button key={c.id} type="button" className="row min-h-14" onClick={() => setEditing(c)}>
              <CategoryIcon icon={c.icon} />
              <span className="min-w-0 flex-1 truncate">{c.name}</span>
              <Pencil size={16} aria-hidden="true" className="shrink-0 text-muted" />
            </button>
          ))}
        </>
      )}
      <h3 className="mt-6 border-b border-line pb-2 text-sm font-medium text-muted">Built in</h3>
      <ul className="grid grid-cols-2 gap-x-4 pt-2">
        {builtIn.map((c) => (
          <li key={c.id} className="flex min-w-0 items-center gap-2 py-1.5">
            <CategoryIcon name={c.name} />
            <span className="truncate text-sm">{c.name}</span>
          </li>
        ))}
      </ul>
    </Dialog>
  )
}
