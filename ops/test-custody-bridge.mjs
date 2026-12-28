// Offline fixture. Inputs are generated in memory by test_detached.py only.
import {readFileSync} from 'node:fs'
import {signApproved} from './custody.mjs'
const {env,envelope,messages,intents}=JSON.parse(readFileSync(0,'utf8'))
const stored=new Map()
env.LEDGER={prepare:sql=>({bind:(n,k,approval,digest,signature)=>({
  first:()=>sql.includes('FROM intents')?intents[k]:stored.get(k),
  run:()=>{stored.set(k,{approval,digest,signature});return {success:true}}
})})}
let signature
for(const [k,v] of messages) {
  const data=Uint8Array.from(Buffer.from(v,'base64'))
  signature=await signApproved(env,k,data.buffer,envelope)
}
process.stdout.write(signature)
