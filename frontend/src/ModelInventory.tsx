import { useEffect, useState } from 'react'
import { createPortal } from 'react-dom'
import { EmptyState } from './StateViews'

type Model = { name:string; provider:string; installed:boolean; hint?:string }
type Props = { mount:HTMLUListElement; initialModels:Model[] }

export default function ModelInventory({mount,initialModels}:Props) {
  const [models,setModels]=useState(initialModels)
  useEffect(()=>{
    const sync=(event:Event)=>{
      const detail=(event as CustomEvent<{models:Model[]}>).detail
      if(detail&&Array.isArray(detail.models))setModels(detail.models)
    }
    mount.addEventListener('tara:model-inventory-state',sync)
    return ()=>mount.removeEventListener('tara:model-inventory-state',sync)
  },[mount])
  const summary = mount.ownerDocument.getElementById('installedInventoryModelSummary')
  const installed = models.filter(model => model.installed)
  const available = models.filter(model => !model.installed)
  const top = mount.ownerDocument.getElementById('installedModelSummary') as HTMLElement | null
  if (top && installed.length) top.hidden = false
  return <>
    {summary && createPortal(installed.map((model,index)=><div className="installed-model-summary-row" key={`${model.provider}:${model.name}:${index}`}>
      <strong>{model.name} · {model.provider}</strong>
      <span>{model.hint || 'Installed and compatible'}</span>
    </div>),summary)}
    {available.length?available.map((model,index)=><li className="model-inventory-item" key={`${model.provider}:${model.name}:${index}`}>
      <strong>{model.name} · {model.provider}</strong>
      <span>{model.hint||'Not installed'}</span>
    </li>):!installed.length?<EmptyState as="li" className="settings-empty" message="No model providers were detected." />:null}
  </>
}
