# Tenant0 ArgoCD Package Runner Helm Chart

This Helm chart deploys the **ArgoCD Package Runner** Tekton Task and its RBAC configuration for the Tenant0 Upgrade Framework (**SOVCORE-256 / SC-1223**).

## Overview

The ArgoCD Package Runner dynamically discovers, initiates, and monitors GitOps-based upgrade packages (e.g. CLaaS, AIIaaS, VMaaS/AgentaaS) provided by participating tenant0 squads.

## Chart Components

- `Task/argocd-package-runner`: Tekton Task containing the Python discovery and wait loop engine.
- `Namespace`: Optional dedicated namespace for tenant0 upgrades (`tenant0-upgrade`).
- `ServiceAccount`: Least-privilege identity used by the runner task.
- `Role` & `RoleBinding`: Granular permissions targeting ArgoCD `Application` resources in the Hub namespace (`openshift-gitops`).

## Installation

### 1. Default Installation
```bash
helm install tenant0-runner ./helm-chart \
  --namespace tenant0-upgrade \
  --create-namespace
```

### 2. Custom Values (e.g. custom image or Hub namespace)
```bash
helm install tenant0-runner ./helm-chart \
  --namespace custom-upgrade-ns \
  --set hub.namespace=openshift-gitops \
  --set runner.image.repository=my-registry.local/ubi9/python-312-minimal \
  --set runner.defaults.timeoutSeconds=900
```

## Configuration Reference

| Parameter | Description | Default |
| :--- | :--- | :--- |
| `namespace.name` | Target namespace for the Task and ServiceAccount | `tenant0-upgrade` |
| `namespace.create` | Whether to create the namespace | `true` |
| `serviceAccount.create` | Whether to create the runner ServiceAccount | `true` |
| `serviceAccount.name` | ServiceAccount name | `tenant0-upgrade-runner` |
| `hub.namespace` | ArgoCD / OpenShift GitOps Hub namespace | `openshift-gitops` |
| `hub.role.name` | RBAC Role name in Hub namespace | `tenant0-argocd-runner-role` |
| `runner.name` | Tekton Task name | `argocd-package-runner` |
| `runner.image.repository` | Python minimal base container image | `registry.access.redhat.com/ubi9/python-312-minimal` |
| `runner.image.tag` | Container image tag | `latest` |
| `runner.resources` | Pod resource requests and limits | CPU: `50m`-`200m`, Mem: `64Mi`-`128Mi` |
| `runner.securityContext` | Non-root security context settings | `runAsNonRoot: true`, `drop: ["ALL"]` |
| `runner.defaults.timeoutSeconds` | Default timeout parameter for the Tekton Task | `"600"` |
| `runner.defaults.pollSeconds` | Default poll interval parameter | `"5"` |
