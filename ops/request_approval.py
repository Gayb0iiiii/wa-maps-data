"""No signing material or map files enter the public approval job."""
import os
import re
import urllib.parse
from rehearse import request, check


def submit(env):
    origin = env['WA_APPROVAL_ISSUER']
    digest = env['WA_RECORD_SHA256']
    endpoint = env['ACTIONS_ID_TOKEN_REQUEST_URL']
    check(re.fullmatch(r'https://[a-z0-9-]+\.[a-z0-9-]+\.workers\.dev', origin)
          and re.fullmatch('[0-9a-f]{64}', digest)
          and urllib.parse.urlsplit(endpoint).hostname.endswith('.actions.githubusercontent.com'),
          'bad endpoint')
    audience = origin+'/approve/'+digest
    url = endpoint+('&' if '?' in endpoint else '?')+'audience='+urllib.parse.quote(audience,safe='')
    assertion = request(url,env['ACTIONS_ID_TOKEN_REQUEST_TOKEN'],'GET')['value']
    check(re.fullmatch('[a-zA-Z0-9_.-]+', assertion),'invalid assertion')
    print('::add-mask::'+assertion,flush=True)
    check(request(origin+'/approve',assertion,'POST') == {'approved':True},'approval refused')


if __name__ == '__main__':
    try:
        submit(os.environ)
    except Exception:
        raise SystemExit('Approval failed. Check the private ledger before retry.') from None
