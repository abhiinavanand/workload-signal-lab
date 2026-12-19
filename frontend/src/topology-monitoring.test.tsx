import type {ReactNode} from 'react'
import {render, screen} from '@testing-library/react'
import {QueryClient, QueryClientProvider} from '@tanstack/react-query'
import {afterEach, expect, test, vi} from 'vitest'
import {Topology} from './topology'
import type {MonitoringHook} from './monitoring'

vi.mock('@xyflow/react',()=>{
 const fitView=vi.fn()
 return {
  MarkerType:{ArrowClosed:'arrow'},
  ReactFlowProvider:({children}:{children:ReactNode})=><>{children}</>,
  ReactFlow:({nodes,edges,children}:{nodes:{id:string;data:{label:ReactNode};style:{border:string}}[];
   edges:{id:string;style:{stroke:string}}[];children:ReactNode})=><div>
   {nodes.map(n=><div key={n.id} data-testid={'node-'+n.id} data-border={n.style.border}>{n.data.label}</div>)}
   {edges.map(e=><div key={e.id} data-testid={'edge-'+e.id} data-stroke={e.style.stroke}/>)}
   {children}</div>,
  Background:()=>null,Controls:()=>null,useReactFlow:()=>({fitView})
 }
})
afterEach(()=>vi.unstubAllGlobals())
test('highlights verified affected nodes and observed paths',async()=>{
 const graph={state:'available',observed_traces:4,nodes:[
  {id:'a',name:'caller',namespace:'app',kind:'Deployment',identity:'verified_pod_uid'},
  {id:'b',name:'callee',namespace:'app',kind:'Deployment',identity:'verified_pod_uid'}],
 edges:[{caller:'a',callee:'b',count:4,last_observed:100,first_observed:90,errors:0,source:'jaeger_client_server_spans'}]}
 vi.stubGlobal('fetch',vi.fn(async()=>({ok:true,json:async()=>graph})))
 const monitor={data:{monitoring:{enabled:false,snapshot:{}},incidents:[{status:'Ongoing',
 payload:{root:'b',members:['a','b'],edges:[['a','b']],candidates:[{paths:[['a','b']]}]}}]}} as unknown as MonitoringHook
 render(<QueryClientProvider client={new QueryClient({defaultOptions:{queries:{retry:false}}})}>
 <Topology monitor={monitor}/></QueryClientProvider>)
 expect(await screen.findByTestId('node-b')).toHaveAttribute('data-border','2px solid #d38b7e')
 expect(screen.getByTestId('node-a')).toHaveAttribute('data-border','2px solid #c5aa73')
 expect(screen.getByTestId('edge-a-b')).toHaveAttribute('data-stroke','#c5aa73')
})
