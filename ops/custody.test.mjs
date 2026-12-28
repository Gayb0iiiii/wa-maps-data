import {test} from 'node:test'
import assert from 'node:assert/strict'
import {createHash,generateKeyPairSync,sign,verify} from 'node:crypto'
import {signApproved} from './custody.mjs'

const hash=data=>createHash('sha256').update(data).digest('hex')
const raw=k=>k.publicKey.export({type:'spki',format:'der'}).subarray(-32)
const message=s=>new TextEncoder().encode(s).buffer

function fixture() {
  const map=generateKeyPairSync('ed25519'),authority=generateKeyPairSync('ed25519')
  const a={baseline:'b'.repeat(64),candidate:'c'.repeat(64),commit:'a'.repeat(40),expires:2000,
    initial_until:4000,pin:hash(raw(map)),purpose:'wa-seal-v1',sequence:1}
  const body=JSON.stringify(a)
  const envelope={signed:a,signature:sign(null,Buffer.from(body),authority.privateKey).toString('base64')}
  const env={MODE:'commissioned',APPROVAL_SHA256:hash(body),SOURCE_SHA:a.commit,SEQUENCE:'1',
    MAP_PUBLIC:raw(map).toString('base64'),AUTHORITY_PUBLIC:raw(authority).toString('base64'),
    MAP_PKCS8:map.privateKey.export({format:'der',type:'pkcs8'}).toString('base64')}
  const sealed=new Map(),intents=new Map()
  env.LEDGER={prepare:sql=>({bind:(n,k,approval,digest,signature)=>({
    first:()=>sql.includes('FROM intents')?intents.get(k):sealed.get(k),
    run:()=>{if(!sealed.has(k)) sealed.set(k,{approval,digest,signature});return {success:true}}
  })})}
  for(const kind of ['manifest','channel','initial']){
    const m=message(kind)
    intents.set(kind,{approval:hash(body),digest:hash(Buffer.from(m)),bytes:m.byteLength})
  }
  const call=(k,now=1000)=>signApproved(env,k,message(k),envelope,()=>now)
  return {map,env,sealed,call,intents,envelope}
}

test('approved sequence returns only independently verified Ed25519 signatures',async()=>{
  const {map,sealed,call}=fixture()
  await assert.rejects(call('channel'))
  await assert.rejects(call('initial'))
  for(const kind of ['manifest','channel','initial']){
    const sig=await call(kind)
    assert.ok(verify(null,Buffer.from(kind),map.publicKey,Buffer.from(sig,'base64')))
    assert.equal(await call(kind),sig)
  }
  assert.equal(sealed.size,3)
  sealed.get('manifest').signature=sealed.get('initial').signature
  await assert.rejects(call('manifest'))
})

test('inactive, expired, unpinned, changed and unapproved requests cannot sign',async()=>{
  const {env,call,sealed,intents,envelope}=fixture()
  for(const k of ['MODE','APPROVAL_SHA256','SOURCE_SHA','SEQUENCE','AUTHORITY_PUBLIC','MAP_PUBLIC','MAP_PKCS8']){
    const value=env[k]; delete env[k]
    await assert.rejects(call('manifest'))
    env[k]=value
  }
  await assert.rejects(call('manifest',2000))
  await assert.rejects(call('anything'))
  await assert.rejects(signApproved(env,'manifest',message('tampered'),envelope,()=>1000))
  const pin=intents.get('manifest')
  intents.delete('manifest')
  await assert.rejects(call('manifest'))
  intents.set('manifest',pin)
  envelope.signature='invalid'
  await assert.rejects(call('manifest'))
  assert.equal(sealed.size,0)
})
