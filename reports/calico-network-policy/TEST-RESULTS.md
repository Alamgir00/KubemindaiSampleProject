# Calico NetworkPolicy Validation

## Environment
- Cluster: calico-lab
- CNI: Calico
- Test namespaces: app-zone, db-zone

## Test results

| Test | Expected | Actual |
|---|---|---|
| Baseline app-client to db-server | Allowed | Passed |
| Default-deny ingress | Blocked | Passed |
| Approved app-client after allow policy | Allowed | Passed |
| Unauthorized client access | Blocked | Passed |

## Policies
- db-default-deny-ingress
- allow-app-to-db

## Conclusion
Calico successfully enforced Kubernetes NetworkPolicies.
Only the approved application Pod in app-zone could access the selected db-server Pod on TCP port 80. Unauthorized cross-namespace traffic was blocked.
