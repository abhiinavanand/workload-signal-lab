import {Component, useEffect, useState, type ReactNode} from 'react'
import {apiFetch} from './lib/api'
import {Button} from './components/ui/button'

export type Account={id:string;username:string;role:'administrator'|'viewer'}
export async function authRequest(path:string,body?:unknown,method='POST'){
 const response=await apiFetch('/api'+path,body===undefined?{method}:{method,
  headers:{'Content-Type':'application/json'},body:JSON.stringify(body)})
 const data=await response.json().catch(()=>({}))
 if(!response.ok){
  if(response.status===401)throw new Error('Invalid username or password.')
  if(response.status===429)throw new Error('Too many attempts. Try again later.')
  if(response.status===503)throw new Error(data.detail?.code==='database_unavailable'?'Database unavailable. Retry later.':'Check the API authentication configuration.')
  throw new Error(typeof data.detail==='string'?data.detail:'Request failed')
 }
 return data
}
type AuthIssue='backend_unreachable'|'database_unavailable'|'invalid_configuration'
const issueText:Record<AuthIssue,{title:string;message:string}>={
 backend_unreachable:{title:'Backend unreachable',message:'Start the TraceMesh API and check the frontend API proxy, then retry.'},
 database_unavailable:{title:'Database unavailable',message:'Check PostgreSQL connectivity and run the database migrations, then retry.'},
 invalid_configuration:{title:'Invalid configuration',message:'Check the API version and authentication configuration, then restart the backend.'}
}
async function responseIssue(response:Response):Promise<AuthIssue>{
 const body=await response.json().catch(()=>({}))
 const code=body?.detail?.code
 if(code==='database_unavailable'||code==='invalid_configuration')return code
 if(response.status===404||response.status===405)return 'invalid_configuration'
 return 'backend_unreachable'
}
export function AuthGate({children}:{children:(account:Account,logout:()=>void)=>ReactNode}){
 const [account,setAccount]=useState<Account|null>(null)
 const [state,setState]=useState<'loading'|'login'|'setup'|'error'>('loading')
 const [issue,setIssue]=useState<AuthIssue>('backend_unreachable')
 const [error,setError]=useState('')
 const [username,setUsername]=useState(''),[password,setPassword]=useState(''),[token,setToken]=useState('')
 const [busy,setBusy]=useState(false)
 async function check(){
  setState('loading')
  try{
   const r=await fetch('/api/auth/me')
   if(r.ok){setAccount(await r.json());return}
   if(r.status!==401){setIssue(await responseIssue(r));setState('error');return}
   const status=await fetch('/api/auth/setup-status')
   if(!status.ok){setIssue(await responseIssue(status));setState('error');return}
   const info=await status.json()
   if(typeof info.setup_required!=='boolean'||typeof info.setup_enabled!=='boolean'){
    setIssue('invalid_configuration');setState('error');return
   }
   if(info.setup_required&&!info.setup_enabled){
    setIssue('invalid_configuration');setState('error');return
   }
   if(!info.setup_required&&document.cookie.includes('tm_csrf='))setError('Session expired. Sign in again.')
   setState(info.setup_required?'setup':'login')
  }catch{setIssue('backend_unreachable');setState('error')}
 }
 useEffect(()=>{
  void Promise.resolve().then(check)
  const expired=()=>{setAccount(null);setPassword('');setToken('');setError('Session expired. Sign in again.');setState('login')}
  window.addEventListener('session-expired',expired)
  return ()=>window.removeEventListener('session-expired',expired)
 },[])
 async function submit(){
  setBusy(true);setError('')
  try{
   const result=await authRequest(state==='setup'?'/auth/setup':'/auth/login',
    {username,password,...(state==='setup'?{token}:{})})
   setAccount(result);setPassword('');setToken('')
  }catch(e){setError(e instanceof Error?e.message:'Unable to sign in. Check the API connection.')}finally{setBusy(false)}
 }
 function logout(){
  void authRequest('/auth/logout',{}).then(()=>{setAccount(null);setState('login');setError('')})
   .catch(()=>setError('Sign out failed. Check the API connection and retry.'))
 }
 if(account)return <>{children(account,logout)}{error&&<p role="alert">{error}</p>}</>
 if(state==='loading')return <main><p role="status">Checking session…</p></main>
 if(state==='error')return <main className="auth-page"><section><h1>{issueText[issue].title}</h1>
  <p role="alert">{issueText[issue].message}</p>
  {issue==='invalid_configuration'&&<p>For a fresh local installation, configure SESSION_SECRET and BOOTSTRAP_TOKEN before starting the API.</p>}
  <Button onClick={()=>void check()}>Retry</Button></section></main>
 return <main className="auth-page"><section><h1>{state==='setup'?'Set up administrator':'Sign in to TraceMesh'}</h1>
 <p>{state==='setup'?'Initial setup requires the operator bootstrap token.':'Authentication required to access the dashboard.'}</p>
 <form onSubmit={e=>{e.preventDefault();void submit()}} className="settings-grid">
 <label>Username<input autoComplete="username" required minLength={3} maxLength={64} value={username} onChange={e=>setUsername(e.target.value)}/></label>
 <label>Password<input type="password" autoComplete={state==='setup'?'new-password':'current-password'} required minLength={12} maxLength={128} value={password} onChange={e=>setPassword(e.target.value)}/></label>
 {state==='setup'&&<label>Bootstrap token<input type="password" autoComplete="off" required value={token} onChange={e=>setToken(e.target.value)}/></label>}
 <Button disabled={busy} type="submit">{busy?'Working…':state==='setup'?'Create administrator':'Sign in'}</Button>
 </form>{error&&<p role="alert">{error}</p>}</section></main>
}

export class ErrorBoundary extends Component<{children:ReactNode},{failed:boolean}>{
 state={failed:false}
 static getDerivedStateFromError(){return {failed:true}}
 render(){return this.state.failed?<main><h1>Something went wrong</h1><button onClick={()=>window.location.reload()}>Reload dashboard</button></main>:this.props.children}
}

export function SecuritySettings(){
 const [users,setUsers]=useState<Account[]>([]),[error,setError]=useState('')
 const [username,setUsername]=useState(''),[password,setPassword]=useState(''),[role,setRole]=useState<Account['role']>('viewer')
 const [rules,setRules]=useState<{id:string;channel:string;destination:string;enabled:boolean;cooldown:number}[]>([])
 const [destinations,setDestinations]=useState<string[]>([]),[destination,setDestination]=useState('')
 const [channel,setChannel]=useState('email'),[enabled,setEnabled]=useState(false)
 const [cooldown,setCooldown]=useState(300),[resetId,setResetId]=useState(''),[resetPassword,setResetPassword]=useState('')
 const [retention,setRetention]=useState<Record<string,number>>({})
 async function refresh(){
  try{
   const get=async(path:string)=>{const r=await apiFetch('/api'+path);if(!r.ok)throw Error('Settings unavailable');return r.json()}
   const [u,n,r]=await Promise.all([get('/auth/users'),get('/notifications'),get('/retention')])
   setUsers(u.users);setRules(n.rules);setDestinations(n.destinations);setRetention(r)
  }catch(e){setError((e as Error).message)}
 }
 useEffect(()=>{void Promise.resolve().then(refresh)},[])
 async function save(path:string,body:unknown,method='POST'){
  try{setError('');await authRequest(path,body,method);setPassword('');await refresh()}
  catch(e){setError((e as Error).message)}
 }
 return <>
 <section><h3>Users</h3>{users.map(u=><p key={u.id}>{u.username} · {u.role}{' '}
 <Button onClick={()=>void save('/auth/users/'+u.id,{role:u.role==='viewer'?'administrator':'viewer'},'PUT')}>Change role</Button>{' '}
 <Button onClick={()=>{setResetId(u.id);setResetPassword('')}}>Reset password</Button></p>)}
 {resetId&&<form className="settings-grid" onSubmit={e=>{e.preventDefault()
  void authRequest('/auth/users/'+resetId+'/password',{password:resetPassword}).then(()=>{setResetId('');setResetPassword('')})
   .catch(err=>setError(err.message))}}>
  <label>New password<input type="password" autoComplete="new-password" required minLength={12} maxLength={128} value={resetPassword} onChange={e=>setResetPassword(e.target.value)}/></label>
  <Button type="submit">Confirm password reset</Button></form>}
 <form className="settings-grid" onSubmit={e=>{e.preventDefault();void save('/auth/users',{username,password,role})}}>
 <label>New username<input required value={username} onChange={e=>setUsername(e.target.value)}/></label>
 <label>New password<input type="password" required minLength={12} value={password} onChange={e=>setPassword(e.target.value)}/></label>
 <label>Role<select value={role} onChange={e=>setRole(e.target.value as Account['role'])}><option>viewer</option><option>administrator</option></select></label>
 <Button type="submit">Create user</Button></form></section>
 <section><h3>Incident notifications</h3>{rules.map(r=><p key={r.id}>{r.channel} · {r.destination} · {r.enabled?'Enabled':'Disabled'}{' '}
 <Button onClick={()=>void save('/notifications/'+r.id,{...r,enabled:!r.enabled},'PUT')}>Toggle</Button>{' '}
 <Button onClick={()=>void save('/notifications/'+r.id,{},'DELETE')}>Remove</Button></p>)}
 <form className="settings-grid" onSubmit={e=>{e.preventDefault();void save('/notifications',{channel,destination,enabled,cooldown})}}>
 <label>Channel<select value={channel} onChange={e=>setChannel(e.target.value)}><option>email</option><option>webhook</option><option>slack</option></select></label>
 <label>Destination<select required value={destination} onChange={e=>setDestination(e.target.value)}><option value="">Select destination</option>{destinations.map(d=><option key={d}>{d}</option>)}</select></label>
 <label><input type="checkbox" checked={enabled} onChange={e=>setEnabled(e.target.checked)}/> Enable delivery</label>
 <label>Cooldown seconds<input type="number" min={30} max={86400} value={cooldown} onChange={e=>setCooldown(Number(e.target.value))}/></label>
 <Button type="submit">Add notification</Button></form></section>
 <section><h3>Retention</h3><form className="settings-grid" onSubmit={e=>{e.preventDefault();void save('/retention',retention,'PUT')}}>
 {Object.entries(retention).map(([k,v])=><label key={k}>{k.replaceAll('_',' ')}<input type="number" min={0} value={v} onChange={e=>setRetention({...retention,[k]:Number(e.target.value)})}/></label>)}
 <Button type="submit">Save retention</Button></form></section>
 {error&&<p role="alert">{error}</p>}</>
}
