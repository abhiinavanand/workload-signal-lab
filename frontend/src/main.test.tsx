import {render, screen, waitFor} from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import {QueryClient, QueryClientProvider} from '@tanstack/react-query'
import {afterEach, expect, test, vi} from 'vitest'
import {App} from './main'

afterEach(()=>vi.unstubAllGlobals())

function setup(connected=false){
 let active=connected
 const fetchMock=vi.fn(async (input:string, options?:RequestInit)=>{
  const path=String(input)
  let body:unknown
  if(path==='/api/integrations') body={context:active?'kind-dev':null,integrations:{}}
  else if(path==='/api/monitoring') body={monitoring:{enabled:false,interval:15,namespaces:[],recovery_count:3,retention_days:30,last_success:null,last_error:null,snapshot:{}},incidents:[]}
  else if(path==='/api/contexts') body={contexts:['kind-dev']}
  else if(path==='/api/connection' && options?.method==='PUT'){active=true;body={context:'kind-dev'}}
  else if(path==='/api/connection') body={context:active?'kind-dev':null}
  else if(path.startsWith('/api/permissions')) body={permissions:[{group:'core',resource:'nodes',namespace:null,state:'denied'}]}
  else if(path.startsWith('/api/discovery')) body={namespaces:['ops-demo'],node_count:1,metrics_status:'unavailable',warnings:[],events:[],pods:[],workloads:[{uid:'1',name:'web',namespace:'ops-demo',kind:'Deployment',desired:2,available:2,restarts:0,pods:[]}]}
  else throw Error(path)
  return {ok:true,json:async()=>body}
 })
 vi.stubGlobal('fetch',fetchMock)
 render(<QueryClientProvider client={new QueryClient({defaultOptions:{queries:{retry:false}}})}><App/></QueryClientProvider>)
 return fetchMock
}

test('select context and connect',async()=>{
 const fetchMock=setup()
 const user=userEvent.setup()
 await user.click(await screen.findByText('Open settings'))
 await user.selectOptions(screen.getByRole('combobox',{name:'Cluster context'}), 'kind-dev')
 await user.click(screen.getByRole('button',{name:'Connect'}))
 await waitFor(()=>expect(fetchMock).toHaveBeenCalledWith('/api/connection',expect.objectContaining({method:'PUT'})))
})

test('inspect workload and filter namespace with permission warning',async()=>{
 const fetchMock=setup(true)
 const user=userEvent.setup()
 await screen.findByRole('button',{name:'web'})
 await screen.findByText('Permission limitations')
 await user.selectOptions(screen.getByRole('combobox'),'ops-demo')
 await waitFor(()=>expect(fetchMock).toHaveBeenCalledWith('/api/discovery?namespace=ops-demo',undefined))
 await user.click(await screen.findByRole('button',{name:'web'}))
 expect(screen.getByRole('button',{name:'Back'})).toBeInTheDocument()
})

test('shows missing metrics without substituting values',async()=>{
 setup(true)
 await screen.findByRole('button',{name:'web'})
 expect(screen.getByText(/Unavailable \/ Unavailable/)).toBeInTheDocument()
})

test('shows disconnected empty state',async()=>{
 setup()
 expect(await screen.findByText('No cluster connected')).toBeInTheDocument()
})

test('viewer has no configuration or monitoring controls',async()=>{
 vi.stubGlobal('fetch',vi.fn(async()=>({ok:true,json:async()=>({
  context:null,integrations:{},monitoring:{enabled:false,interval:15,namespaces:[],
   recovery_count:3,retention_days:30,last_success:null,last_error:null,snapshot:{}},incidents:[]
 })})))
 render(<QueryClientProvider client={new QueryClient({defaultOptions:{queries:{retry:false}}})}>
  <App account={{id:'viewer',username:'reader',role:'viewer'}}/></QueryClientProvider>)
 await screen.findByText('No cluster connected')
 expect(screen.queryByRole('button',{name:'Settings'})).not.toBeInTheDocument()
 expect(screen.queryByRole('button',{name:'Open guided setup'})).not.toBeInTheDocument()
 expect(screen.queryByRole('button',{name:'Start monitoring'})).not.toBeInTheDocument()
})
