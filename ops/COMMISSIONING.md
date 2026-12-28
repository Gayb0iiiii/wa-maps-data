# WA hosted publisher review

**Disabled pending independent approval.** This branch contains code for review and offline exercises. It adds no live workflow, role grants, production keys, scheduled triggers or releases. A passing rehearsal does not authorise a sequence. Keep the existing stable channel in place throughout a repair.

## Scope of this rehearsal

The pipe-based signer in this draft is for **disposable, offline tests only**. Do not deploy it, send a key to a controller or give a public build job access to a signer. Cloud commissioning must use [the detached custody design](https://github.com/Gayb0iiiii/wa-maps-data/blob/5a9b41ff6bbbb75af69eef65c1c4b2f37c233a2e/ops/CUSTODY.md). Review that revision separately. A disabled service, a test key in a rehearsal checkout or a completed synthetic request cannot authorise publication.

The verifier must reconstruct the exact manifest, channel and any initial ticket from independently verified inputs. Each signing request must match an approved intent, with separate authority for approval and for signing. Allow only the signature to cross the custody boundary. Verify it against the independently trusted production pin. Keep the cloud control process, storage grants and approval records separate from the public validator. Never reuse a rehearsal pin for production.

## Decisions for the repository owner

1. Confirm **Enable release immutability** under [Settings → General → Releases](https://github.com/Gayb0iiiii/wa-maps-data/settings). The publisher must also obtain a positive authenticated result from the repository's immutable releases endpoint. Check [branch protection](https://github.com/Gayb0iiiii/wa-maps-data/settings/branches) for reviewed changes to main and workflows. Freeze the approved commit throughout each transaction.
2. Review [the permanent public database offer](../DATABASE.md), the redistribution scope and [the starter atlas migration](../FEED.md#daily-operation) independently. Migration approval must identify the precise baseline and target, transfer totals and changed identifiers. Recheck a changed candidate. Client consent remains separate.
3. Designate an approved, isolated **cloud** signing service with private key custody, recovery and an independent signing authority. Review the isolated image and exact source commit. Only the 64 hexadecimal characters of the public verification key belong in `publisher.pub.hex`. Distribute the pinned public key independently. Never send key material through chat, logs, workflow arguments or public jobs.
4. Review the [GitHub environments](https://github.com/Gayb0iiiii/wa-maps-data/settings/environments) and the proposed Cloudflare issuer and approval roles below. Production grants, provisioning, deployment and unattended release authorisation need separate review. Verify the free storage and operation allowance before any writes. Stop if the operation risks a charge.

## Engineering gates

The initial validator runs without write access. Production needs an independently reviewed, dispatch-only `wa-publisher.yml` and an authenticated private controller. These are not provisioned by this branch. Use the existing `wa-regions-v1` concurrency group and a durable single-writer claim across authorisation, stage, finish and confirmation. Prevent manual writers and changes of head while a transaction is pending. Never repurpose the storage rehearsal environment or run the historical direct-key runner in a public job.

| Role | Required check |
| --- | --- |
| `wa-build` | Protected main, exact commit, public key pin, verified predecessor and receipt, state and licence checks, complete candidate and independent plan. Upload a digest-addressed candidate only on genuine change. |
| `wa-approve` | Independently bind the commit, sequence, pin digest, baseline, candidate, run and expiry to a one-use approval. Keep the approval authority separate from the map signer. |
| Private controller | Verify the approval, attest the read-only image and checkout, request only independently authorised detached signatures after isolated verification, reconstruct and verify the result and record recovery digests outside R2. Test restoration before live access. |
| `wa-release` | Read only the two approved pending copies. Stage the database offer and shard zero first, then each remaining shard serially. Require anonymous readback at every step. |
| `wa-finish` | Verify all shards, publish the manifest, recheck the predecessor and advance the signed channel last. Verify the latest URL and persist the pre-authorised receipt. |
| `wa-confirm` | Use a separate read-only GitHub credential. Reconcile the full live release, including anonymous bytes, before recording the matching receipt. |

The proposed resume operation also requires a distinct, expiring `wa-resume-v1` authorisation signed by the independently pinned approval authority. It covers repository, sequence, commit, map public key digest and the exact recovery record digest. A checksum or a signing approval cannot request publication. This branch implements only verification of that grant. Its issuer and the trusted policy adapter require independent approval and commissioning before use.

Use short-lived, role-specific storage grants. Keep the approval ledger, replay protection and durable recovery records outside the checkpoint bucket. The R2 issuer grants no production pending-write role to GitHub. The private controller still needs an approved scoped storage adapter and a durable ledger connection. Reconcile the implementation with the detached controller and test its grant checks before enabling any production service. Both copies in the same private bucket share a failure domain. Keep recovery digests independently available. Do not rotate keys, delete objects or enlarge grants during recovery.

## Stop and resume

- Check for a pending transaction, conflicting draft, uncertain latest pointer or unresolved dispatch claim before starting a build. A missing public pointer alone cannot establish a clean first release.
- Compare both pending copies with the independent digest. The transport exposes a local file only after verification. If only the recovery copy remains, restore the primary through an authorised create-only operation with that same digest. Stop on a conflict.
- Reuse the exact signed bundle and approved commit. Verify each draft, immutable asset and anonymous download before resuming. If final promotion is uncertain, run read-only confirmation first. Never retry an ambiguous release write or dispatch blindly.
- A signed bootstrap ticket expires independently of the permanent archive. Do not issue a different ticket for an existing immutable release. Use the signed stable channel for ordinary installs after promotion.
- Keep all referenced generations, unresolved copies and audit evidence. Check [R2 Standard usage and allowances](https://developers.cloudflare.com/r2/pricing/) and account-wide commitments before storage grows. No automatic deletion policy is added here.

## Offline verification

Run from a clean checkout with the locked Linux wheels, Python 3.12 and Node. The tests use disposable fixtures and an in-memory release origin. No production secrets or devices are required.

```sh
python -B -m unittest discover -s data-tools
python -B -m unittest discover -s client
PYTHONPATH=ops:data-tools python -B -m unittest test_offline_signer test_seal_session test_private_handoff
node --test ops/*.test.mjs
```

Keep the networkless container exercise synthetic. Before enabling live publishing, complete an independently authorised rehearsal of the detached service identities, both recovery copies, the independent ledger, lost responses, the initial install and the next update. Verify free limits across all required resources before making any writes.
