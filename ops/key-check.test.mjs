import {test} from 'node:test'
import assert from 'node:assert/strict'
import {readFileSync} from 'node:fs'
import {generateKeyPairSync,createHash} from 'node:crypto'
import {pins,checkMap,checkApproval} from './key-check.mjs'

function fixture() {
  const {publicKey,privateKey}=generateKeyPairSync('ed25519')
  return {pub:publicKey.export({type:'spki',format:'der'}).subarray(-32).toString('base64'),
    secret:privateKey.export({type:'pkcs8',format:'der'}).toString('base64')}
}
const map=fixture(),approval=fixture()
const source=readFileSync(new URL('./key-check.mjs',import.meta.url),'utf8')
const synthetic=await import('data:text/javascript;base64,'+Buffer.from(
  source.replace(pins.map,map.pub).replace(pins.approval,approval.pub)).toString('base64'))
const m={MODE:'disabled',MAP_PUBLIC:map.pub,AUTHORITY_PUBLIC:approval.pub,MAP_PKCS8:map.secret}
const a={APPROVAL_PKCS8:approval.secret}

test('public recovery fingerprints and client pin',()=>{
  const hash=k=>createHash('sha256').update(Buffer.from(k,'base64')).digest('hex')
  assert.equal(hash(pins.map),'0356a006dfa6026f777fa23c87bb0b6f605b66c80cf8d33d604cd5447d0d5e22')
  assert.equal(hash(pins.approval),'a3c56bfa57690cf9a2d837e5a43d32b46dc6b4637ba3f2fa9a8e7419cb00e7f8')
  assert.equal(Buffer.from(pins.map,'base64').toString('hex'),
    readFileSync(new URL('../publisher.pub.hex',import.meta.url),'utf8').trim())
})
test('synthetic proofs return only fixed status',async()=>{
  assert.deepEqual(await synthetic.checkMap(m),{role:'map',matched:true})
  assert.deepEqual(await synthetic.checkApproval(a),{role:'approval',matched:true})
})
test('wrong, absent or swapped secrets fail closed',async()=>{
  await assert.rejects(checkMap({...m,MAP_PUBLIC:pins.map,AUTHORITY_PUBLIC:pins.approval}))
  await assert.rejects(checkApproval(a))
  for(const secret of [undefined,'bad',approval.secret])
    await assert.rejects(synthetic.checkMap({...m,MAP_PKCS8:secret}))
  await assert.rejects(synthetic.checkApproval({APPROVAL_PKCS8:map.secret}))
})
test('reject mixed roles, wrong authority or enabled services',async()=>{
  for(const extra of [a,{MODE:'commissioned'},{AUTHORITY_PUBLIC:map.pub}])
    await assert.rejects(synthetic.checkMap({...m,...extra}))
  for(const extra of [m,{ORIGIN:'https://example.invalid'},{APPROVED_RECORD:'{}'}])
    await assert.rejects(synthetic.checkApproval({...a,...extra}))
})

test('private workflow entry points keep keyless and keyed checks separate',async()=>{
  const load=async file=>{
    const code=readFileSync(new URL(file,import.meta.url),'utf8')
      .replace(/^import .* from 'cloudflare:workers'$/m,'class WorkflowEntrypoint {} class DurableObject {}')
      .replace(/^import .* from '.\/key-check.mjs'$/m,
        source.replace(pins.map,map.pub).replace(pins.approval,approval.pub))
      .replace(/^import .* from '.\/custody.mjs'$/m,'')
      .replace(/^export \{default\} from '.\/signing-approval.mjs'$/m,'')
    return import('data:text/javascript;base64,'+Buffer.from(code).toString('base64'))
  }
  const {MapCustody,SealRequest}=await load('./custody-worker.mjs')
  const {ApprovalCheck}=await load('./approval-worker.mjs')
  const signer=new MapCustody(),request=new SealRequest(),authority=new ApprovalCheck()
  const step={do:async(name,opts,fn)=>fn()}
  const call=(target,kind)=>target.run({payload:{kind,envelope:'ignored'}},step)
  signer.env={...m,LEDGER:{prepare:()=>({first:async()=>({n:3})})}}
  request.env={MODE:'disabled',CUSTODY:{idFromName:x=>x,get:()=>signer}}
  authority.env=a
  await assert.rejects(call(request,'status'))
  await assert.rejects(call(request,'manifest'))
  await assert.rejects(call(authority,'manifest'))
  assert.deepEqual(await call(request,'key-check'),{status:'disabled',tables:3,role:'map',matched:true})
  assert.deepEqual(await call(authority,'key-check'),{role:'approval',matched:true})
  delete signer.env.MAP_PKCS8
  await assert.rejects(call(request,'key-check'))
  assert.equal((await call(request,'status')).keyConfigured,false)
})
