import {test} from 'node:test'
import assert from 'node:assert/strict'
import {generateKeyPairSync,createHash,sign} from 'node:crypto'
import {readFileSync} from 'node:fs'
import {verifyChannel} from './web-channel.mjs'

const source=readFileSync(new URL('./web-channel.mjs',import.meta.url),'utf8')
const pin=readFileSync(new URL('../publisher.pub.hex',import.meta.url),'utf8').trim()
assert.equal(createHash('sha256').update(Buffer.from(pin,'hex')).digest('hex'),
  '0356a006dfa6026f777fa23c87bb0b6f605b66c80cf8d33d604cd5447d0d5e22')
assert.ok(source.includes(pin))
// Only the test copy uses a disposable key. Production has no key override.
const {privateKey,publicKey}=generateKeyPairSync('ed25519')
const temp=Buffer.from(publicKey.export({format:'jwk'}).x,'base64url').toString('hex')
const fixture=await import('data:text/javascript;base64,'+Buffer.from(source.replace(pin,temp)).toString('base64'))
const floor={sequence:1,digest:'0'.repeat(64)}
function channel(diff={}) {
  const signed={manifest_sha256:'a'.repeat(64),manifest_size:42,
    manifest_url:'https://github.com/Gayb0iiiii/wa-maps-data/releases/download/wa-2/manifest.json',
    osm:'2026-12-27',schema:'wa-regions-v1',sequence:2,sources:{osm:'test'},valhalla:'3.9.3',...diff}
  const signature=sign(null,Buffer.from(JSON.stringify(signed)),privateKey).toString('base64')
  return Buffer.from(JSON.stringify({signature,signed}))
}
test('signed metadata accepts advancement and identical replay only',async()=>{
  const state=await fixture.verifyChannel(channel(),floor)
  assert.equal(state.sequence,2)
  assert.deepEqual(await fixture.verifyChannel(channel(),state),state)
  for(const invalid of [undefined,{...state,sequence:3},{...state,digest:floor.digest}])
    await assert.rejects(fixture.verifyChannel(channel(),invalid))
})
test('foreign key, tampering, duplicate fields and oversized input fail closed',async()=>{
  await assert.rejects(verifyChannel(channel(),floor))
  for(const data of [channel().toString().replace('2026','2025'),
    channel().toString().replace('"sequence":2','"sequence":1,"sequence":2'),Buffer.alloc(65537)])
    await assert.rejects(fixture.verifyChannel(Buffer.from(data),floor))
})
test('even valid signatures cannot change origin, date validity, size or compatibility',async()=>{
  for(const diff of [{manifest_url:'https://example.org/'},{osm:'2026-02-30'},
    {manifest_size:8388609},{valhalla:'4.0.0'},{schema:'other'}])
    await assert.rejects(fixture.verifyChannel(channel(diff),floor))
})
test('authenticated track archive descriptor is optional, bounded and read-only',async()=>{
  const archive={sha256:'d'.repeat(64),size:29680691}
  const signed=(a,stale=false)=>channel({sources:{tracks:{archive:a,stale}}})
  assert.equal((await fixture.verifyChannel(channel(),floor)).atlas,undefined)
  const state=await fixture.verifyChannel(signed(archive,true),floor)
  assert.deepEqual(state.atlas,{...archive,stale:true})
  assert.ok(Object.isFrozen(state.atlas))
  for(const a of [null,{}, {...archive,sha256:'bad'}, {...archive,size:0}, {...archive,size:48000001}])
    await assert.rejects(fixture.verifyChannel(signed(a),floor))
  await assert.rejects(fixture.verifyChannel(signed(archive,'false'),floor))
})
