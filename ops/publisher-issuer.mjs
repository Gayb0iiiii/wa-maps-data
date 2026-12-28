// Inert. Deploy separately from rehearsal with its own D1 and bucket-limited parent.
import {checkContext,verify,reserve,issue} from './rehearsal-issuer.mjs'

function requireOK(ok) { if (!ok) throw new Error('denied') }

export function grant(c,env,now,url) {
  requireOK(/^https:\/\/[a-z0-9-]+\.[a-z0-9-]+\.workers\.dev$/.test(env.ORIGIN) &&
    url.startsWith(env.ORIGIN+'/session/') && typeof c.jti==='string' &&
    /^[a-zA-Z0-9_-]{8,128}$/.test(c.jti))
  const match=/^\/session\/(candidate|prior|pending|receipt)\/([1-9][0-9]{0,15})\/([a-f0-9]{64})$/.exec(url.slice(env.ORIGIN.length))
  requireOK(match)
  const [,kind,seq,hash]=match
  requireOK(seq===env.APPROVED_SEQUENCE && Number.isSafeInteger(Number(seq)))
  const build=kind==='candidate'||kind==='prior'
  const roles=build ? ['wa-build'] : ['wa-finish','wa-confirm']
  if (kind==='pending') roles.push('wa-release')
  requireOK(roles.includes(c.environment))
  const run=checkContext(c,{APPROVED_SHA:env.APPROVED_SHA,ORIGIN:url},now,'wa-publisher.yml',c.environment)
  if (kind==='candidate') return {run,kind,paths:['builds/'+hash+'.zip'],write:true}
  requireOK(hash===env['APPROVED_'+kind.toUpperCase()])
  const n=kind==='prior' ? Number(seq)-1 : Number(seq)
  requireOK(n>0)
  const leaf=kind==='pending' ? 'pending.zip' : 'receipt.json'
  return {run,kind,paths:['','recovery/'].map(p=>'sequence/'+n+'/'+p+leaf),write:kind==='receipt'}
}

// Reserve one candidate, both pending copies and both receipts in a single
// D1 statement. The protected budget excludes pre-existing and other R2 usage.
// Never release this reservation merely because a run failed or a lock expired.
export const capacitySQL='INSERT INTO capacity(sequence,candidate,reserved) SELECT ?,?,? WHERE (SELECT COALESCE(SUM(reserved),0) FROM capacity)+?<=? ON CONFLICT(sequence) DO NOTHING'
export const maximum=3*768*1024**2+2*4096
export async function capacity(env,scope) {
  const limit=Number(env.FREE_BUDGET_BYTES)
  requireOK(Number.isSafeInteger(limit) && limit>0 && limit<=10000000000 &&
    String(limit)===env.FREE_BUDGET_BYTES)
  const n=Number(env.APPROVED_SEQUENCE)
  const digest=scope.kind==='candidate'?scope.paths[0].slice(7,-4):env.APPROVED_CANDIDATE
  requireOK(typeof digest==='string' && /^[a-f0-9]{64}$/.test(digest))
  if(scope.kind==='candidate') {
    const result=await env.CLAIMS.prepare(capacitySQL).bind(n,digest,maximum,maximum,limit).run()
    requireOK(result.success)
  }
  const row=await env.CLAIMS.prepare('SELECT candidate,reserved,(SELECT SUM(reserved) FROM capacity) AS total FROM capacity WHERE sequence=?').bind(n).first()
  requireOK(row?.candidate===digest && row.reserved===maximum && row.total<=limit)
}

export async function claim(c,env,now,url) {
  const scope=grant(c,env,now,url)
  await reserve(env.CLAIMS,'jwt:'+c.jti)
  if (scope.write) {
    await reserve(env.CLAIMS,scope.kind+':'+scope.run)
    await capacity(env,scope)
  }
  return scope
}

export default {
  async fetch(request,env) {
    const headers={'Cache-Control':'no-store'}
    let stage='route'
    try {
      const auth=request.headers.get('Authorization')||''
      requireOK(request.method==='POST' && auth.startsWith('Bearer ') && auth.length<=16384)
      stage='identity'
      const c=await verify(auth.slice(7))
      const now=Math.floor(Date.now()/1000)
      stage='policy'
      const {paths,write}=await claim(c,env,now,request.url)
      stage='session'
      return Response.json(await issue(env,paths,now,write),{headers})
    } catch {
      return new Response('Denied',{status:403,headers:{...headers,'X-WA-Stage':stage}})
    }
  }
}
