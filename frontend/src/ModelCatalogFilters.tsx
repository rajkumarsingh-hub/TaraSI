import { useState } from 'react'
import { dispatchBridgeEvent } from './bridgeEvent'

type Props = { mount: HTMLElement }

export default function ModelCatalogFilters({ mount }: Props) {
  const [search, setSearch] = useState('')
  const [task, setTask] = useState('')
  const [sort, setSort] = useState('popular')
  const notify = (next: { search: string; task: string; sort: string }) => {
    const target = mount.ownerDocument.getElementById('modelDiscoveryCandidates') || mount
    dispatchBridgeEvent(target, 'tara:model-catalog-filter', next)
  }

  return <>
    <input id="modelCatalogSearch" type="search" placeholder="Search models, tasks, or licenses" aria-label="Search open models" value={search} onChange={(event) => { const value = event.currentTarget.value; setSearch(value); notify({ search: value, task, sort }) }} />
    <select id="modelCatalogTask" aria-label="Filter models by task" value={task} onChange={(event) => { const value = event.currentTarget.value; setTask(value); notify({ search, task: value, sort }) }}>
      <option value="">All capabilities</option>
      <option>Text generation</option><option>Text to video</option><option>Text to image</option>
      <option>Image to image / upscaling</option><option>Text to speech</option><option>Speech recognition</option>
    </select>
    <select id="modelCatalogSort" aria-label="Sort models" value={sort} onChange={(event) => { const value = event.currentTarget.value; setSort(value); notify({ search, task, sort: value }) }}>
      <option value="popular">Most popular</option><option value="recent">Recently updated</option><option value="smallest">Smallest download</option>
    </select>
  </>
}
