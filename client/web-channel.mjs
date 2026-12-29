// Browser metadata only. Pin this module independently of the feed.
const pin='c47d23ea5dd24c7d0a85c8d742d759d82c95fbb03badde8ee1d74d043662c0f0'
const bytes=new TextEncoder()
const hex=b=>Array.from(new Uint8Array(b),x=>x.toString(16).padStart(2,'0')).join('')
const requireOK=x=>{if(!x) throw Error('WA channel refused')}
const hash=x=>typeof x==='string' && /^[a-f0-9]{64}$/.test(x)
function canonical(x) {
  if(Array.isArray(x))return '['+x.map(canonical).join(',')+']'
  if(x && typeof x==='object')
    return '{'+Object.keys(x).sort().map(k=>JSON.stringify(k)+':'+canonical(x[k])).join(',')+'}'
  return JSON.stringify(x)
}

// floor is a trusted {sequence, digest} checkpoint, never supplied by the feed.
export async function verifyChannel(input,floor) {
  requireOK(input instanceof Uint8Array && input.length>0 && input.length<=65536)
  const raw=new Uint8Array(input)
  const text=new TextDecoder('utf-8',{fatal:true,ignoreBOM:true}).decode(raw)
  const envelope=JSON.parse(text)
  requireOK(Object.keys(envelope).join(',')==='signature,signed' && canonical(envelope)===text)
  const {signed:c,signature}=envelope
  requireOK(typeof signature==='string' && signature.length===88)
  const sig=Uint8Array.from(atob(signature),x=>x.charCodeAt(0))
  requireOK(sig.length===64 && btoa(String.fromCharCode(...sig))===signature)
  const key=await crypto.subtle.importKey('raw',Uint8Array.from(pin.match(/../g),s=>parseInt(s,16)),
    'Ed25519',false,['verify'])
  requireOK(await crypto.subtle.verify('Ed25519',key,sig,bytes.encode(canonical(c))))
  requireOK(c.schema==='wa-regions-v1' && c.valhalla==='3.9.3' &&
    Number.isSafeInteger(c.sequence) && c.sequence>0 &&
    typeof c.osm==='string' && /^[0-9]{4}-[0-9]{2}-[0-9]{2}$/.test(c.osm) &&
    new Date(c.osm).toISOString().slice(0,10)===c.osm &&
    c.sources && typeof c.sources==='object' && !Array.isArray(c.sources) && Object.keys(c.sources).length &&
    c.manifest_url==='https://github.com/Gayb0iiiii/wa-maps-data/releases/download/wa-'+c.sequence+'/manifest.json' &&
    hash(c.manifest_sha256) && Number.isSafeInteger(c.manifest_size) &&
    c.manifest_size>0 && c.manifest_size<=8388608)
  const digest=hex(await crypto.subtle.digest('SHA-256',raw))
  requireOK(floor && Number.isSafeInteger(floor.sequence) && floor.sequence>0 && hash(floor.digest) &&
    (c.sequence>floor.sequence || (c.sequence===floor.sequence && digest===floor.digest)))
  const result={sequence:c.sequence,digest,osm:c.osm}
  if(Object.hasOwn(c.sources,'tracks')){
    const t=c.sources.tracks,a=t?.archive
    requireOK(hash(a?.sha256) && Number.isSafeInteger(a.size) && a.size>0 && a.size<=48000000 &&
      typeof t.stale==='boolean')
    result.atlas=Object.freeze({sha256:a.sha256,size:a.size,stale:t.stale||c.sources.ga?.stale===true})
  }
  return Object.freeze(result)
}
