# WA private signing service | commissioning record

This is the keyless preflight configuration. It supersedes the raw-seed
instructions in SIGNING.md and GO-LIVE.md for cloud use. Never provide
a map seed to the supervisor or to any Actions runner. For this design
the signer in Docker requests signatures, not keys. The network-isolated
verifier still validates each byte, approval and baseline before asking.

## Cloudflare wiring

All services use private account resources. Workers.dev and previews are off.
No cron or custom domain is needed for custody. Keep observability and body
logging disabled. Preserve the stable migration tags on later uploads.

| Worker | Entry and modules | Bindings |
|---|---|---|
| wa-maps-custody | custody-worker.mjs, custody.mjs | LEDGER D1 wa-maps-signing (custody.sql), CUSTODY SQLite Durable Object MapCustody (wa-custody-v1), MODE disabled |
| wa-maps-custody-check | custody-check.mjs, custody.mjs | TEST SQLite Durable Object SyntheticSigner (check-v1), no production binding |
| wa-maps-approval | signing-approval.mjs, rehearsal-issuer.mjs | CLAIMS D1 wa-maps-approvals (signing-approval.sql) |
| wa-maps-storage | publisher-issuer.mjs, rehearsal-issuer.mjs | CLAIMS D1 wa-maps-storage-grants (storage-grants.sql) |

Account-only Workers Workflows wa-maps-custody-check (CustodyCheck) and
wa-maps-seal-request (SealRequest) are manual. wa-maps-recovery (handoff.sql)
is separate from R2. Never expose arbitrary SQL to an Actions job. All Workers
use compatibility date 2026-10-01 and fetch_redirect_error. Never enable
workers.dev for custody or the test harness.

## Before commissioning

1. Review the exact public source and private controller image. Confirm main,
   source licensing, GitHub environments, owner approval per GO-LIVE.md, immutable
   releases and client pin delivery. Keep the existing sole Perth scheduler
   on validation only. Pause competing changes during promotion.
2. Use a trusted private control process with scoped authenticated adapters.
   Supply the controller an immutable checkout, baseline, donors, approval,
   image ID and an independent policy with custody set to wa-detached-v1.
   Restrict cloud control APIs to this controller. The API connector in chat
   is not a persistent controller or runtime credential. Implement and test
   the transport against a synthetic ledger before any live approval.
3. Independent verification must establish each intent from the reviewed,
   revalidated candidate. Do not authorize a digest copied blindly from an
   incoming request. First verify the canonical manifest. Recompute the
   channel using the verified signed manifest. For the first install,
   reconstruct the exact database and verify the offer and expiry. Insert
   (sequence, kind, approval, digest, bytes) into intents only after those
   checks. Each approval is SHA-256 of canonical approval.signed.
4. cloud_custody.Custody expects an authenticated parameterized D1 adapter
   returning tuples, a Workflow API adapter scoped to wa-maps-seal-request
   returning the result or None on verified 404, the signed approval and
   a read-only intent lookup. Pass (expiry, approved, custody.invoke) as
   detached to seal_session.seal with read_seed=None. Enforce SQL allowlists
   per role. Neither the message writer nor the dispatcher can edit intents.
   No response may include key material. Limit individual calls and total
   operation time. Reconcile by stable instance ID on timeout. Verify
   readback and all signatures again before either R2 write.
5. Check Free limits, bound retained message_parts, and test cleanup on
   fixtures only. Never delete an unresolved transaction. The parts are
   base64 staging data and may be larger than the signed payload. Stop
   before quota exhaustion. The permanent digest ledger stays intact.
6. Rehearse a real protected GitHub identity, all scoped R2 sessions, live
   D1 handoff, two generations, lost responses, and key recovery. Only
   after a separate decision should the independent approval and storage
   issuers accept authenticated traffic. No publication during this test.

## Separate production decisions

Only after key approval, generate two independent Ed25519 keys in the
owner's trusted environment with an encrypted independent backup. Verify a
restore and compare both raw 32-byte public pins before relying on them.
No private key in chat, command arguments, GitHub, R2, D1, logs or local
project files. Encrypted Worker secrets are readable by authorized Worker
code. They are not a hardware vault. Restrict deployment rights accordingly.

* Map private PKCS8 DER, standard Base64, encrypted Worker secret MAP_PKCS8
  only on wa-maps-custody. Map public raw bytes Base64 MAP_PUBLIC there.
  Commit publisher.pub.hex as raw public hex and pin its raw SHA-256
  independently as WA_PIN_SHA256. Distribute that pin to the headunit.
* Separate approval private key in the same encoding as APPROVAL_PKCS8
  only on wa-maps-approval. AUTHORITY_PUBLIC on wa-maps-custody is the
  raw approval public key in Base64. The offline authority policy uses hex.
* SOURCE_SHA, SEQUENCE and APPROVAL_SHA256 on custody must match the
  verified protected commit, decimal next sequence, and exact signed
  approval body hash. MODE stays disabled until deliberately commissioned.
  Confirm the inactive status after each administrative change.
* Use the separate protected R2 parent credentials and release/confirm
  tokens described in GO-LIVE.md. Never reuse rehearsal credentials.
  The manual publisher remains an inert template until a separate launch
  decision. Do not combine first release approval with key provisioning.

If compromise is suspected, disable signing and dispatch. Preserve immutable
artifacts and the previous verified client pack. Verify the public trust
anchor independently before resuming. Never automatically substitute a new
key, reset the sequence, or overwrite an intent or receipt.

## After offline recovery, before commissioning

The original status probe requires an empty map key slot. Keep this check for
unprovisioned installations. For provisioned keys use the separate private
key-check operation only with signing disabled and approval closed. Compare
the two public pins in key-check.mjs against the offline recovery result.

For a separately authorized rollout, retain all bindings, migrations and
private routing. Include key-check.mjs on both services. Keep custody-worker.mjs
as the custody entry point and use approval-worker.mjs as the approval entry
point alongside signing-approval.mjs and rehearsal-issuer.mjs. Bind a private
wa-maps-approval-check Workflow to ApprovalCheck. Run that Workflow and
wa-maps-seal-request with only {"kind":"key-check"} as their parameters.
Require matched=true for the respective roles and disabled status with three
tables on custody. Each service signs only its fixed diagnostic string for
this probe and verifies locally. No proof bytes leave the service. Stop on
failure. No release or intent is authorized by this operation.

## Controller integration and remaining activation holds

controller.cloud_stage connects the private inputs to the independent validator,
Docker supervisor, signed-intent ledger and recovery ledger. Keep the image
and source pinned and the input, trust, checkout and output directories separate.
Pass role-scoped callables from the private broker. Never give an Actions job
a Cloudflare account API token. The SQL restrictions in control_transport.py
constrain client behavior only. Enforce them again in the trusted broker.
The dispatcher must use the independent record and dispatch_once after a
separate promotion grant. Never promote just because a signer returned success.

Apply capacity.sql once to storage-grants D1. FREE_BUDGET_BYTES is the maximum
total reserved for this project after subtracting other account consumption
and safety headroom. The issuer refuses writes if absent. Reserve 2,415,927,296
bytes per sequence before granting a candidate upload. For a receipt also set
APPROVED_CANDIDATE to the same SHA-256. Reconciliation must verify actual
storage and lock state before changing reservations. Never free unresolved
transactions or remove the last confirmed generation. There is no automatic
deletion. This is a guard for cooperative clients, not a billing hard cap.
The private pending broker must enforce that reservation, independently match
the D1 record, and issue only GetObject, HeadObject and PutObject for both
exact pending paths. No public credential issuance until tested.

The public branch test uses an isolated Linux container, temporary fixture
keys, simulated Workflow, SQLite and simulated checkpoint storage. Keep
production off until an independent private runner, broker, owner approval, storage
budget and receipt reconciliation have been exercised together. Only manual
dispatch is defined in the inactive publisher template. Never run public PR
code inside a private job or reuse a rehearsal credential for production.
