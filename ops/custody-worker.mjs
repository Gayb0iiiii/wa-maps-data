import {DurableObject,WorkflowEntrypoint} from 'cloudflare:workers'
import {checkMap} from './key-check.mjs'
import {signApproved} from './custody.mjs'

// No caller-supplied SQL, origin, callback or signing material.
export class MapCustody extends DurableObject {
  async readiness(keyed=false) {
    if(this.env.MODE!=='disabled'||(!keyed&&this.env.MAP_PKCS8)) throw Error('unexpected state')
    const tables=await this.env.LEDGER.prepare(
      "SELECT count(*) AS n FROM sqlite_schema WHERE type='table' AND name IN ('intents','sealed','message_parts')"
    ).first()
    if(tables.n!==3) throw Error('incomplete schema')
    const result=await this.seal('manifest',null)
    if(result.status!=='disabled') throw Error('unexpected signing response')
    if(keyed)return {status:'disabled',tables:tables.n,...await checkMap(this.env)}
    return {status:'disabled',tables:tables.n,keyConfigured:false}
  }

  async seal(kind,envelope) {
    if(this.env.MODE!=='commissioned') return {status:'disabled'}
    try {
      const n=envelope.signed.sequence
      if(!['manifest','channel','initial'].includes(kind)||String(n)!==this.env.SEQUENCE)throw Error()
      const db=this.env.LEDGER
      const intent=await db.prepare('SELECT bytes FROM intents WHERE sequence=? AND kind=?').bind(n,kind).first()
      if(!Number.isSafeInteger(intent?.bytes)||intent.bytes<=0||intent.bytes>8388608)throw Error()
      const data=new Uint8Array(intent.bytes)
      for(let i=0;i*524288<data.length;i++) {
        const p=await db.prepare('SELECT body FROM message_parts WHERE sequence=? AND kind=? AND part=?')
          .bind(n,kind,i).first()
        const block=atob(p.body)
        if(block.length!==Math.min(524288,data.length-i*524288))throw Error()
        for(let j=0;j<block.length;j++)data[i*524288+j]=block.charCodeAt(j)
      }
      const signature=await signApproved(this.env,kind,data.buffer,envelope)
      return {status:'signed',signature}
    } catch {
      throw Error('Signing refused')
    }
  }
}

// Account-only Workflow. Never expose this operation from fetch().
export class SealRequest extends WorkflowEntrypoint {
  async run(event,step) {
    return step.do('request',{retries:{limit:0,delay:'1 second'}},async()=>{
      const signer=this.env.CUSTODY.get(this.env.CUSTODY.idFromName('wa-regions-v1'))
      const {kind,envelope}=event.payload
      if(kind==='key-check')return await signer.readiness(true)
      if(kind==='status')return await signer.readiness()
      if(this.env.MODE!=='commissioned') throw Error('not enabled')
      return await signer.seal(kind,envelope)
    })
  }
}

export default {
  fetch() { return new Response(null,{status:404,headers:{'Cache-Control':'no-store'}}) }
}
