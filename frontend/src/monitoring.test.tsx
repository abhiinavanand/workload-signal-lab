import {act, render, screen, waitFor} from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import {QueryClient, QueryClientProvider} from '@tanstack/react-query'
import {afterEach, expect, test, vi} from 'vitest'
import {HealthBadge, IncidentsPage, MonitoringPanel, useMonitoring, type Incident} from './monitoring'

vi.mock('./prometheus',()=>({WorkloadHistory:()=> <div>Metric charts</div>}))
const incident:Incident={id:'incident-1',context:'test',namespace:'app',status:'Ongoing',
 detected_at:100,last_seen:110,recovery_at:null,resolved_at:null,healthy_count:0,
 payload:{members:['u'],workloads:{u:'web'},candidates:[{uid:'u',name:'web',namespace:'app',score:0.8,rank:1,role:'anomaly',paths:[]}],
 root:'u',severity:0.8,types:['cpuMillicores'],edges:[],limitations:['Partial telemetry'],coverage:{}}}
const initial={monitoring:{enabled:false,interval:15,namespaces:['app'],recovery_count:3,retention_days:30,
 last_success:null,last_error:null,snapshot:{}},incidents:[incident]}
class Stream {
 static instance:Stream
 onopen:(()=>void)|null=null
 onerror:(()=>void)|null=null
 listeners:Record<string,()=>void>={}
 close=vi.fn()
 constructor(){Stream.instance=this}
 addEventListener(name:string,fn:()=>void){this.listeners[name]=fn}
}
function Harness(){
 const monitor=useMonitoring()
 return <><MonitoringPanel monitor={monitor}/><IncidentsPage monitor={monitor}/>
 <HealthBadge state={monitor.data?.monitoring.enabled?'Anomalous':'Unknown'}/>
 <span>CPU {Object.values(monitor.data?.monitoring.snapshot||{})[0]?.metrics.cpuMillicores?.observed??'missing'}</span></>
}
function mount(){
 const client=new QueryClient({defaultOptions:{queries:{retry:false},mutations:{retry:false}}})
 render(<QueryClientProvider client={client}><Harness/></QueryClientProvider>)
}
afterEach(()=>vi.unstubAllGlobals())
test('controls, live updates, reconnect and cleanup',async()=>{
 let data=structuredClone(initial)
 const fetchMock=vi.fn(async(path:string,opts?:RequestInit)=>{
  if(path.endsWith('/start')&&opts?.method==='POST')data={...data,monitoring:{...data.monitoring,enabled:true}}
  return {ok:true,json:async()=>data}
 })
 vi.stubGlobal('fetch',fetchMock);vi.stubGlobal('EventSource',Stream)
 mount()
 await userEvent.setup().click(await screen.findByRole('button',{name:'Start monitoring'}))
 await screen.findByText('Anomalous')
 act(()=>Stream.instance.onopen?.())
 expect(screen.getByText(/Updates Live/)).toBeInTheDocument()
 act(()=>Stream.instance.onerror?.())
 expect(screen.getByText(/Reconnecting/)).toBeInTheDocument()
 data={...data,incidents:[],monitoring:{...data.monitoring,snapshot:{u:{uid:'u',name:'web',namespace:'app',
 state:'Healthy',severity:0,metrics:{cpuMillicores:{observed:42}}}}}}
 act(()=>Stream.instance.listeners.workloads())
 await screen.findByText('CPU 42')
 act(()=>Stream.instance.listeners.incidents())
 await screen.findByText('No matching incidents.')
 expect(fetchMock).toHaveBeenCalledWith('/api/monitoring/start',{method:'POST'})
})
test('filters incidents and renders evidence and limitations',async()=>{
 vi.stubGlobal('fetch',vi.fn(async(path:string)=>({ok:true,json:async()=>path.includes('/incidents/')
  ? {...incident,observations:[{timestamp:100,cpu:'high'}],rankings:[],transitions:[{timestamp:100,status:'Ongoing',reason:'Persistent anomaly'}]}:initial})))
 vi.stubGlobal('EventSource',Stream)
 mount()
 const user=userEvent.setup()
 await user.type(await screen.findByPlaceholderText('Search incidents'),'missing')
 expect(screen.getByText('No matching incidents.')).toBeInTheDocument()
 await user.clear(screen.getByPlaceholderText('Search incidents'))
 await user.click(screen.getByRole('button',{name:'incident-1'}))
 await screen.findByText('Partial telemetry')
 expect(screen.getByText('Persistent anomaly',{exact:false})).toBeInTheDocument()
 expect(screen.getByText('Metric charts')).toBeInTheDocument()
})
test('source failure remains visible and polling is available',async()=>{
 vi.stubGlobal('EventSource',undefined)
 vi.stubGlobal('fetch',vi.fn(async()=>{throw Error('offline')}))
 mount()
 await waitFor(()=>expect(screen.getAllByText('offline').length).toBeGreaterThan(0))
 expect(screen.getByText('Unknown')).toBeInTheDocument()
})
