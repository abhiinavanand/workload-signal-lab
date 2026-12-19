import {render, screen, waitFor} from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import {QueryClient, QueryClientProvider} from '@tanstack/react-query'
import {afterEach, expect, test, vi} from 'vitest'
import {BaselineView, ChaosLab, OnboardingWizard, ReadinessView} from './onboarding'

const workload={uid:'w1',name:'web',namespace:'example',identity:'unverified',
 metrics:{cpu:{state:'healthy',value:0}},baselines:{cpuMillicores:{count:10,mean:5,std:15,
 effective_std_floor:15,effective_std:15,ready:true,latest:0,timestamp:100,unit:'mCPU',observation_state:'healthy'}},
 rejected_captures:[{timestamp:100,reason:'Contaminated',counts:{cpuMillicores:2}}]}
const ready={context:'kind-example',integrations:{kubernetes:{state:'healthy'},prometheus:{state:'not_configured'},
 jaeger:{state:'unavailable'}},namespaces:['example'],workloads:[workload],metrics_server:'available',
 trace:{state:'stale',observed_traces:0,verified_edges:0},limitations:[],
 capabilities:{resource_workloads:1,http_workloads:0,detector_ready_workloads:1,verified_dependency_edges:0}}
function mount(child:React.ReactNode){
 return render(<QueryClientProvider client={new QueryClient({defaultOptions:{queries:{retry:false},mutations:{retry:false}}})}>{child}</QueryClientProvider>)
}
afterEach(()=>vi.unstubAllGlobals())
test('guided setup connects, saves scope, skips optional integrations and starts monitoring',async()=>{
 let connected=false,enabled=false
 const fetchMock=vi.fn(async(path:string,options?:RequestInit)=>{
  let data:unknown={}
  if(path==='/api/contexts')data={contexts:['kind-example']}
  else if(path==='/api/connection'){
   if(options?.method==='PUT')connected=true
   data={context:connected?'kind-example':null}
  }else if(path.startsWith('/api/discovery'))data={namespaces:['example'],workloads:[workload]}
  else if(path.startsWith('/api/permissions'))data={permissions:[{resource:'pods',state:'allowed'}]}
  else if(path.startsWith('/api/onboarding/readiness'))data=ready
  else if(path.startsWith('/api/monitoring/cycles'))data={cycles:[]}
  else if(path==='/api/monitoring')data={monitoring:{enabled,interval:15,namespaces:['example'],recovery_count:3,retention_days:30}}
  else if(path==='/api/monitoring/start'){enabled=true;data={enabled}}
  else if(path.includes('/baselines'))data={baselines:{}}
  return {ok:true,json:async()=>data}
 })
 vi.stubGlobal('fetch',fetchMock)
 const done=vi.fn(),user=userEvent.setup()
 mount(<OnboardingWizard onDone={done}/>)
 await screen.findByRole('option',{name:'kind-example'})
 await user.selectOptions(screen.getByRole('combobox'),'kind-example')
 await user.click(screen.getByRole('button',{name:'Connect'}))
 await screen.findByText('Connected · kind-example')
 await user.click(screen.getByRole('button',{name:'Next'}))
 await screen.findByText('pods · allowed')
 await user.click(screen.getByRole('button',{name:'Next'}))
 await screen.findByText('example / web')
 await user.click(screen.getByRole('button',{name:'Next'}))
 await user.click(await screen.findByRole('button',{name:'Save scope'}))
 await screen.findByText('Scope saved.')
 await user.click(screen.getByRole('button',{name:'Next'}))
 await user.click(screen.getByRole('button',{name:'Skip or continue'}))
 await user.click(screen.getByRole('button',{name:'Skip or continue'}))
 await screen.findByText(/Fresh resource metrics/)
 await user.click(screen.getByRole('button',{name:'Next'}))
 const capture=await screen.findByRole('button',{name:'Capture healthy baseline'})
 expect(capture).toBeDisabled()
 await user.selectOptions(screen.getByRole('combobox',{name:/Workload/}),'w1')
 await user.click(screen.getByRole('checkbox',{name:/entire past hour/}))
 await user.click(capture)
 await screen.findByText('Baseline saved.')
 await user.click(screen.getByRole('button',{name:'Next'}))
 await user.click(screen.getByRole('button',{name:'Enable continuous monitoring'}))
 await waitFor(()=>expect(fetchMock).toHaveBeenCalledWith('/api/monitoring/start',expect.objectContaining({method:'POST'})))
 await user.click(screen.getByRole('button',{name:'Next'}))
 await user.click(screen.getByRole('button',{name:'Open monitoring dashboard'}))
 expect(done).toHaveBeenCalled()
})
test('readiness and baseline views show missing telemetry and rejected captures',async()=>{
 vi.stubGlobal('fetch',vi.fn(async(path:string)=>({ok:true,json:async()=>path.includes('/cycles')?{cycles:[]}:ready})))
 mount(<><ReadinessView/><BaselineView/></>)
 expect((await screen.findAllByText('unverified')).length).toBeGreaterThan(0)
 expect(await screen.findByText(/Rejected capture/)).toBeInTheDocument()
 expect(screen.getByText(/Topology-aware RCA/)).toHaveTextContent('Unavailable')
})
test('lab stays disabled without server opt-in',async()=>{
 vi.stubGlobal('fetch',vi.fn(async()=>({ok:true,json:async()=>({enabled:false,mode:'preview_only'})})))
 mount(<ChaosLab/>)
 expect(await screen.findByText(/Disabled by default/)).toBeInTheDocument()
 expect(screen.queryByRole('button',{name:'Preview manifest'})).not.toBeInTheDocument()
})
