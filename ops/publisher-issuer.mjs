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

export async function claim(c,env,now,url) {
  const scope=grant(c,env,now,url)
  await reserve(env.CLAIMS,'jwt:'+c.jti)
  if (scope.write) await reserve(env.CLAIMS,scope.kind+':'+scope.run)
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
