// Inactive Worker source. Requires a private D1 binding CLAIMS and a reviewed commit.
// CREATE TABLE uses (run TEXT PRIMARY KEY);
const repo = 'Gayb0iiiii/wa-maps-data'
const github = 'https://token.actions.githubusercontent.com'
const branch = 'refs/heads/main'
const enc = s => new TextEncoder().encode(s)
const encode = bytes => btoa(String.fromCharCode(...new Uint8Array(bytes)))
  .replaceAll('+','-').replaceAll('/','_').replace(/=+$/, '')
const decode = s => Uint8Array.from(atob(s.replaceAll('-','+').replaceAll('_','/')), c => c.charCodeAt(0))
const pack = o => encode(enc(JSON.stringify(o)))
function requireOK(ok) { if (!ok) throw new Error('denied') }

export function checkContext(c, env, now, file, environment) {
  if (file === 'wa-publisher.yml') {
    requireOK(c.actor_id === '39578825' && c.repository_owner_id === '39578825' &&
      c.run_attempt === '1')
  }
  const workflow = repo+'/.github/workflows/'+file+'@'+branch
  requireOK(/^[0-9a-f]{40}$/.test(env.APPROVED_SHA) &&
    c.iss === github && c.aud === env.ORIGIN && c.repository === repo &&
    c.repository_id === '1495134299' && c.repository_owner === 'Gayb0iiiii' &&
    c.repository_visibility === 'public' && c.environment === environment &&
    c.ref === branch && c.ref_type === 'branch' && c.event_name === 'workflow_dispatch' &&
    c.workflow_ref === workflow && c.workflow_sha === env.APPROVED_SHA && c.sha === env.APPROVED_SHA &&
    (!c.job_workflow_ref || c.job_workflow_ref === workflow) &&
    c.runner_environment === 'github-hosted' &&
    [c.iat,c.nbf,c.exp].every(Number.isSafeInteger) && c.nbf <= now && c.iat <= now &&
    now-c.iat <= 120 && now < c.exp && c.exp-c.iat <= 600 &&
    [c.run_id,c.run_attempt].every(n=>typeof n === 'string' && /^[1-9][0-9]{0,19}$/.test(n)))
  return c.run_id+'-'+c.run_attempt
}

export function authorize(c, env, now) {
  const run = checkContext(c,env,now,'wa-r2-storage.yml','wa-r2-rehearsal')
  const keys = ['primary/small.bin','primary/sample.bin','primary/restore.bin',
                'recovery/small.bin','recovery/sample.bin']
  return {run, paths:keys.map(s=>'rehearsal/'+run+'/'+s)}
}

export async function verify(token, load = fetch) {
  const parts = token.split('.')
  requireOK(parts.length === 3 && parts.every(p=>/^[A-Za-z0-9_-]+$/.test(p)))
  const [head,body,sig] = parts
  const h = JSON.parse(new TextDecoder().decode(decode(head)))
  requireOK(h.alg === 'RS256' && typeof h.kid === 'string' && !h.crit)
  const response = await load(github+'/.well-known/jwks',{redirect:'error'})
  requireOK(response.ok)
  const matches = (await response.json()).keys.filter(k=>k.kid===h.kid && k.kty==='RSA' && k.use==='sig')
  requireOK(matches.length===1)
  const key = await crypto.subtle.importKey('jwk', matches[0],
    {name:'RSASSA-PKCS1-v1_5',hash:'SHA-256'},false,['verify'])
  requireOK(await crypto.subtle.verify('RSASSA-PKCS1-v1_5',key,decode(sig),enc(head+'.'+body)))
  return JSON.parse(new TextDecoder().decode(decode(body)))
}

export async function reserve(db,run) {
  const r = await db.prepare('INSERT OR IGNORE INTO uses (run) VALUES (?)').bind(run).run()
  requireOK(r.success && r.meta.changes===1)
}

export async function issue(env,paths,now,write) {
  const account=env.R2_ACCOUNT
  requireOK(/^[0-9a-f]{32}$/.test(account) && env.PARENT_ID && env.PARENT_SECRET)
  const claims={iss:env.PARENT_ID,sub:account,aud:account+'.r2.cloudflarestorage.com',
    bucket:'wa-maps-checkpoints',actions:write===true ? ['HeadObject','GetObject','PutObject'] : ['HeadObject','GetObject'],
    paths:{prefixPaths:[],objectPaths:paths},iat:now,exp:now+1800}
  const input=pack({alg:'HS256',typ:'JWT'})+'.'+pack(claims)
  const key=await crypto.subtle.importKey('raw',enc(env.PARENT_SECRET),{name:'HMAC',hash:'SHA-256'},false,['sign'])
  const jwt=input+'.'+encode(await crypto.subtle.sign('HMAC',key,enc(input)))
  const digest=new Uint8Array(await crypto.subtle.digest('SHA-256',enc(jwt)))
  return {account,AWS_ACCESS_KEY_ID:env.PARENT_ID,
    AWS_SECRET_ACCESS_KEY:Array.from(digest,x=>x.toString(16).padStart(2,'0')).join(''),
    AWS_SESSION_TOKEN:btoa('jwt/'+jwt)}
}

export function sessionRoute(request, origin) {
  // The Python client appends '?' even when the query is empty.
  return request.method==='POST' && [origin+'/session',origin+'/session?'].includes(request.url)
}

export default {
  async fetch(request,env) {
    let stage='route'
    try {
      requireOK(sessionRoute(request,env.ORIGIN))
      const auth=request.headers.get('Authorization') || ''
      requireOK(auth.startsWith('Bearer ') && auth.length<=16384)
      stage='identity'
      const claims=await verify(auth.slice(7))
      const now=Math.floor(Date.now()/1000)
      stage='policy'
      const {run,paths}=authorize(claims,env,now)
      stage='reservation'
      await reserve(env.CLAIMS,run)
      stage='session'
      return Response.json(await issue(env,paths,now,true),{headers:{'Cache-Control':'no-store'}})
    } catch {
      return new Response('Denied',{status:403,headers:{'Cache-Control':'no-store','X-WA-Stage':stage}})
    }
  }
}
