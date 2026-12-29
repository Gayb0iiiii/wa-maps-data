import {test} from 'node:test'
import assert from 'node:assert/strict'
import {generateKeyPairSync,createHash,verify} from 'node:crypto'
import worker,{approve} from './signing-approval.mjs'

function fixture() {
  const record={baseline:'b'.repeat(64),candidate:'c'.repeat(64),commit:'a'.repeat(40),
    expires:1800,initial_until:3000,pin:'e'.repeat(64),purpose:'wa-seal-v1',sequence:1}
  const body=JSON.stringify(record)
  const digest=createHash('sha256').update(body).digest('hex')
  const origin='https://approve.fixture.workers.dev'
  const repo='Gayb0iiiii/wa-maps-data'
  const claims={iss:'https://token.actions.githubusercontent.com',aud:origin+'/approve/'+digest,
    repository:repo,repository_id:'1495134299',actor_id:'39578825',repository_owner_id:'39578825',repository_owner:'Gayb0iiiii',repository_visibility:'public',
    environment:'wa-approve',ref:'refs/heads/main',ref_type:'branch',event_name:'workflow_dispatch',
    workflow_ref:repo+'/.github/workflows/wa-publisher.yml@refs/heads/main',workflow_sha:record.commit,
    sha:record.commit,runner_environment:'github-hosted',iat:999,nbf:990,exp:1300,run_id:'100',run_attempt:'1'}
  const {privateKey,publicKey}=generateKeyPairSync('ed25519')
  let stored
  const env={APPROVED_SHA:record.commit,APPROVED_SEQUENCE:'1',APPROVED_RUN:'100-1',ORIGIN:origin,
    APPROVED_RECORD:body,APPROVAL_PKCS8:privateKey.export({type:'pkcs8',format:'der'}).toString('base64'),
    CLAIMS:{prepare:()=>({bind:(...args)=>({
      run:()=>{const changes=stored?0:1; stored??=args[3]; return {success:true,meta:{changes}}},
      first:()=>({envelope:stored})})})}}
  return {claims,env,publicKey,body}
}
test('sign only exact canonical approval and deny reuse',async()=>{
  const {env,claims,publicKey,body}=fixture()
  const grant=await approve(claims,env,1000)
  assert.ok(verify(null,Buffer.from(body),publicKey,Buffer.from(grant.signature,'base64')))
  await assert.rejects(approve(claims,env,1000))
})
test('reject wrong run, environment, audience, timestamp, sequence or failed readback',async()=>{
  const {env,claims}=fixture()
  for(const diff of [{run_id:'123'},{environment:'wa-build'},{aud:env.ORIGIN},{exp:990},{ref:'refs/heads/dev'}])
    await assert.rejects(approve({...claims,...diff},env,1000))
  await assert.rejects(approve(claims,{...env,APPROVED_SEQUENCE:'2'},1000))
  await assert.rejects(approve(claims,env,1800))
  const bad={prepare:()=>({bind:()=>({run:()=>({success:true,meta:{changes:1}}),first:()=>({envelope:'wrong'})})})}
  await assert.rejects(approve(claims,{...env,CLAIMS:bad},1000))
})
test('closed route emits no input or secrets',async()=>{
  const {env}=fixture()
  const response=await worker.fetch(new Request(env.ORIGIN+'/approve?other'),env)
  assert.equal(response.status,403)
  assert.equal(await response.text(),'Denied')
})
test('an exact approval record cannot authorize a different operator or a rerun',async()=>{
  for(const diff of [{actor_id:undefined},{actor_id:'1'},{repository_owner_id:'2'},{run_attempt:'2'}]) {
    const {claims,env}=fixture()
    await assert.rejects(approve({...claims,...diff},{...env,APPROVED_RUN:'100-'+(diff.run_attempt||'1')},1000))
  }
})
