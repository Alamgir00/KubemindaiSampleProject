#!/bin/bash
# Start the existing Scaler DevSecOps Minikube environment and local port-forwards.
# Safe to rerun: does not delete/recreate the cluster, PVCs, or application data.

set -Eeuo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
STATE_DIR="$PROJECT_DIR/.startup"
mkdir -p "$STATE_DIR"

log() { printf "\n[%s] %s\n" "$(date '+%H:%M:%S')" "$*"; }
fail() { printf "\nERROR: %s\n" "$*" >&2; exit 1; }

command -v minikube >/dev/null 2>&1 || fail "minikube is not installed or not in PATH."
command -v kubectl >/dev/null 2>&1 || fail "kubectl is not installed or not in PATH."
command -v docker >/dev/null 2>&1 || fail "Docker CLI is not installed or not in PATH."

if ! docker info >/dev/null 2>&1; then
  log "Docker daemon is unavailable. Opening Docker Desktop..."
  open -a Docker || fail "Could not open Docker Desktop. Start it manually and rerun this script."
  for _ in $(seq 1 60); do
    docker info >/dev/null 2>&1 && break
    sleep 5
  done
  docker info >/dev/null 2>&1 || fail "Docker Desktop did not become ready within 5 minutes."
fi
log "Docker is ready."

if ! minikube status --format='{{.Host}}' 2>/dev/null | grep -q '^Running$'; then
  log "Starting the existing Minikube cluster..."
  minikube start --driver=docker
else
  log "Minikube is already running."
fi

kubectl config use-context minikube >/dev/null
kubectl wait --for=condition=Ready node/minikube --timeout=300s \
  || fail "Minikube node did not become Ready. Check: minikube status"

for ns in default monitoring argocd; do
  if kubectl get namespace "$ns" >/dev/null 2>&1; then
    log "Waiting for pods in namespace: $ns"
    kubectl wait --for=condition=Ready pods --all -n "$ns" --timeout=360s \
      || log "WARNING: Some pods in $ns are not Ready. Check: kubectl get pods -n $ns"
  else
    log "Namespace $ns does not exist; skipping."
  fi
done

start_forward() {
  local name="$1" namespace="$2" service="$3" local_port="$4" remote_port="$5"
  local pid_file="$STATE_DIR/${name}.pid"
  local log_file="$STATE_DIR/${name}.log"

  if ! kubectl get service "$service" -n "$namespace" >/dev/null 2>&1; then
    log "Skipping $name: service $namespace/$service not found."
    return
  fi

  if lsof -nP -iTCP:"$local_port" -sTCP:LISTEN >/dev/null 2>&1; then
    log "$name: localhost:$local_port is already listening; leaving it untouched."
    return
  fi

  rm -f "$pid_file"
  log "Starting $name at localhost:$local_port..."
  nohup kubectl port-forward -n "$namespace" "svc/$service" \
    "$local_port:$remote_port" --address 127.0.0.1 \
    >"$log_file" 2>&1 </dev/null &
  local pid=$!
  echo "$pid" > "$pid_file"

  for _ in $(seq 1 15); do
    if lsof -nP -iTCP:"$local_port" -sTCP:LISTEN >/dev/null 2>&1; then
      log "$name is listening on localhost:$local_port (PID $pid)."
      return
    fi
    if ! kill -0 "$pid" 2>/dev/null; then
      log "WARNING: $name port-forward exited. See $log_file"
      return
    fi
    sleep 1
  done
  log "WARNING: $name did not open port $local_port yet. See $log_file"
}

log "Starting project port-forwards..."
start_forward "taskboard" "default" "devops-task-board" 8080 8080
start_forward "prometheus" "monitoring" "monitoring-kube-prometheus-prometheus" 9090 9090
start_forward "grafana" "monitoring" "monitoring-grafana" 3000 80
start_forward "argocd" "argocd" "argocd-server" 8082 443
start_forward "postgres-exporter" "default" "postgres-exporter" 9187 9187

printf "\n============================================================\n"
printf "Scaler DevSecOps environment startup finished.\n"
printf "Task Board:  http://localhost:8080\n"
printf "Prometheus:  http://localhost:9090\n"
printf "Grafana:     http://localhost:3000\n"
printf "Argo CD:     https://localhost:8082\n"
printf "PG Exporter: http://localhost:9187/metrics\n"
printf "Logs/PIDs:   %s\n" "$STATE_DIR"
printf "============================================================\n"
printf "If a page is not ready immediately, wait 30-60 seconds and refresh.\n"
printf "This script does not delete the cluster, PVCs, or PostgreSQL data.\n"

