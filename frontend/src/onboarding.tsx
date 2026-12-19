import {apiFetch} from './lib/api'
import {useState} from 'react'
import {useMutation, useQuery, useQueryClient} from '@tanstack/react-query'
import {Button} from './components/ui/button'
import {errorMessage} from './integrations'

type State = {state:string; message?:string; action?:string}
type Metric = {state:string;value?:number|null;timestamp?:number|null;unit?:string}
type Baseline = {count:number;mean:number|null;std:number|null;effective_std_floor:number;
 effective_std:number|null;ready:boolean;latest:number|null;timestamp:number|null;unit:string;observation_state:string}
type Workload = {uid:string;name:string;namespace:string;identity:string;metrics:Record<string,Metric>;
 baselines:Record<string,Baseline>;rejected_captures:{timestamp:number;reason:string;counts:Record<string,number>}[]}
type Readiness = {context:string|null;integrations:Record<string,State>;namespaces:string[];workloads:Workload[];
 metrics_server:string;trace:{state:string;observed_traces?:number;verified_edges?:number;verified_workloads?:number};
 limitations:string[];capabilities?:Record<string,number>}
type Monitor = {enabled:boolean;interval:number;namespaces:string[];recovery_count:number;retention_days:number}
async function call<T>(path:string,method='GET',body?:unknown):Promise<T>{
 const r=await apiFetch('/api'+path,{method,headers:body?{'Content-Type':'application/json'}:undefined,
  body:body?JSON.stringify(body):undefined})
 const data=await r.json()
 if(!r.ok)throw new Error(errorMessage(data.detail))
 return data
}
const date=(v:number|null|undefined)=>v==null?'Unavailable':new Date(v*1000).toLocaleString()
const number=(v:number|null|undefined)=>v==null?'—':Number(v.toPrecision(4)).toString()
function useReadiness(namespace=''){
 return useQuery({queryKey:['readiness',namespace],queryFn:()=>call<Readiness>('/onboarding/readiness'+
  (namespace?'?namespace='+encodeURIComponent(namespace):'')),retry:false,staleTime:30000})
}
function useRefresh(){
 const qc=useQueryClient()
 return ()=>{for(const key of ['readiness','connection','discovery','permissions','integrations','monitoring','prometheus','tracing'])
  void qc.invalidateQueries({queryKey:[key]})}
}
function StateLabel({state}:{state:string}){
 const tone=state==='healthy'||state==='verified'||state==='available'?'good':state==='stale'?'warn':'muted'
 return <span className={'health-badge '+tone}>{state.replaceAll('_',' ')}</span>
}
const help:Record<string,string>={kubernetes:'Select a kubeconfig context and grant read-only list and access-review permissions.',
 prometheus:'Configure a trusted Prometheus origin in Settings. Scrape cAdvisor and label series with namespace and pod.',
 jaeger:'Configure a trusted Jaeger Query origin. Export OpenTelemetry spans with Kubernetes pod UID resource attributes.',
 metrics_server:'Install or repair Metrics Server separately to enable current Kubernetes resource usage.',
 cpu:'Scrape container_cpu_usage_seconds_total with namespace and pod labels.',
 memory:'Scrape container_memory_working_set_bytes with namespace and pod labels.',
 throughput:'Expose http_requests_total with namespace and pod labels.',
 error_rate:'Expose http_requests_total with a status label and classified requests.',
 latency:'Expose http_request_duration_seconds_sum and _count with namespace and pod labels.',
 identity:'Add k8s.pod.uid resource attributes to spans and send recent requests.',
 trace:'Send instrumented requests through the application and verify the Jaeger exporter.'}
export function ReadinessView(){
 const [namespace,setNamespace]=useState('')
 const q=useReadiness(namespace)
 const d=q.data
 const metricKeys=['cpu','memory','throughput','error_rate','latency']
 const cycles=useQuery({queryKey:['monitoring-cycles'],queryFn:()=>call<{cycles:{id:string;started_at:number;
  finished_at:number|null;elapsed_seconds:number|null;status:string}[]}>('/monitoring/cycles?limit=10'),retry:false})
 return <section><div className="section-heading"><h3>Telemetry readiness</h3>
 <Button onClick={()=>void q.refetch()} disabled={q.isFetching}>Refresh</Button></div>
 <p>Read-only checks of available telemetry. Missing data limits diagnosis.</p>
 <label>Namespace <select value={namespace} onChange={e=>setNamespace(e.target.value)}><option value="">All namespaces</option>
 {d?.namespaces.map(n=><option key={n}>{n}</option>)}</select></label>
 {q.isPending&&<p role="status">Checking integrations and telemetry…</p>}
 {q.error&&<p role="alert">{q.error.message}</p>}
 {d&&<><div className="metric-grid">{Object.entries(d.integrations).map(([k,v])=><article className="metric-card" key={k}>
 <strong>{k}</strong> <StateLabel state={v.state}/><p>{v.message}</p>{v.state!=='healthy'&&<small>{v.action||help[k]}</small>}</article>)}
 <article className="metric-card"><strong>Metrics Server</strong><p>{d.metrics_server}</p><small>{d.metrics_server!=='available'&&help.metrics_server}</small></article>
 <article className="metric-card"><strong>Trace coverage</strong> <StateLabel state={d.trace.state}/>
 <p>{d.trace.observed_traces??'—'} traces · {d.trace.verified_edges??'—'} verified edges</p><small>{help.trace}</small></article></div>
 <h3>Monitoring cycle records</h3><p>Durable records distinguish completed, failed and interrupted cycles from gaps in external recordings.</p>
 {cycles.error&&<p role="alert">{cycles.error.message}</p>}
 {cycles.data?.cycles.map(c=><p key={c.id}>{date(c.started_at)} · {c.status} · {number(c.elapsed_seconds)} s</p>)}
 {cycles.data&&!cycles.data.cycles.length&&<p>No recorded cycles yet.</p>}
 <h3>Available capabilities</h3><p>Fresh resource metrics · {d.capabilities?.resource_workloads??'—'} workloads</p>
 <p>Fresh HTTP metrics · {d.capabilities?.http_workloads??'—'} workloads</p>
 <p>Statistical detection · {d.capabilities?.detector_ready_workloads??'—'} workloads with a fresh, sufficient baseline</p>
 <p>Topology-aware RCA · {d.capabilities?.verified_dependency_edges?d.capabilities.verified_dependency_edges+' verified edges':'Unavailable; anomaly-only diagnosis remains available with sufficient evidence'}</p>
 {d.limitations.map(l=><p role="status" key={l}>{l}</p>)}
 <h3>Workload coverage</h3>{!d.workloads.length&&<p>No discovered workloads in this scope.</p>}
 {d.workloads.map(w=><article className="metric-card" key={w.uid}><strong>{w.namespace} / {w.name}</strong>
 <p>Trace identity <StateLabel state={w.identity}/> · {w.identity!=='verified'&&help.identity}</p>
 <div className="coverage-list">{metricKeys.map(k=><div key={k}>{k.replace('_',' ')} <StateLabel state={w.metrics[k]?.state||'unavailable'}/>
 {w.metrics[k]?.state!=='healthy'&&<small>{help[k]}</small>}</div>)}</div>
 <p>Baselines · {Object.values(w.baselines).filter(b=>b.ready).length} / {Object.keys(w.baselines).length} sufficient</p>
 </article>)}</>}</section>
}
export function BaselineView(){
 const [namespace,setNamespace]=useState('')
 const q=useReadiness(namespace)
 return <section><div className="section-heading"><h3>Baseline readiness</h3><Button onClick={()=>void q.refetch()}>Refresh</Button></div>
 <p>Baseline capture requires an explicitly confirmed healthy window. Detection never learns automatically.</p>
 <label>Namespace <select value={namespace} onChange={e=>setNamespace(e.target.value)}><option value="">All namespaces</option>
 {q.data?.namespaces.map(n=><option key={n}>{n}</option>)}</select></label>
 {q.isPending&&<p>Loading baselines…</p>}{q.error&&<p role="alert">{q.error.message}</p>}
 {q.data&&!q.data.workloads.length&&<p>No workloads available.</p>}
 {q.data?.workloads.map(w=><article className="metric-card" key={w.uid}><h3>{w.namespace} / {w.name}</h3>
 <div className="scroll"><table><thead><tr>{['Metric','Samples','Mean','Std dev','Floor / effective','Ready','Latest'].map(h=><th key={h}>{h}</th>)}</tr></thead>
 <tbody>{Object.entries(w.baselines).map(([k,b])=><tr key={k}><td>{k} · {b.unit}</td><td>{b.count}</td><td>{number(b.mean)}</td>
 <td>{number(b.std)}</td><td>{number(b.effective_std_floor)} / {number(b.effective_std)}</td><td>{b.ready?'Yes':'No'}</td>
 <td>{number(b.latest)} · {b.observation_state}<small>{date(b.timestamp)}</small></td></tr>)}</tbody></table></div>
 {w.rejected_captures.map((a,i)=><p key={i}>Rejected capture · {date(a.timestamp)} · {a.reason} · anomalous samples {JSON.stringify(a.counts)}</p>)}
 </article>)}</section>
}

const steps=['Connect Kubernetes','Verify permissions','Discover workloads','Select scope','Prometheus','Jaeger','Telemetry coverage','Healthy baselines','Continuous monitoring','Dashboard']
export function OnboardingWizard({onDone}:{onDone:()=>void}){
 const [step,setStep]=useState(0),[context,setContext]=useState(''),[endpoint,setEndpoint]=useState('')
 const [selection,setNamespaces]=useState<string[]|null>(null),[attested,setAttested]=useState(false)
 const [workload,setWorkload]=useState(''),[scopeSaved,setScopeSaved]=useState(false)
 const refresh=useRefresh()
 const contexts=useQuery({queryKey:['contexts'],queryFn:()=>call<{contexts:string[]}>('/contexts')})
 const connection=useQuery({queryKey:['connection'],queryFn:()=>call<{context:string|null}>('/connection')})
 const discovery=useQuery({queryKey:['discovery','onboarding'],queryFn:()=>call<{namespaces:string[];
  workloads:{uid:string;name:string;namespace:string}[]}>('/discovery'),enabled:!!connection.data?.context})
 const permissions=useQuery({queryKey:['permissions','onboarding'],queryFn:()=>call<{permissions:{resource:string;state:string;namespace:string|null}[]}>('/permissions'),
  enabled:!!connection.data?.context&&step===1,retry:false})
 const monitor=useQuery({queryKey:['monitoring'],queryFn:()=>call<{monitoring:Monitor}>('/monitoring')})
 const mutate=useMutation({mutationFn:({path,method,body}:{path:string;method:string;body?:unknown})=>call(path,method,body),
 onSuccess:()=>{refresh()}})
 const perform=(path:string,method:string,body?:unknown)=>mutate.mutate({path,method,body})
 const capture=useMutation({mutationFn:()=>{const w=discovery.data?.workloads.find(w=>w.uid===workload)
  if(!w)throw new Error('Select a workload')
  return call('/workloads/'+encodeURIComponent(w.uid)+'/baselines?namespace='+encodeURIComponent(w.namespace),'POST',
   {healthy_window_confirmed:attested,range_seconds:3600})},onSuccess:()=>{setAttested(false);refresh()}})
 const status=monitor.data?.monitoring
 const namespaces=selection??status?.namespaces??[]
 const toggle=(n:string)=>{setScopeSaved(false);setNamespaces(old=>{const current=old??status?.namespaces??[];return current.includes(n)?current.filter(x=>x!==n):[...current,n]})}
 return <section className="wizard"><div className="section-heading"><div><small>GUIDED SETUP</small>
 <h3>Step {step+1} of {steps.length} · {steps[step]}</h3></div></div>
 <progress aria-label="Onboarding progress" value={step+1} max={steps.length}/>
 <nav aria-label="Onboarding steps" className="step-list">{steps.map((label,i)=><Button key={label} variant="ghost"
 aria-current={step===i?'step':undefined} onClick={()=>{setStep(i);setEndpoint('')}}>{i+1}. {label}</Button>)}</nav>
 {step===0&&<><p>Choose a local kubeconfig context. Credentials remain on the server.</p>
 <label>Context <select value={context} onChange={e=>setContext(e.target.value)}><option value="">Select context</option>
 {contexts.data?.contexts.map(c=><option key={c}>{c}</option>)}</select></label>
 <Button disabled={!context||mutate.isPending} onClick={()=>perform('/connection','PUT',{context})}>Connect</Button>
 <p>Connected · {connection.data?.context||'None'}</p>{contexts.error&&<p role="alert">{contexts.error.message}</p>}</>}
 {step===1&&<><p>TraceMesh checks read-only list permissions using SelfSubjectAccessReview.</p>
 {permissions.isPending&&connection.data?.context&&<p>Checking permissions…</p>}
 {permissions.error&&<p role="alert">{permissions.error.message}</p>}
 {permissions.data?.permissions.map(p=><p key={p.resource}>{p.resource} · {p.state}</p>)}
 {!connection.data?.context&&<p>Connect a context first.</p>}</>}
 {step===2&&<><p>Discovered {discovery.data?.namespaces.length??'—'} namespaces and {discovery.data?.workloads.length??'—'} workloads.</p>
 {discovery.error&&<p role="alert">{discovery.error.message}</p>}
 {discovery.data?.workloads.map(w=><p key={w.uid}>{w.namespace} / {w.name}</p>)}</>}
 {step===3&&<><p>Select namespaces to monitor. An empty selection includes all discovered namespaces.</p>
 <div className="coverage-list">{discovery.data?.namespaces.map(n=><label key={n}><input type="checkbox" checked={namespaces.includes(n)}
 onChange={()=>toggle(n)}/> {n}</label>)}</div>
 <Button disabled={!status||mutate.isPending} onClick={()=>{if(status){perform('/monitoring','PUT',{interval:status.interval,namespaces,
 recovery_count:status.recovery_count,retention_days:status.retention_days});setScopeSaved(true)}}}>Save scope</Button>
 {scopeSaved&&mutate.isSuccess&&<p>Scope saved.</p>}</>}
 {(step===4||step===5)&&<><p>{step===4?'Prometheus provides historical resource and HTTP metrics.':'Jaeger provides observed dependency paths.'}
  You may skip this optional integration.</p>
 <label>Trusted endpoint <input value={endpoint} placeholder={step===4?'http://localhost:9090':'http://localhost:16686'}
 onChange={e=>setEndpoint(e.target.value)}/></label>
 <Button disabled={!endpoint||mutate.isPending} onClick={()=>perform(step===4?'/prometheus':'/tracing','PUT',{endpoint})}>Validate and save</Button></>}
 {step===6&&<ReadinessView/>}
 {step===7&&<><p>Capture only a known healthy one-hour window. Existing anomaly checks reject contaminated observations.</p>
 <label>Workload <select value={workload} onChange={e=>setWorkload(e.target.value)}><option value="">Select workload</option>
 {discovery.data?.workloads.map(w=><option key={w.uid} value={w.uid}>{w.namespace} / {w.name}</option>)}</select></label>
 <label className="check-label"><input type="checkbox" checked={attested} onChange={e=>setAttested(e.target.checked)}/>
 I confirm this workload was healthy for the entire past hour</label>
 <Button disabled={!workload||!attested||capture.isPending} onClick={()=>capture.mutate()}>Capture healthy baseline</Button>
 {capture.error&&<p role="alert">{capture.error.message}</p>}{capture.isSuccess&&<p>Baseline saved.</p>}<BaselineView/></>}
 {step===8&&<><p>Monitoring is {status?.enabled?'running':'paused'}. Enable it when the selected workloads have sufficient healthy baselines.</p>
 <Button disabled={!status||status.enabled||mutate.isPending} onClick={()=>perform('/monitoring/start','POST')}>Enable continuous monitoring</Button></>}
 {step===9&&<><p>Open the dashboard to follow workload health and incidents.</p><Button onClick={onDone}>Open monitoring dashboard</Button></>}
 {mutate.error&&<p role="alert">{mutate.error.message}</p>}{mutate.isSuccess&&<p role="status">Configuration updated.</p>}
 <div className="wizard-actions"><Button disabled={step===0} onClick={()=>{setStep(step-1);setEndpoint('')}}>Back</Button>
 {step<9&&<Button onClick={()=>{setStep(step+1);setEndpoint('');mutate.reset()}}>{step===4||step===5?'Skip or continue':'Next'}</Button>}</div>
 </section>
}

type LabWorkload = {uid:string;name:string;namespace:string;pods:{uid:string;name:string;containers:{name:string}[]}[]}
export function ChaosLab(){
 const lab=useQuery({queryKey:['lab'],queryFn:()=>call<{enabled:boolean;mode:string;context:string|null;namespace:string|null}>('/lab'),retry:false})
 const inventory=useQuery({queryKey:['lab-inventory'],queryFn:()=>call<{workloads:LabWorkload[]}>('/lab/workloads'),enabled:!!lab.data?.enabled})
 const [uid,setUid]=useState(''),[pod,setPod]=useState(''),[container,setContainer]=useState('')
 const [fault,setFault]=useState('cpu'),[duration,setDuration]=useState(30),[intensity,setIntensity]=useState(25)
 const w=inventory.data?.workloads.find(w=>w.uid===uid),p=w?.pods.find(p=>p.uid===pod)
 const preview=useMutation({mutationFn:()=>call<{manifest:unknown;instructions:string}>('/lab/preview','POST',
  {workload_uid:uid,pod_uid:pod,container,fault,duration,intensity})})
 return <section><h3>Development Chaos Testing Lab</h3><p>Preview only. This service has no Chaos Mesh write access.</p>
 {lab.isPending&&<p>Checking lab configuration…</p>}{lab.error&&<p role="alert">{lab.error.message}</p>}
 {lab.data&&!lab.data.enabled&&<p>Disabled by default. A local administrator may configure the lab context and namespace and enable preview on the API.</p>}
 {lab.data?.enabled&&<><p>Restricted to {lab.data.context} / {lab.data.namespace}. Verify the selected pod before any manual execution.</p>
 <label>Workload <select value={uid} onChange={e=>{setUid(e.target.value);setPod('');setContainer('');preview.reset()}}>
 <option value="">Select workload</option>{inventory.data?.workloads.filter(w=>w.namespace===lab.data?.namespace).map(w=><option key={w.uid} value={w.uid}>{w.name}</option>)}</select></label>
 <label>Pod <select value={pod} onChange={e=>{setPod(e.target.value);setContainer('');preview.reset()}}><option value="">Select pod</option>
 {w?.pods.map(p=><option key={p.uid} value={p.uid}>{p.name}</option>)}</select></label>
 <label>Container <select value={container} onChange={e=>{setContainer(e.target.value);preview.reset()}}><option value="">Select container</option>
 {p?.containers.map(c=><option key={c.name}>{c.name}</option>)}</select></label>
 <label>Fault <select value={fault} onChange={e=>{setFault(e.target.value);preview.reset()}}><option value="cpu">CPU stress</option><option value="memory">Memory stress</option></select></label>
 <label>Duration (seconds) <input type="number" min={10} max={120} value={duration} onChange={e=>{setDuration(Number(e.target.value));preview.reset()}}/></label>
 <label>Intensity ({fault==='cpu'?'percent':'MB'}) <input type="number" min={1} max={50} value={intensity} onChange={e=>{setIntensity(Number(e.target.value));preview.reset()}}/></label>
 <Button disabled={!container||preview.isPending} onClick={()=>preview.mutate()}>Preview manifest</Button>
 {inventory.error&&<p role="alert">{inventory.error.message}</p>}{preview.error&&<p role="alert">{preview.error.message}</p>}
 {preview.data&&<><pre>{JSON.stringify(preview.data.manifest,null,2)}</pre><p>{preview.data.instructions}</p>
 <p>Use the configured context and namespace for any separately approved manual action.</p></>}</>}</section>
}
