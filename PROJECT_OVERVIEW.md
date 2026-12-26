# Agent Gateway P0 - Podsumowanie projektu

**Status dokumentu:** aktualizacja z dnia 26 grudnia 2026
**Stan repozytorium:** P0.3 integration-tested / PRODUCTION NO-GO
**Główne wejście uruchomieniowe:** Python/FastAPI na porcie 8000

## 1. Executive summary

Projekt Agent Gateway P0 buduje kontrolowaną warstwę wykonawczą dla agentów AI. Jego celem jest sprawdzenie, czy agent może utworzyć zadanie i uruchomić konkretne narzędzie, bez obejścia tożsamości, uprawnień, limitów budżetu, izolacji tenantów ani mechanizmu anulowania.

Gateway pełni rolę Policy Enforcement Point dla operacji agenta. Każde narzędzie przechodzi przez walidację JWT, rozpoznanie tożsamości, domyślnie odrzucającą politykę, limity zadania oraz kontrolę idempotencji.

Repozytorium zawiera prototyp Python/FastAPI z opcjonalnym persistent mode, PostgreSQL/RLS, Workerem Redis Streams, Signed Task Context i testem E2E dla czystego narzędzia `math.add`. Zweryfikowano 50 testów lokalnych w Docker Compose na PostgreSQL 16 i Redis 7. Nie jest to kwalifikacja produkcyjna: zewnętrzne narzędzia biznesowe, fencing, automatyczna rotacja kluczy, pełna telemetria, Kubernetes i testy DR pozostają niezaimplementowane lub niezweryfikowane.

## 2. Główne cele biznesowe

- Kontrola narzędzi używanych przez autonomiczne agenty.
- Izolacja danych i operacji pomiędzy tenantami.
- Ograniczanie kosztów i liczby wywołań narzędzi.
- Możliwość natychmiastowego anulowania zadania.
- Zapobieganie powtarzaniu działania przy ponownym dostarczeniu żądania.
- Zachowanie audytowalnego śladu operacji i trace context.
- Dostarczenie wspólnego punktu integracji dla wielu aplikacji opartych na AI.

## 3. Aktualna struktura repozytorium

```text
plan/
├── AGENTS.md                         # zasady bezpieczeństwa i pracy agenta
├── README.md                         # uruchomienie i kontrakty API P0
├── pyproject.toml                    # konfiguracja projektu Python
├── requirements.txt                  # zależności Python
├── plan.md                           # plan i architektura aplikacji prawnej
├── sclony.md                         # opis produktu prawnego i funkcji
├── PROJECT_OVERVIEW.md               # niniejsze podsumowanie
├── agent_gateway/                    # implementacja Python/FastAPI
│   ├── main.py                       # punkty wejścia HTTP i routing
│   ├── auth.py                       # walidacja JWT i kontekst tożsamości
│   ├── policy.py                     # default-deny policy engine
│   ├── models.py                     # modele Pydantic i stany zadań
│   ├── store.py                      # pamięć zadań, limity, audyt i idempotencja
│   ├── postgres_store.py             # transakcyjny task/execution/outbox store
│   ├── context_signer.py             # Gateway EdDSA task-context signer
│   └── redis_stream.py               # opcjonalny adapter Redis Streams
├── agent-gateway/                    # prototyp Rust/Axum
│   ├── Cargo.toml
│   ├── Cargo.lock
│   └── src/main.rs                   # implementacja równoległego gateway
├── tests/security/
│   ├── test_gateway_p0.py           # testy bezpieczeństwa memory mode
│   └── test_gateway_worker_e2e.py   # FastAPI -> PostgreSQL -> Redis -> Worker
├── agent_gateway_p02/agent_gateway_p01/ # migracje P0.1-004, Worker i Compose
├── docs/
│   ├── architecture/p0-gap-analysis.md
│   └── security/threat-model.md
├── otel-collector.yaml               # przykładowa konfiguracja OTLP/mTLS
├── prometheus-alerts.yaml            # przykładowe reguły alertów
├── prometheus-alerts.test.yaml       # syntetyczne testy reguł Prometheus
├── runbook-alerts.md                 # procedury reakcji na alerty
├── STAGING-CHECKLIST.md              # checklista staging
├── MTLS-TEST-CHECKLIST.md            # macierz testów mTLS
├── STAGING-ROLLBACK.md               # procedura i granice rollbacku
├── staging-rollback-test.sh          # read-only preflight rollbacku
├── CI-SECRETS.md                     # zasady sekretów i OIDC
└── .github/workflows/
    └── observability-validation.yml  # walidacja konfiguracji observability
```

## 4. Zweryfikowana architektura obecnego P0

```mermaid
flowchart LR
    Client[Klient lub agent] -->|Bearer JWT| Gateway[FastAPI Gateway]
    Gateway --> Auth[JWT identity + default-deny PEP]
    Auth -->|tenant transaction / RLS| PG[(PostgreSQL)]
    PG -->|task + JWS context + outbox| Publisher[Outbox loop w Workerze]
    Publisher -->|IDs only| Redis[Redis Streams]
    Redis --> Worker[Python Worker]
    Worker -->|RLS read + EdDSA + current policy| PG
    Worker --> Math[math.add / system.noop]
    Worker -->|result + budget + audit| PG
    Gateway -->|GET execution result| Client
```

### 4.1 Python/FastAPI

Pythonowa implementacja jest runtime referencyjnym. Bez `GATEWAY_DATABASE_URL` zachowuje tryb in-memory dla lokalnych testów P0; obraz Docker Gateway wymaga persistent mode. Udostępnia endpointy:

- `GET /health/live`
- `GET /health/ready`
- `POST /tasks`
- `GET /tasks/{task_id}`
- `GET /tasks/{task_id}/executions/{execution_id}`
- `POST /tasks/{task_id}/cancel`
- `POST /admin/tasks/{task_id}/cancel`
- `POST /tasks/{task_id}/tools/execute`
- `GET /audit`
- `GET /docs`
- `GET /openapi.json`

W persistent mode tworzenie taska oraz admission execution odbywają się w PostgreSQL. Gateway zapisuje Signed Task Context, execution i Outbox w jednej transakcji; Redis przenosi tylko identyfikatory. Wynik execution jest odczytywany przez osobny endpoint. Tryb in-memory nie zapewnia trwałości ani bezpieczeństwa wielu replik i nie jest produkcyjny.

### 4.2 Uwierzytelnienie i autoryzacja

JWT jest podpisany algorytmem HS256 i weryfikowany względem sekretu, issuer, audience, daty wydania i wygaśnięcia. Kontekst `tenant_id` i `agent_id` pochodzi z walidowanych roszczeń, a nie z treści ciała żądania.

Silnik polityki:

- domyślnie odrzuca wszystkie narzędzia;
- blokuje wybrane narzędzia krytyczne;
- wymaga permission `tool:<nazwa-narzędzia>`;
- memory mode pozwala na przykładowe `repository.read` i `repository.create_pr`; persistent Worker dopuszcza `math.add` i `system.noop` wyłącznie przy JWT permission, signed `allowed_tools` i aktywnej tenant policy;
- przy wyjątku silnika stosuje fail-closed.

### 4.3 Limity i audyt

Store egzekwuje limit liczby wywołań narzędzia i łącznego budżetu zadania. Klucz idempotency po stronie wykonania narzędzia zapobiega podniesieniu liczników przy ponownym dostarczeniu tego samego żądania.

Anulowanie zmienia zadanie na `CANCEL_REQUESTED`. Persistent mode przechowuje task limits, execution idempotency, wynik i audit w PostgreSQL; testy potwierdzają brak podwójnego budżetu dla tego samego execution.

### 4.4 Redis Streams

Worker korzysta z Redis Streams Consumer Group, `XREADGROUP`, `XACK` po transakcji oraz bounded `XAUTOCLAIM`. Kontekst podpisany pozostaje w PostgreSQL; wiadomość zawiera identyfikatory. Retry/DLQ istnieją jako implementacja referencyjna, ale fencing, automatyczna rekoncyliacja i osobny publisher nie są jeszcze gotowe produkcyjnie.

### 4.5 Rust/Axum

Druga implementacja ma podobne kontrakty P0 i walidację JWT. Jest prototypem równoległym, a nie potwierdzonym głównym procesem produkcyjnym. Obecny store oraz audyt są również in-memory i wymagają pełnej integracji z trwałym storage oraz kolejkami.

## 5. Docelowa architektura komercyjna

```mermaid
flowchart TB    
    User[Klient WWW lub API] --> Edge[HTTPS, WAF, rate limiting]
    Edge --> Gateway[Agent Gateway]
    Gateway --> IAM[IdP / JWT issuer]
    Gateway --> PEP[Central policy and permissions]
    PEP --> Budget[Budżet, quota i concurrency]
    Budget --> TaskAPI[Task orchestration API]
    TaskAPI --> Stream[Redis Streams / Kafka]
    Stream --> Worker[Python or managed worker pool]
    Worker --> Tools[Autoryzowane narzędzia i SaaS]
    Worker --> Postgres[(PostgreSQL + tenant isolation)]
    Worker --> Object[(Object storage)]
    Gateway --> Trace[OpenTelemetry Collector]
    Worker --> Trace
    Trace --> Observability[Approved traces, logs and metrics]
    Gateway --> Audit[(Immutable audit log)]
    Worker --> Audit
```

Elementy docelowe wymagają osobnego projektu i zabezpieczeń:

1. Tożsamość i autoryzacja dostarczane przez zarządzany IdP.
2. Persistent, tenant-aware task store w PostgreSQL.
3. Worker pool z consumer groups i kontrolą retry/idempotency.
4. Signed lub kryptograficznie wiązane task context.
5. PostgreSQL Row-Level Security jako dodatkowa bariera, nie zamiennik PEP.
6. Jednorazowe lub krótkotrwałe poświadczenia narzędzi.
7. Secret manager, nie środowiskowy plaintext secret.
8. Kubernetes security context, RBAC, NetworkPolicy i restricted workload identity.
9. WAF, TLS, quotas i rate limiting na bramce wejściowej.
10. Immutable audit storage i retention zgodne z wymaganiami regulacyjnymi.
11. Zatwierdzony backend OTLP, redakcja danych i ograniczona kardynalność etykiet.
12. Approval gate, podpisane obrazy i zatwierdzony pipeline release/rollback.

## 6. Granice zaufania i wymagania bezpieczeństwa

### 6.1 Granice

- Internet -> Gateway
- Gateway -> Redis lub kolejka
- Kolejka -> Worker
- Worker -> narzędzia i systemy SaaS
- Gateway i Worker -> PostgreSQL
- Gateway i Worker -> telemetria i audyt
- CI/CD i administrator -> runtime

### 6.2 Kontrole krytyczne

- `tenant_id` i `agent_id` pochodzą wyłącznie z zaufanej tożsamości.
- Tool execution jest zawsze poprzedzone PEP.
- Policy unavailable lub exception skutkuje DENY.
- Budżet i limity są atomowo rezerwowane w persistent store.
- Cancel jest propagowany i ponownie weryfikowany przed każdym narzędziem.
- Retries są idempotentne.
- Payloady kolejki nie zawierają sekretów ani surowych danych osobowych.
- Audyt nie zawiera pełnych promptów, tokenów ani nieograniczonych payloadów.
- Telemetria stosuje redakcję i allowlistę atrybutów.
- Pracownicy i obciążenia Kubernetes działają jako non-root z minimalnymi uprawnieniami.

### 6.3 Główne ryzyka rezydualne

- In-memory mode nadal istnieje dla testów i traci stan po restarcie; persistent mode jest oddzielną ścieżką.
- Brak fencing/lease dla równoległych Workerów i brak gwarancji dla side effects zewnętrznych.
- HS256 wymaga ostrożnego zarządzania wspólnym sekretem; produkcja wymaga oceny IdP i rotacji.
- Redis Streams nie jest obecnie pełnym persistence or execution workerem.
- Polityka tenantowa jest wersjonowana w PostgreSQL, ale brak control plane, approval workflow i atomic fencing revocation dla przyszłych zewnętrznych narzędzi.
- Audyt jest trwały w DB, ale nie jest eksportowany do niemutowalnego backendu.
- Realizacja działania zewnętrznego może nie być odwracalna bez idempotency i compensation pattern.
- Kubernetes i pełna telemetry nadal są dokumentacyjne/niezweryfikowane.

## 7. 10 profesjonalnych zastosowań komercyjnych

| # | Zastosowanie | Wartość biznesowa | Kontrola Gateway P0 |
|---|---|---|---|
| 1 | Agent DevOps i GitOps | Automatyzuje testy, PR, raporty i ograniczone operacje repozytorium | Allowlist narzędzi, permission per agent, cancel i audyt operacji |
| 2 | Agent automatyzacji kancelarii prawnej | Analiza dokumentów, OCR, generowanie projektów pism i działanie na sprawach z ograniczonym zakresem | Tenant isolation, approval dla działania biznesowego, limity i immutability audytu |
| 3 | Agent obsługi klienta enterprise | Odpowiada na zgłoszenia, tworzy rozwiązania i wykonuje dozwolone operacje CRM/ITSM | Separacja tenantów, brak dostępu do ukrytych narzędzi, redakcja danych i tracing |
| 4 | Fintech agent compliance i KYC | Przygotowuje weryfikacje, alerty AML i raporty dla analityków | Strong identity, deny dla operacji zwalniania płatności, write approval i pełny audit trail |
| 5 | Agent sprzedaży i revops | Aktualizuje CRM, przygotowuje oferty i synchronizuje leady | Użytkownik i agent muszą mieć wymagane permissions, cost/usage limits, idempotencja z CRM |
| 6 | Agent analityki i BI | Uruchamia kontrolowane zapytania, raporty i eksporty danych | Read-only tools, denywide-query, tenant row scope i export limits |
| 7 | Agent healthcare i dokumentacji medycznej | Porządkuje dane, tworzy szkice dokumentacji i rekomenduje workflow | Rola i tenant z tożsamości, mTLS, zero retention danych w telemetrii i approval człowieka |
| 8 | Secure coding assistant dla przedsiębiorstw | Odczytuje repozytorium, tworzy poprawki i PR bez nieuprawnionych zmian | Default-deny, create-PR-only policy, signed task context i audyt każdej operacji |
| 9 | Agent supply chain i operations | Monitoruje zamówienia, generuje rekomendacje i przygotowuje ekscepcje | Separacja środowisk i dostawców, budżet, kill switch i compensation na błędach |
| 10 | Platforma wielu marek SaaS | Jeden gateway obsługuje wielu klientów i marki przy różnych politykach i cennikach | Tenant-aware configuration, RBAC, quota per plan, policy versioning i audyt cenowy |

## 8. Model warstwowy produktu

### Warstwa wejścia

- API REST lub BFF aplikacji.
- OAuth/OIDC albo JWT issuer.
- WAF i ograniczanie częstotliwości.
- Publiczne endpointy health.

### Warstwa kontroli

- Autentykacja i normalizacja identity.
- Tenant i agent policy context.
- Tool allowlist i permission resolution.
- Budżet, quota i concurrency.
- Cancel, retry i idempotency.

### Warstwa wykonawcza

- Task queue i Worker.
- Odizolowane narzędzia, adaptery i integracje.
- Bezpieczne poświadczenia krótkoterminowe.
- Mechanizmy rollback/compensation.

### Warstwa danych i zgodności

- PostgreSQL z tenant-aware schema i RLS.
- Obiektowe magazyny dokumentów.
- Immutable security audit.
- Dane retention i privacy controls.

### Warstwa operacyjna

- OpenTelemetry trace i correlated logs.
- Prometheus/SLO i alertowanie.
- Health checks i capacity metrics.
- Approved deployment i rollback pipeline.

## 9. Stan weryfikacji

**PASS — lokalna walidacja 26 grudnia 2026:**

- 50 testów Python/FastAPI + PostgreSQL/RLS + Redis/Worker przeszło.
- Gateway E2E tworzy task, podpisuje context, transakcyjnie zapisuje execution/outbox, a Worker odbiera przez Consumer Group i zapisuje `math.add(19,23) = 42`.
- Cross-tenant read zwraca 404; brak tool permission i cofnięta tenant policy blokują admission.
- Powtórzenie task/execution idempotency key nie tworzy drugiego execution; replay po settlement nie nalicza budżetu ponownie.
- RLS DELETE, brak tenant context i ograniczone Gateway/Worker roles są testowane na PostgreSQL 16.
- Compose oraz obrazy Gateway/Worker/test budują się; `pip-audit` nie wykrył znanych podatności w obrazie testowym.

**NOT RUN / DO POTWIERDZENIA:**

- Produkcyjne klucze/rotacja, rzeczywisty IdP i integracja secret managera.
- Fencing/lease, policy revocation fencing i failure injection w wielu Workerach.
- Zewnętrzny biznesowy handler; `math.add` jest czystym narzędziem demonstracyjnym.
- Pełne Kubernetes/RBAC/NetworkPolicy, OTEL/Prometheus/Grafana/Loki.
- Obciążenie produkcyjne, backup/restore, disaster recovery i zatwierdzone staging/production gates.

## 10. Rekomendowana droga wdrożeniowa

1. Zintegrować zarządzany IdP i bezpieczną rotację kluczy Ed25519.
2. Dodać fencing/lease oraz atomic policy-revocation checks dla execution.
3. Rozwinąć `math.add` w pierwszy zaakceptowany biznesowy handler z least-privilege credential.
4. Wydzielić durable Outbox Publisher, retry jitter/classification, DLQ replay i reconciler budżetu.
5. Dodać immutable audit, retencję i zatwierdzone backendy telemetry.
6. Zweryfikować Kubernetes hardening, obciążenie, backup/restore i disaster recovery.
7. Przejść wszystkie bramki SEC/REL/OBS/AUD oraz zatwierdzone staging/release przed GO.

## 11. Podsumowanie komercyjne

Agent Gateway P0 jest dobrym fundamentem dla platformy, która sprzedaje kontrolowane działania agentów AI jako usługę. Kluczowym atutem jest centralizacja policy, budżetu, anulowania i audytu zamiast rozproszenia tych mechanizmów w poszczególnych integracjach.

Obecna wersja jest jednak prototypem bezpieczeństwa i demonstracją P0, a nie gotową platformą enterprise. Produkt można komercjalizować dopiero po dodaniu trwałego storage, realnego workera, zarządzanej tożsamości, immutable audit, potwierdzonych granic tenantów i operacyjnego Kubernetes.
