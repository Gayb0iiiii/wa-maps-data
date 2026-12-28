import {test} from 'node:test'
import assert from 'node:assert/strict'
import {readFileSync} from 'node:fs'
test('all six publisher jobs require a fresh owner dispatch and exact commission',()=>{
  const source=readFileSync(new URL('../.github/workflows/wa-publisher.yml',import.meta.url),'utf8')
  assert.deepEqual(source.split('on:\n')[1].split('permissions:')[0].match(/^  [\w-]+:/gm),['  workflow_dispatch:'])
  const jobs=source.split('\njobs:\n')[1].split(/^  \w+:$/m).slice(1)
  assert.equal(jobs.length,6)
  for (const job of jobs) {
    const gate=job.split('    if: >-\n')[1].split('}}')[0]
    for(const clause of ["github.actor_id == '39578825'", "github.repository_owner_id == '39578825'",
      "github.repository_id == '1495134299'", "github.run_attempt == '1'", "github.ref == 'refs/heads/main'",
      "github.event_name == 'workflow_dispatch'", "github.ref_protected", "vars.WA_COMMISSION_SHA == github.sha",
      "vars.WA_COMMISSION_OPERATION == inputs.operation", "vars.WA_COMMISSION_SEQUENCE == inputs.sequence"])
      assert.ok(gate.includes(clause+' &&'),clause)
  }
})
