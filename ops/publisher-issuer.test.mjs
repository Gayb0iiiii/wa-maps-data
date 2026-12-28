import {test} from 'node:test'
import assert from 'node:assert/strict'
import {issue} from './rehearsal-issuer.mjs'
const env={APPROVED_SHA:'a'.repeat(40),ORIGIN:'https://fixture.example.workers.dev'}
const repository='Gayb0iiiii/wa-maps-data'
const claims={iss:'https://token.actions.githubusercontent.com',aud:env.ORIGIN,repository,
  repository_id:'1495134299',actor_id:'39578825',repository_owner_id:'39578825',repository_owner:'Gayb0iiiii',repository_visibility:'public',
  environment:'wa-build',ref:'refs/heads/main',ref_type:'branch',
  event_name:'workflow_dispatch',workflow_ref:repository+'/.github/workflows/wa-publisher.yml@refs/heads/main',
  workflow_sha:env.APPROVED_SHA,sha:env.APPROVED_SHA,runner_environment:'github-hosted',
  iat:1000,nbf:990,exp:1300,run_id:'123',run_attempt:'1'}
import {grant,claim,capacity,maximum} from './publisher-issuer.mjs'
const hash='f'.repeat(64)
Object.assign(env,{APPROVED_SEQUENCE:'2',APPROVED_PENDING:hash,APPROVED_PRIOR:hash,APPROVED_RECEIPT:hash})
function args(kind,environment,seq='2',digest=hash) {
  const url=env.ORIGIN+'/session/'+kind+'/'+seq+'/'+digest
  return [{...claims,environment,aud:url,jti:'unique-id'},env,1050,url]
}
test('only exact keys and R2 methods for each role',async()=>{
  for (const [kind,role,paths,write] of [
    ['candidate','wa-build',['builds/'+hash+'.zip'],true],
    ['prior','wa-build',['sequence/1/receipt.json','sequence/1/recovery/receipt.json'],false],
    ['pending','wa-release',['sequence/2/pending.zip','sequence/2/recovery/pending.zip'],false],
    ['receipt','wa-finish',['sequence/2/receipt.json','sequence/2/recovery/receipt.json'],true]
  ]) {
    const g=grant(...args(kind,role))
    assert.deepEqual(g.paths,paths)
    assert.equal(g.write,write)
    const session=await issue({R2_ACCOUNT:'0'.repeat(32),PARENT_ID:'fixture',PARENT_SECRET:'fixture'},g.paths,1050,g.write)
    const token=JSON.parse(Buffer.from(atob(session.AWS_SESSION_TOKEN).split('.')[1],'base64url'))
    assert.deepEqual(token.paths,{prefixPaths:[],objectPaths:paths})
    assert.deepEqual(token.actions,write?['HeadObject','GetObject','PutObject']:['HeadObject','GetObject'])
    assert.equal(token.exp,2850)
  }
})
test('deny cross-role, stale, unpinned and substituted assertions',()=>{
  for (const role of ['wa-build','wa-release','wa-finish','wa-confirm','wa-r2-rehearsal']) {
    for (const kind of ['candidate','prior','pending','receipt','restore']) {
      const allowed={'wa-build':['candidate','prior'],'wa-release':['pending'],
        'wa-finish':['pending','receipt'],'wa-confirm':['pending','receipt']}
      if (allowed[role]?.includes(kind)) grant(...args(kind,role))
      else assert.throws(()=>grant(...args(kind,role)))
    }
  }
  for(const k of Object.keys(args('candidate','wa-build')[0])) {
    const a=args('candidate','wa-build')
    a[0][k]='../wrong'
    assert.throws(()=>grant(...a))
  }
  assert.throws(()=>grant(...args('prior','wa-build','1')))
  assert.throws(()=>grant(...args('pending','wa-release','2','a'.repeat(64))))
  const a=args('receipt','wa-confirm')
  a[0].aud=args('pending','wa-confirm')[3]
  assert.throws(()=>grant(...a))
})
test('single assertion use and single candidate grant per attempt, repeated shard reads',async()=>{
  const seen=new Set()
  const db={prepare:()=>({bind:k=>({first:()=>({candidate:hash,reserved:maximum,total:maximum}),run:()=>({success:true,meta:{changes:seen.has(k)?0:Number(!!seen.add(k))}})})})}
  const a=args('candidate','wa-build')
  a[1]={...env,CLAIMS:db,FREE_BUDGET_BYTES:String(maximum)}
  await claim(...a)
  await assert.rejects(claim(...a))
  a[0].jti='another-id'
  await assert.rejects(claim(...a))
  const b=args('pending','wa-release')
  b[1]=a[1]
  await assert.rejects(claim(...b))
  for(const id of ['read-001','read-002']) {
    b[0].jti=id
    await claim(...b)
  }
})
test('no write session without room for recovery, even after an interrupted grant',async()=>{
  const scope=grant(...args('candidate','wa-build'))
  const row={candidate:hash,reserved:maximum,total:maximum}
  const budget={...env,FREE_BUDGET_BYTES:String(maximum),CLAIMS:{prepare:()=>({
    bind:()=>({first:()=>row,run:()=>({success:true})})})}}
  await capacity(budget,scope)
  for(const value of [undefined,'0','10000000001','1e10',String(maximum-1)])
    await assert.rejects(capacity({...budget,FREE_BUDGET_BYTES:value},scope))
  await assert.rejects(capacity(budget,{kind:'receipt'}))
  await capacity({...budget,APPROVED_CANDIDATE:hash},{kind:'receipt'})
  row.candidate='0'.repeat(64)
  await assert.rejects(capacity(budget,scope))
})
test('production storage rejects non-owner, transfer and re-run before granting access',()=>{
  for (const diff of [{actor_id:undefined},{actor_id:'1'},{repository_owner_id:'2'},{run_attempt:'2'}]) {
    const [c,...rest]=args('candidate','wa-build')
    assert.throws(()=>grant({...c,...diff},...rest))
  }
})
