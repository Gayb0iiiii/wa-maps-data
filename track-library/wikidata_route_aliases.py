"""Check English aliases on Wikidata for two linked OSM routes. CC0."""
import json
from pathlib import Path

import requests

# Both relations carry the same Wikidata ID on the WA OSM Geofabrik snapshot.
SELECTED = {('Q1033411', '8251232', 'CSR'), ('Q2548591', '9426242', 'Kidson Road')}

QUERY = """
SELECT DISTINCT ?item ?alias ?osm WHERE {
  VALUES ?item { wd:Q1033411 wd:Q2548591 }
  ?item wdt:P31 wd:Q34442 ; wdt:P402 ?osm ; skos:altLabel ?alias .
  FILTER(LANG(?alias)="en")
}
"""
if __name__ == '__main__':
    response = requests.get('https://query.wikidata.org/sparql',params={'query':QUERY,'format':'json'},
                            headers={'User-Agent':'WA-offline-map/0.1 community-data-investigation'},timeout=60)
    response.raise_for_status()
    result = []
    for row in response.json()['results']['bindings']:
        qid, relation, alias = row['item']['value'].split('/')[-1], row['osm']['value'], row['alias']['value']
        if (qid, relation, alias) in SELECTED:
            result.append({'wikidata':qid, 'osm_relation':int(relation), 'alias':alias})
    result.sort(key=lambda item:item['osm_relation'])
    if len(result) != len(SELECTED):
        raise ValueError('Source changed, review before inclusion.')
    Path('wikidata_route_aliases.json').write_text(json.dumps(result,indent=2)+'\n')
