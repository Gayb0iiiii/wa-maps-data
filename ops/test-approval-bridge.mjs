// Test fixture only. No network, external tokens or permanent keys.
import {readFileSync} from 'node:fs'
import {createHash} from 'node:crypto'
import {approve} from './signing-approval.mjs'
const {record,key}=JSON.parse(readFileSync(0,'utf8'))
const now=Math.floor(Date.now()/1000)
const origin='https://fixture.example.workers.dev'
const repo='Gayb0iiiii/wa-maps-data'
const digest=createHash('sha256').update(JSON.stringify(record)).digest('hex')
const c={iss:'https://token.actions.githubusercontent.com',aud:origin+'/approve/'+digest,
  repository:repo,repository_id:'1495134299',actor_id:'39578825',repository_owner_id:'39578825',repository_owner:'Gayb0iiiii',repository_visibility:'public',
  environment:'wa-approve',ref:'refs/heads/main',ref_type:'branch',event_name:'workflow_dispatch',
  workflow_ref:repo+'/.github/workflows/wa-publisher.yml@refs/heads/main',workflow_sha:record.commit,
  sha:record.commit,runner_environment:'github-hosted',iat:now,nbf:now,exp:now+300,run_id:'123',run_attempt:'1'}
let stored
const env={APPROVED_SHA:record.commit,APPROVED_SEQUENCE:'1',APPROVED_RUN:'123-1',ORIGIN:origin,
  APPROVED_RECORD:JSON.stringify(record),APPROVAL_PKCS8:key,
  CLAIMS:{prepare:()=>({bind:(...args)=>({run:()=>{stored=args[3];return {success:true,meta:{changes:1}}},first:()=>({envelope:stored})})})}}
process.stdout.write(JSON.stringify(await approve(c,env,now)))
