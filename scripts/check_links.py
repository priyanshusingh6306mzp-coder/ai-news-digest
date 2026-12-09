import re
import sys

import httpx

url = sys.argv[1]
r = httpx.get(url, follow_redirects=True, timeout=15, headers={"User-Agent": "Mozilla/5.0"})
print(r.status_code, len(r.text))
links = sorted(set(re.findall(r'href="([^"#?]+)', r.text)))
print(len(links), "unique links")
for link in links[:60]:
    print(link)