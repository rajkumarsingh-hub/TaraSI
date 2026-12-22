import { useEffect, useState } from 'react'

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
  return <>
    {models.length?[...models].sort((a,b)=>Number(b.installed)-Number(a.installed)).map((model,index)=><li className="model-inventory-item" key={`${model.provider}:${model.name}:${index}`}>
      <strong>{model.name} · {model.provider}</strong>
      <span>{model.installed?'Installed and compatible':model.hint||'Not installed'}</span>
    </li>):<li className="settings-empty">No model providers were detected.</li>}
  </>
}
