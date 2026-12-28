"""Exchange one GitHub assertion for a step-local R2 session."""
import re
import checkpoint
from checkpoint import check
from rehearse import exchange


def session(env, op, kind):
    check((op, kind) in {('get', 'prior'), ('put', 'candidate'),
                         ('get', 'pending'), ('put', 'receipt')}, 'invalid scope')
    check(not any(k.startswith('AWS_') for k in env), 'ambient AWS configuration')
    check(env['GITHUB_REF'] == 'refs/heads/main' and
          env['GITHUB_SHA'] == env['WA_APPROVED_COMMIT'] and
          re.fullmatch('[a-f0-9]{40}', env['GITHUB_SHA']), 'unapproved commit')
    issuer = env['WA_STORAGE_ISSUER']
    check(re.fullmatch(r'https://[a-z0-9-]+\.[a-z0-9-]+\.workers\.dev', issuer), 'invalid issuer')
    expected = env['WA_EXPECTED']
    check(re.fullmatch('[a-f0-9]{64}', expected), 'invalid pin')
    if kind == 'receipt':
        check(expected == env['WA_RECORDED_RECEIPT'], 'missing recovery pin')
    checkpoint.layout(kind, env['WA_SEQUENCE'], expected)
    url = f"{issuer}/session/{kind}/{env['WA_SEQUENCE']}/{expected}"
    return exchange(env, url, url)


if __name__ == '__main__':
    try:
        checkpoint.main(session)
    except Exception:
        raise SystemExit('Checkpoint failed. Verify pins and reconcile before retry.') from None
