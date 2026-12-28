// Public recovery pins only. No caller-controlled signing input or signature output.
export const pins=Object.freeze({
  map:'xH0j6l3STH0KhcjXQtdZ2CyV+7A7rd6O4ddNBDZiwPA=',
  approval:'AfXL7rucJodvvhPNiowVpXJWy5Kukb1sRgD8xFXjvu4='
})
const ed={name:'Ed25519'}
const decode=s=>Uint8Array.from(atob(s),c=>c.charCodeAt(0))

async function prove(role,secret) {
  try {
    const key=await crypto.subtle.importKey('pkcs8',decode(secret),ed,false,['sign'])
    const expected=await crypto.subtle.importKey('raw',decode(pins[role]),ed,false,['verify'])
    const challenge=new TextEncoder().encode('WA-MAPS-LOCAL-KEY-CHECK-v1/'+role)
    const proof=await crypto.subtle.sign(ed,key,challenge)
    if(await crypto.subtle.verify(ed,expected,proof,challenge))return {role,matched:true}
  } catch {}
  throw Error('key check failed')
}

export async function checkMap(env) {
  if(env.MODE!=='disabled'||env.MAP_PUBLIC!==pins.map||env.AUTHORITY_PUBLIC!==pins.approval||
     env.APPROVAL_PKCS8!==undefined)throw Error('unsafe custody configuration')
  return prove('map',env.MAP_PKCS8)
}

export async function checkApproval(env) {
  if(env.APPROVED_RECORD!==undefined||env.ORIGIN!==undefined||env.MAP_PKCS8!==undefined)
    throw Error('unsafe approval configuration')
  return prove('approval',env.APPROVAL_PKCS8)
}
