import { useEffect, useState } from 'react'
import { discoveryStatus, refreshDiscovery } from './modelDiscovery'

type State = { interval:number; status:string; enabled:boolean; running?:boolean; pending?:string; error?:string }
type Props = { mount:HTMLElement; initialState:State }

export default function ModelDiscoveryControls({ mount, initialState }:Props) {
  const [state,setState] = useState(initialState)
  useEffect(() => {
    const syncState=(event:Event) => {
      const detail=(event as CustomEvent<State>).detail
      if(detail) setState({ ...detail, running: detail.running ?? detail.status.startsWith('Checking model sources…') })
    }
    const syncResult=(event:Event) => {
      const detail=(event as CustomEvent<{error?:string}>).detail
      setState(current=>({...current,pending:undefined,error:detail?.error}))
    }
    mount.addEventListener('tara:model-discovery-state',syncState)
    mount.addEventListener('tara:model-discovery-action-result',syncResult)
    return () => {
      mount.removeEventListener('tara:model-discovery-state',syncState)
      mount.removeEventListener('tara:model-discovery-action-result',syncResult)
    }
  },[mount])

  useEffect(() => {
    if (!state.running) return
    const timer = window.setInterval(() => {
      void refreshDiscovery(mount.ownerDocument).then(({ data }) => setState((current) => ({
        ...current,
        interval: Number(data.interval_days || current.interval),
        enabled: Boolean(data.enabled),
        running: Boolean(data.running),
        status: discoveryStatus(data),
        pending: data.running ? current.pending || 'check_now' : undefined,
        error: undefined,
      }))).catch((error: unknown) => setState((current) => ({ ...current, pending: undefined, error: error instanceof Error ? error.message : 'Could not check model discovery status.' })))
    }, 3000)
    return () => window.clearInterval(timer)
  },[mount, state.running])

  const request=async(action:'check_now'|'pause'|'resume'|'set_interval', intervalDays?:number) => {
    setState(current=>({...current,pending:action,error:undefined,...(intervalDays?{interval:intervalDays}:{})}))
    try {
      const response=await fetch('/api/settings/model-discovery',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({action,...(intervalDays?{interval_days:intervalDays}:{})})})
      const data=await response.json()
      if(!response.ok)throw new Error(data.error||'Could not update model discovery settings.')
      setState({interval:Number(data.interval_days||30),status:discoveryStatus(data),enabled:Boolean(data.enabled),running:Boolean(data.running),pending:data.running&&action==='check_now'?'check_now':undefined})
      if(!data.running) await refreshDiscovery(mount.ownerDocument)
    } catch(error) {
      setState(current=>({...current,pending:undefined,error:error instanceof Error?error.message:'Could not update model discovery settings.'}))
    }
  }
  return <>
    <p className="settings-note" id="modelDiscoveryStatus" role={state.error ? 'alert' : undefined} aria-live="polite">{state.error||state.status}</p>
    <div className="model-capability-actions">
      <button className="memory-close" id="modelDiscoveryCheck" type="button" disabled={Boolean(state.pending)} onClick={()=>void request('check_now')}>Refresh catalog</button>
      <label htmlFor="modelDiscoveryInterval" className="catalog-footnote">Automatic refresh <select id="modelDiscoveryInterval" value={String(state.interval)} disabled={state.pending==='set_interval'} onChange={event=>void request('set_interval',Number(event.currentTarget.value))}><option value="30">Every 30 days</option><option value="60">Every 60 days</option><option value="90">Every 90 days</option><option value="180">Every 180 days</option></select></label>
      <button className="memory-close" id="modelDiscoveryPause" type="button" disabled={Boolean(state.pending)} onClick={()=>void request(state.enabled?'pause':'resume')}>{state.enabled?'Pause monthly checks':'Resume monthly checks'}</button>
    </div>
  </>
}
