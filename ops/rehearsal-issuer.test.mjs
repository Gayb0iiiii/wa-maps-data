import {test} from 'node:test'
import assert from 'node:assert/strict'
import {authorize,reserve,verify} from './rehearsal-issuer.mjs'
const env={APPROVED_SHA:'a'.repeat(40),ORIGIN:'https://fixture.invalid'}
const repository='Gayb0iiiii/wa-maps-data'
const claims={iss:'https://token.actions.githubusercontent.com',aud:env.ORIGIN,repository,
  repository_id:'1495134299',repository_owner:'Gayb0iiiii',repository_visibility:'public',
  environment:'wa-r2-rehearsal',ref:'refs/heads/main',ref_type:'branch',
  event_name:'workflow_dispatch',workflow_ref:repository+'/.github/workflows/wa-r2-storage.yml@refs/heads/main',
  workflow_sha:env.APPROVED_SHA,sha:env.APPROVED_SHA,runner_environment:'github-hosted',
  iat:1000,nbf:990,exp:1300,run_id:'123',run_attempt:'1'}
test('five exact scoped paths',()=>{
  const r=authorize(claims,env,1050)
  assert.equal(new Set(r.paths).size,5)
  assert.ok(r.paths.every(p=>p.startsWith('rehearsal/123-1/')))
})
test('reject altered identity, run, context, workflow and time',()=>{
  for (const k of Object.keys(claims)) assert.throws(()=>authorize({...claims,[k]:'../other'},env,1050))
  for (const n of [970,1121,1300]) assert.throws(()=>authorize(claims,env,n))
  assert.throws(()=>authorize({...claims,job_workflow_ref:'other'},env,1050))
})
test('reject unsigned assertion before network',async()=>{
  let contacted=false
  await assert.rejects(verify('eyJhbGciOiJub25lIn0.e30.eA',()=>{contacted=true}))
  assert.equal(contacted,false)
})
test('single use even if a second assertion is minted',async()=>{
  const seen=new Set()
  const db={prepare:()=>({bind:id=>({run:()=>{const changes=seen.has(id)?0:1
    seen.add(id); return {success:true,meta:{changes}}}})})}
  await reserve(db,'123-1')
  await assert.rejects(reserve(db,'123-1'))
})
import worker, {sessionRoute} from './rehearsal-issuer.mjs'
test('accept empty query only, same origin, same method and no auth bypass',async()=>{
  for (const path of ['/session','/session?','/session?x=y','/session??','/session/','/other']) {
    const req=new Request(env.ORIGIN+path,{method:'POST'})
    assert.equal(sessionRoute(req,env.ORIGIN),['/session','/session?'].includes(path))
    assert.equal((await worker.fetch(req,env)).status,403)
    assert.equal(sessionRoute(req,'https://another.invalid'),false)
  }
  assert.equal(sessionRoute(new Request(env.ORIGIN+'/session'),env.ORIGIN),false)
})

test('deny malformed identity without echoing request data',async()=>{
  const req=new Request(env.ORIGIN+'/session',{method:'POST',headers:{authorization:'Bearer sensitive-fixture'}})
  const res=await worker.fetch(req,env)
  assert.equal(res.status,403)
  assert.equal(res.headers.get('X-WA-Stage'),'identity')
  assert.equal(res.headers.get('Cache-Control'),'no-store')
  assert.equal(await res.text(),'Denied')
})
