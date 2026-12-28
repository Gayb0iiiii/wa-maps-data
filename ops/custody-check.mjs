// Isolated synthetic namespace, no production bindings. No caller inputs are signed.
import {DurableObject,WorkflowEntrypoint} from 'cloudflare:workers'
import {signApproved} from './custody.mjs'
const bytes=s=>new TextEncoder().encode(s)
const b64=b=>btoa(String.fromCharCode(...new Uint8Array(b)))
const hash=async data=>Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',data)),
  b=>b.toString(16).padStart(2,'0')).join('')
const ed={name:'Ed25519'}
const check=ok=>{if(!ok)throw Error('synthetic check failed')}

export class SyntheticSigner extends DurableObject {
  async exercise() {
    let stage='sqlite'
    try {
    const sql=this.ctx.storage.sql
    sql.exec('CREATE TABLE IF NOT EXISTS intents(sequence INTEGER,kind TEXT,approval TEXT,digest TEXT,bytes INTEGER,PRIMARY KEY(sequence,kind))')
    sql.exec('CREATE TABLE IF NOT EXISTS sealed(sequence INTEGER,kind TEXT,approval TEXT,digest TEXT,signature TEXT,PRIMARY KEY(sequence,kind))')
    const LEDGER={prepare:s=>({bind:(...args)=>({first:()=>sql.exec(s,...args).toArray()[0],
      run:()=>{sql.exec(s,...args);return {success:true}}})})}
    stage='authority'
    const authority=await crypto.subtle.generateKey(ed,false,['sign','verify'])
    stage='map'
    const map=await crypto.subtle.generateKey(ed,true,['sign','verify'])
    stage='pin'
    const pin=await crypto.subtle.exportKey('raw',map.publicKey)
    const now=Math.floor(Date.now()/1000)
    const a={baseline:'b'.repeat(64),candidate:'c'.repeat(64),commit:'a'.repeat(40),expires:now+600,
      initial_until:now+3600,pin:await hash(pin),purpose:'wa-seal-v1',sequence:1}
    const body=bytes(JSON.stringify(a))
    stage='approval'
    const envelope={signed:a,signature:b64(await crypto.subtle.sign(ed,authority.privateKey,body))}
    stage='import'
    const env={MODE:'commissioned',APPROVAL_SHA256:await hash(body),SOURCE_SHA:a.commit,SEQUENCE:'1',
      MAP_PUBLIC:b64(pin),AUTHORITY_PUBLIC:b64(await crypto.subtle.exportKey('raw',authority.publicKey)),
      MAP_PKCS8:b64(await crypto.subtle.exportKey('pkcs8',map.privateKey)),LEDGER}
    const result={}
    const deny=async f=>{let caught=false;try{await f()}catch{caught=true}check(caught)}
    for(const [kind,len] of [['manifest',8388608-114],['channel',2048],['initial',4096]]){
      stage=kind+'-start'
    const data=new Uint8Array(len)
      data.set(bytes('wa-synthetic-'+kind))
      const call=()=>signApproved(env,kind,data.buffer,envelope)
      await deny(call)
      sql.exec('INSERT INTO intents VALUES(?,?,?,?,?)',1,kind,env.APPROVAL_SHA256,await hash(data),len)
      data[0]^=1
      await deny(call)
      data[0]^=1
      stage=kind+'-sign'
    const sig=await call()
      stage=kind+'-retry'
    check(sig===await call())
      check(await crypto.subtle.verify(ed,map.publicKey,Uint8Array.from(atob(sig),c=>c.charCodeAt(0)),data))
      result[kind]=len
    }
    stage='count'
    check(sql.exec('SELECT count(*) AS n FROM sealed').one().n===3)
    stage='cleanup'
    await this.ctx.storage.deleteAll()
    return {...result,verified:3,rejected:6}
    } catch { return {failed:stage} }
  }
}

export class CustodyCheck extends WorkflowEntrypoint {
  async run(event,step) {
    return step.do('synthetic-only',{retries:{limit:0,delay:'1 second'}},async()=>{
      const obj=this.env.TEST.get(this.env.TEST.newUniqueId())
      const r=await obj.exercise()
      if(r.failed) throw Error('stopped at '+r.failed)
      return r
    })
  }
}

export default {fetch(){return new Response(null,{status:404})}}
