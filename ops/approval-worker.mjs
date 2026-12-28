// Private entry point. Keep the HTTP approval handler unchanged and unconfigured during checks.
import {WorkflowEntrypoint} from 'cloudflare:workers'
import {checkApproval} from './key-check.mjs'
export {default} from './signing-approval.mjs'

export class ApprovalCheck extends WorkflowEntrypoint {
  async run(event,step) {
    if(event.payload?.kind!=='key-check')throw Error('unexpected request')
    return step.do('check',{retries:{limit:0,delay:'1 second'}},()=>checkApproval(this.env))
  }
}
