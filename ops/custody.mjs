// Private signing boundary. No HTTP route, credential export, R2, GitHub or outbound fetch.
const bytes = text => new TextEncoder().encode(text)
const b64 = raw => btoa(String.fromCharCode(...new Uint8Array(raw)))
const decode = s => Uint8Array.from(atob(s), x=>x.charCodeAt(0))
const hex = a => Array.from(new Uint8Array(a), x=>x.toString(16).padStart(2,'0')).join('')
const hash = async a => hex(await crypto.subtle.digest('SHA-256',a))
const ed = {name:'Ed25519'}
const valid = ok => { if(!ok) throw Error('refused') }
const fingerprint = x => typeof x==='string' && /^[a-f0-9]{64}$/.test(x)
const publicKey = raw => crypto.subtle.importKey('raw',raw,ed,false,['verify'])
const caps = new Map([['manifest',8388608-114],['channel',65536-114],['initial',131072-114]])
const fields = ['baseline','candidate','commit','expires','initial_until','pin','purpose','sequence']

export async function signApproved(env,kind,payload,envelope,clock=()=>Math.floor(Date.now()/1000)) {
  valid(env.MODE==='commissioned' && caps.has(kind) && payload instanceof ArrayBuffer &&
        payload.byteLength>0 && payload.byteLength<=caps.get(kind))
  const a=envelope.signed
  valid(JSON.stringify(Object.keys(a).sort())===JSON.stringify(fields) &&
        a.purpose==='wa-seal-v1' && Number.isSafeInteger(a.sequence) && a.sequence>0 &&
        String(a.sequence)===env.SEQUENCE && a.commit===env.SOURCE_SHA &&
        typeof a.commit==='string' && /^[a-f0-9]{40}$/.test(a.commit) &&
        [a.candidate,a.baseline,a.pin].every(fingerprint) &&
        Number.isSafeInteger(a.expires) && a.expires>clock() && a.expires<=clock()+86400 &&
        (a.sequence===1 ? Number.isSafeInteger(a.initial_until) && a.initial_until>a.expires+180 &&
          a.initial_until<=clock()+604800 : a.initial_until===null && kind!=='initial'))
  const raw=bytes(JSON.stringify(a,fields))
  const approval=await hash(raw)
  valid(approval===env.APPROVAL_SHA256 && env.AUTHORITY_PUBLIC!==env.MAP_PUBLIC)
  const verifier=await publicKey(decode(env.AUTHORITY_PUBLIC))
  valid(await crypto.subtle.verify(ed,verifier,decode(envelope.signature),raw))
  const pin=decode(env.MAP_PUBLIC)
  valid(pin.length===32 && await hash(pin)===a.pin)
  const key=await publicKey(pin)
  const n=a.sequence
  // Intent hashes come from an independent review, never from the signing request.
  const intent=await env.LEDGER.prepare(
    'SELECT approval,digest,bytes FROM intents WHERE sequence=? AND kind=?').bind(n,kind).first()
  valid(intent?.approval===approval && intent.bytes===payload.byteLength && fingerprint(intent.digest))
  const data=payload.slice(0)
  valid(await hash(data)===intent.digest)
  const lookup=k=>env.LEDGER.prepare(
    'SELECT approval,digest,signature FROM sealed WHERE sequence=? AND kind=?').bind(n,k).first()
  if(kind!=='manifest') {
    const prior=await lookup(kind==='channel'?'manifest':'channel')
    valid(prior?.approval===approval)
  }
  let row=await lookup(kind)
  if(!row) {
    const privateKey=await crypto.subtle.importKey('pkcs8',decode(env.MAP_PKCS8),ed,false,['sign'])
    valid(a.expires>clock())
    const sig=await crypto.subtle.sign(ed,privateKey,data)
    valid(await crypto.subtle.verify(ed,key,sig,data) && a.expires>clock())
    const result=await env.LEDGER.prepare(
      'INSERT INTO sealed(sequence,kind,approval,digest,signature) VALUES(?,?,?,?,?) ON CONFLICT(sequence,kind) DO NOTHING'
    ).bind(n,kind,approval,intent.digest,b64(sig)).run()
    valid(result.success)
    row=await lookup(kind)
  }
  valid(row?.approval===approval && row.digest===intent.digest &&
        await crypto.subtle.verify(ed,key,decode(row.signature),data) && a.expires>clock())
  return row.signature
}
