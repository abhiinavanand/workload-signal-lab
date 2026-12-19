import {render, screen, waitFor, act, fireEvent} from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import {afterEach, expect, test, vi} from 'vitest'
import {AuthGate} from './auth'
import {apiFetch} from './lib/api'

afterEach(()=>{vi.unstubAllGlobals();document.cookie='tm_csrf=; Max-Age=0; path=/'})
const response=(status:number,data:unknown)=>({status,ok:status>=200&&status<300,json:async()=>data})

test('initial setup, login and session expiration',async()=>{
 const fetchMock=vi.fn(async(path:string,options?:RequestInit)=>{
  if(path==='/api/auth/me')return response(401,{})
  if(path==='/api/auth/setup-status')return response(200,{setup_required:true,setup_enabled:true})
  if(path==='/api/auth/setup'&&options?.method==='POST')return response(200,{id:'1',username:'admin',role:'administrator'})
  return response(200,{})
 })
 vi.stubGlobal('fetch',fetchMock)
 render(<AuthGate>{account=><p>Signed in as {account.username}</p>}</AuthGate>)
 const user=userEvent.setup()
 await screen.findByText('Set up administrator')
 fireEvent.change(screen.getByLabelText('Username'),{target:{value:'admin'}})
 fireEvent.change(screen.getByLabelText('Password'),{target:{value:'a long test password'}})
 fireEvent.change(screen.getByLabelText('Bootstrap token'),{target:{value:'bootstrap token'}})
 await user.click(screen.getByRole('button',{name:'Create administrator'}))
 await screen.findByText('Signed in as admin')
 act(()=>window.dispatchEvent(new Event('session-expired')))
 await screen.findByText('Sign in to TraceMesh')
 expect(screen.getByRole('alert')).toHaveTextContent('Session expired')
})

test('mutations include CSRF and unauthorized responses expire the session',async()=>{
 document.cookie='tm_csrf=token; path=/'
 const fetchMock=vi.fn(async()=>response(401,{}))
 const expired=vi.fn()
 window.addEventListener('session-expired',expired)
 vi.stubGlobal('fetch',fetchMock)
 await apiFetch('/api/monitoring',{method:'PUT',body:'{}'})
 const options=fetchMock.mock.calls[0] as unknown as [string,RequestInit]
 expect(new Headers(options[1].headers).get('X-CSRF-Token')).toBe('token')
 await waitFor(()=>expect(expired).toHaveBeenCalled())
 window.removeEventListener('session-expired',expired)
})

test.each([
 [404,{},'Invalid configuration'],
 [503,{detail:{code:'database_unavailable'}},'Database unavailable'],
 [503,{detail:{code:'invalid_configuration'}},'Invalid configuration'],
 [502,{},'Backend unreachable'],
])('reports sanitized startup issue for HTTP %s',async(status,body,title)=>{
 vi.stubGlobal('fetch',vi.fn(async()=>response(status,body)))
 render(<AuthGate>{()=>null}</AuthGate>)
 expect(await screen.findByRole('heading',{name:title})).toBeInTheDocument()
 expect(screen.getByRole('button',{name:'Retry'})).toBeInTheDocument()
})

test('existing installation opens login after an unauthenticated response',async()=>{
 vi.stubGlobal('fetch',vi.fn(async(path:string)=>path.endsWith('/me')
  ?response(401,{}):response(200,{setup_required:false,setup_enabled:false})))
 render(<AuthGate>{()=>null}</AuthGate>)
 expect(await screen.findByRole('heading',{name:'Sign in to TraceMesh'})).toBeInTheDocument()
})
