# Kubernetes HPA Autoscaling Evidence

## Assessment status

**Result: Automatic scale-out and scale-in verified.**

The `devops-task-board` Deployment was tested with a HorizontalPodAutoscaler (HPA) targeting average CPU utilization of 70%.

## Live HPA configuration verified

The live resource was inspected after applying `kubernetes/hpa.yaml`.

| Setting | Verified value |
|---|---:|
| API version | `autoscaling/v2` |
| Target | Deployment `devops-task-board` in namespace `default` |
| Minimum replicas | 2 |
| Maximum replicas | 5 |
| CPU utilization target | 70% |
| Scale-up stabilization | 0 seconds |
| Scale-up policies | 100% or 2 pods per 30 seconds; `selectPolicy: Max` |
| Scale-down stabilization | 120 seconds |
| Scale-down policy | 50% per 60 seconds; `selectPolicy: Max` |

The live HPA YAML showed the `behavior.scaleUp` and `behavior.scaleDown` sections, confirming that the custom behavior was applied.

## Observed autoscaling lifecycle

The test demonstrated this lifecycle:

1. Normal operation began with 2 replicas.
2. During increased load, the HPA scaled out to 4 replicas.
3. Under higher load, the HPA scaled out to 5 replicas.
4. After load subsided, scale-in events were observed.
5. With the custom 120-second scale-down stabilization policy applied, the HPA returned to 2 replicas.

The final verification command was:

```bash
kubectl get hpa devops-task-board && \
kubectl get deployment devops-task-board && \
kubectl get pods -l app=devops-task-board
```

Final observed state:

- HPA CPU: 2% / 70%
- HPA replicas: 2
- Deployment: 2/2 Ready, 2/2 available
- Pods: both `Running`, both `1/1 Ready`

This confirms the complete scale-out and scale-in lifecycle for this test environment.

## Why the custom behavior was added

The original live HPA did not contain a `behavior` section, so Kubernetes used its default scale-down stabilization behavior. During testing, the replica count repeatedly moved between 4 and 5 even after CPU usage fell. The manifest was then applied to configure an explicit 120-second scale-down stabilization window and controlled scale-down policy.

The apply command was:

```bash
kubectl apply -f kubernetes/hpa.yaml
```

Kubernetes reported the HPA as `configured`. The initial missing `kubectl.kubernetes.io/last-applied-configuration` annotation warning was informational; `kubectl apply` added the annotation automatically and the update succeeded.

## Reproduction commands

```bash
# Inspect HPA and target Deployment
kubectl get hpa devops-task-board
kubectl get deployment devops-task-board

# Inspect detailed HPA conditions and events
kubectl describe hpa devops-task-board

# Inspect the applied behavior
kubectl get hpa devops-task-board -o yaml

# Inspect pod health and resource consumption
kubectl get pods -l app=devops-task-board
kubectl top pods -l app=devops-task-board
```

## Evidence limitations

This evidence demonstrates HPA behavior in the local Minikube environment. It does not establish production capacity, multi-node scheduling behavior, or performance under production traffic. Those require tests in a representative production-like environment.
