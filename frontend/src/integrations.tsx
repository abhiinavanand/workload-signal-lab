import {apiFetch} from './lib/api'
import {useQuery, useQueryClient} from '@tanstack/react-query'
import {Button} from './components/ui/button'

type Integration = {state:string; message:string; action?:string; last_success:number|null}
type Health = {context:string|null; integrations:Record<string,Integration>}

export function errorMessage(detail:unknown):string{
 if(typeof detail==='string')return detail
 if(detail&&typeof detail==='object'&&'message' in detail){
  const d=detail as {message:string;action?:string}
  return d.message+(d.action?' '+d.action:'')
 }
 return 'Request failed'
}

export function IntegrationStatus(){
 const qc=useQueryClient()
 const health=useQuery({queryKey:['integrations'],queryFn:async()=>{
  const r=await apiFetch('/api/integrations')
  if(!r.ok){const b=await r.json().catch(()=>({}));throw new Error(errorMessage(b.detail))}
  return r.json() as Promise<Health>
 },retry:false,refetchInterval:60000})
 const retry=()=>{
  void health.refetch()
  for(const key of ['connection','discovery','permissions','topology','prometheus','tracing'])
   void qc.invalidateQueries({queryKey:[key]})
 }
 return <section className="integration-bar" aria-label="Integration health">
 <div className="integration-heading"><strong>Integrations</strong>
 <Button variant="ghost" onClick={retry} disabled={health.isFetching}>Retry connections</Button></div>
 {health.error&&<p role="alert">Integration diagnostics unavailable · {health.error.message}</p>}
 <div className="integration-grid">{[['kubernetes','Kubernetes'],['prometheus','Prometheus'],['jaeger','Jaeger']].map(([key,label])=>{
  const item=health.data?.integrations[key]
  const state=health.isPending?'checking':health.error?'unknown':item?.state||'unknown'
  return <div className="integration-item" key={key}>
  <div><span className={'status-dot '+state}/><strong>{label}</strong> <span className="state-label">{state.replace('_',' ')}</span></div>
  {key==='kubernetes'&&health.data?.context&&<small>{health.data.context}</small>}
  {item&&state!=='healthy'&&<p>{item.message} {item.action}</p>}
  <small>{item?.last_success?'Last successful check · '+new Date(item.last_success*1000).toLocaleTimeString():'No successful check recorded'}</small>
  </div>
 })}</div>
 </section>
}
