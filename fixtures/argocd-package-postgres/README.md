# ArgoCD Upgrade Package: PostgreSQL Datastore (Reference Fixture)

Profesjonalna instancja referencyjna pakietu aktualizacji ArgoCD dla usługi bazodanowej **PostgreSQL (Bucket 0)** w `tenant0`.

---

## 1. Architektura pakietu

Pakiet w pełni implementuje kontrakt architektoniczny `SOVCORE-256`:
1. **ConfigMap rejestracyjny:** `tenant0-upgrade-package-postgres` (etykieta `sovereigncore.ibm.com/upgrade-package: "true"`).
2. **Aplikacja nadrzędna (Parent App):** `postgres-upgrade-parent` w `openshift-gitops`.
3. **Trzy fale synchronizacji (Sync Waves):**
   * **Wave 0 (`PRECHECK`):** Weryfikacja łączności, przestrzeni dyskowej PVC, utworzenie punktu kontrolnego.
   * **Wave 1 (`UPGRADE`):** Aktualizacja StatefulSetu PostgreSQL z montowaniem wolumenu `PersistentVolumeClaim`.
   * **Wave 2 (`HEALTH`):** Weryfikacja spójności danych po restarcie, odczyt punktu kontrolnego, test zapisu/odczytu, potwierdzenie meteringu.
4. **Raportowanie stanu (`statusConfigMap`):** `tenant0-upgrade-status-postgres` w przestrzeni `tenant0-postgres`.

---

## 2. Struktura katalogu

```
fixtures/argocd-package-postgres/
├── 00-package-registration-cm.yaml   # ConfigMap rejestracyjny na Hubie
├── 10-parent-app.yaml                 # Parent App-of-Apps w openshift-gitops
├── child-apps/                        # Helm chart generujący 3 aplikacje potomne (waves 0, 1, 2)
│   ├── Chart.yaml
│   ├── values.yaml
│   └── templates/
│       ├── precheck-app.yaml          # Wave 0 (PRECHECK)
│       ├── upgrade-app.yaml           # Wave 1 (UPGRADE)
│       └── health-app.yaml            # Wave 2 (HEALTH)
└── postgres-chart/                    # Rzeczywisty chart instancji PostgreSQL z PVC i hookami
    ├── Chart.yaml
    ├── values.yaml
    └── templates/
        ├── secret.yaml                # Dane logowania do bazy
        ├── pvc.yaml                   # PersistentVolumeClaim (1Gi)
        ├── service.yaml               # ClusterIP Service (port 5432)
        ├── statefulset.yaml           # StatefulSet PostgreSQL z PVC
        ├── status-configmap.yaml      # Spoke-resident status ConfigMap
        ├── precheck-hook.yaml         # PreSync Hook w fali 0
        └── health-hook.yaml           # PostSync Hook w fali 2
```

---

## 3. Instrukcja wdrożenia i uruchomienia

### Krok 1: Wdrożenie pakietu na klastrze
```bash
cd ~/code/tenant0-k3s

# 1. Zarejestruj pakiet i Parent App
kubectl apply -f fixtures/argocd-package-postgres/00-package-registration-cm.yaml
kubectl apply -f fixtures/argocd-package-postgres/10-parent-app.yaml
```

### Krok 2: Uruchomienie TaskRuna w Tektonie
```bash
# Uruchom runnera wskazując pakiet postgres
kubectl create -f tenant0-upgrade-task/20-taskrun.yaml
```

### Krok 3: Monitorowanie przebiegu
```bash
# Obserwuj zdarzenia na żywo (Events Log)
kubectl get cm tenant0-upgrade-events-postgres -n openshift-pipelines -o jsonpath='{.data.events\.json}' | jq .

# Sprawdź stan statusConfigMapy na spoke
kubectl get cm tenant0-upgrade-status-postgres -n tenant0-postgres -o yaml

# Podgląd logów kroków
kubectl logs -n openshift-pipelines -l tekton.dev/task=tenant0-upgrade-argocd-runner-v1 -c step-execute-and-monitor -f
```

---

## 4. Symulacja scenariuszy testowych i błędów

W pliku `child-apps/values.yaml` (lub przez parametry Helm w `Application`) możesz symulować różne stany:

### A. Symulacja błędu w fazie Precheck (Wave 0)
Ustaw w `child-apps/values.yaml`:
```yaml
precheck:
  exitCode: 1
```
* **Oczekiwany rezultat:** Fale 1 i 2 nie startują. Runner kończy z `outcome: failed` (exit code 1).

### B. Symulacja błędu spójności danych w fazie Health (Wave 2)
Ustaw w `child-apps/values.yaml`:
```yaml
health:
  simulateDataCorruption: true
```
* **Oczekiwany rezultat:** Fazy 0 i 1 przechodzą, fala 2 zgłasza błąd integralności danych. Runner zatrzymuje się na fazie Health z `outcome: failed`. Brak automatycznego rollbacku.

### C. Symulacja braku instancji / uśpionego serwisu
Ustaw w `child-apps/values.yaml`:
```yaml
precheck:
  simulateNoInstances: true
```
* **Oczekiwany rezultat:** Precheck wykrywa 0 instancji, przechodzi natychmiast z sukcesem, Runner zwraca `outcome: nothing-to-do`.
