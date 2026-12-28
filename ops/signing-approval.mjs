// Separate, inactive Worker. No map signing key, storage permissions or release token.
import {checkContext, verify} from './rehearsal-issuer.mjs'

function check(ok) { if (!ok) throw Error('denied') }
const hex = bytes => Array.from(new Uint8Array(bytes),b=>b.toString(16).padStart(2,'0')).join('')
const utf8 = text => new TextEncoder().encode(text)

export async function approve(c,env,now) {
  // All fields come from independently protected configuration, never the caller.
  const a = JSON.parse(env.APPROVED_RECORD)
  const fields = ['baseline','candidate','commit','expires','initial_until','pin','purpose','sequence']
  check(JSON.stringify(Object.keys(a).sort())===JSON.stringify(fields))
  check(a.purpose==='wa-seal-v1' && a.commit===env.APPROVED_SHA &&
    [a.baseline,a.candidate,a.pin].every(s=>typeof s==='string' && /^[a-f0-9]{64}$/.test(s)) &&
    Number.isSafeInteger(a.sequence) && a.sequence>0 && String(a.sequence)===env.APPROVED_SEQUENCE &&
    Number.isSafeInteger(a.expires) && now<a.expires && a.expires<=now+86400 &&
    (a.sequence===1 ? Number.isSafeInteger(a.initial_until) && a.initial_until>a.expires+180 &&
      a.initial_until<=now+604800 : a.initial_until===null))
  const body = JSON.stringify(a,fields)
  const digest = hex(await crypto.subtle.digest('SHA-256',utf8(body)))
  check(/^https:\/\/[a-z0-9-]+\.[a-z0-9-]+\.workers\.dev$/.test(env.ORIGIN))
  const run=checkContext(c,{APPROVED_SHA:env.APPROVED_SHA,ORIGIN:env.ORIGIN+'/approve/'+digest},
    now,'wa-publisher.yml','wa-approve')
  check(run===env.APPROVED_RUN)
  const key=await crypto.subtle.importKey('pkcs8',Uint8Array.from(atob(env.APPROVAL_PKCS8),x=>x.charCodeAt(0)),
    {name:'Ed25519'},false,['sign'])
  const signature=await crypto.subtle.sign('Ed25519',key,utf8(body))
  const envelope={signed:JSON.parse(body),signature:btoa(String.fromCharCode(...new Uint8Array(signature)))}
  // Unique sequence prevents a conflicting authorization even across runs.
  const result=await env.CLAIMS.prepare('INSERT INTO approvals (sequence,digest,run,envelope) VALUES (?,?,?,?) ON CONFLICT(sequence) DO NOTHING')
    .bind(a.sequence,digest,run,JSON.stringify(envelope)).run()
  check(result.success && result.meta.changes===1)
  const stored=await env.CLAIMS.prepare('SELECT envelope FROM approvals WHERE sequence=?')
    .bind(a.sequence).first()
  check(stored?.envelope===JSON.stringify(envelope))
  return envelope
}

export default {
  async fetch(request,env) {
    const headers={'Cache-Control':'no-store'}
    try {
      check(request.method==='POST' && request.url===env.ORIGIN+'/approve')
      const auth=request.headers.get('Authorization')||''
      check(auth.startsWith('Bearer ') && auth.length<=16384)
      const c=await verify(auth.slice(7))
      await approve(c,env,Math.floor(Date.now()/1000))
      return Response.json({approved:true},{headers})
    } catch {
      return new Response('Denied',{status:403,headers})
    }
  }
}
