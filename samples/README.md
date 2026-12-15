# Sample requests (synthetic)

Bodies for `POST /cases`. All data is invented.

| File | What it shows |
|---|---|
| `lumbar-approve.json` | Meets the policy: waits for a reviewer, then the payer approves |
| `lumbar-strict-appeal.json` | Strict payer denies for missing physical therapy; an appeal is drafted and checked |
| `knee-needs-xray.json` | Policy says an x-ray is needed first |
| `injection-attempt.json` | The note tries to change the duration; grounding keeps 2 weeks |

```powershell
curl.exe -s -X POST "$u/cases" -H "Authorization: Bearer $c" -H "content-type: application/json" --data-binary "@samples/lumbar-approve.json"
```
