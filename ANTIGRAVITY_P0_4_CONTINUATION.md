# Antigravity: wznowienie Agent Gateway P0.4

**Data stanu:** 26.12.2026  
**Cel:** kontynuować implementację P0.4 od istniejącego stanu, bez powtarzania ukończonego P0.3.  
**Decyzja wdrożeniowa:** `PRODUCTION NO-GO` pozostaje bez zmian.

## 1. Zasady pracy

1. Przeczytaj `AGENTS.md`, `README.md`, `docs/security/threat-model.md` oraz ten dokument przed edycją.
2. Traktuj P0.4 jako lokalny integration scaffold, nie jako konfigurację produkcyjną.
3. Nie uruchamiaj `001_down.sql`–`005_down.sql` na bazie z danymi. Testuj DOWN wyłącznie na świeżej, tymczasowej bazie.
4. Nie wykonuj deploy, push, publikacji ani działań staging/production.
5. Nie dodawaj prywatnych kluczy, tokenów ani lokalnych haseł do repozytorium. Klucze testowe muszą być generowane ephemeral.
6. Nie włączaj handlerów zewnętrznych. Aktualne `math.add` jest czystym narzędziem testowym; nie ma targetu side-effect respektującego fencing.
7. Pracuj w jednym module naraz. Po każdej zmianie uruchom najwęższy test, następnie pełny zestaw gdy zmienia się kontrakt między komponentami.

## 2. Stan zweryfikowany

- FastAPI w `agent_gateway/` używa `PostgresGatewayStore` przy `GATEWAY_DATABASE_URL`; Gateway transakcyjnie zapisuje execution, Signed Task Context i Outbox.
- Gateway, Worker i Outbox Publisher mają osobne role DB w lokalnym Compose.
- `migrations/005_up.sql` dodaje Outbox lease/attempt/fencing fields, execution lease/fencing fields i fencing token na rezerwacji budżetu. `005_down.sql` jest wyłącznie kontrolowanym rollbackiem schematu.
- Dedykowany Publisher w `publisher/main.py` używa `FOR UPDATE SKIP LOCKED`, zatwierdza claim przed Redis I/O, stosuje lease/fencing przy finalizacji i retry z jitterem.
- Worker w `worker/main.py` pobiera execution lease, zwiększa fencing token i zapisuje wynik/budżet tylko przy zgodnym, aktywnym lease.
- Redis Streams pozostaje at-least-once. Duplikat po XADD przed finalizacją DB jest możliwy i musi być neutralizowany przez PostgreSQL idempotency.
- Ostatni pełny test run: **55 passed**, jeden warning deprecacyjny Starlette/httpx.
- Migration 005 UP, DOWN, UP została sprawdzona na tymczasowym PostgreSQL 16.
- `docker compose config --quiet` przechodzi.
- Wynik `docker compose build publisher worker` nie został potwierdzony; powtórz go.
- Testy i Publisher były uruchamiane w pytest process; osobny długowieczny Publisher service nie został jeszcze zweryfikowany jako proces działający obok Gateway/Workera.

## 3. Priorytet pierwszego wznowienia

### P0.4.1 Dokończyć weryfikację Publishera

Uruchom od repo root:

```bash
docker compose -f agent_gateway_p02/agent_gateway_p01/docker-compose.yml config --quiet
docker compose -f agent_gateway_p02/agent_gateway_p01/docker-compose.yml build publisher worker gateway
docker compose -f agent_gateway_p02/agent_gateway_p01/docker-compose.yml --profile test run --build --rm tests
```

Jeśli używasz `cd agent_gateway_p02/agent_gateway_p01`, pomiń `-f`. Po testach posprzątaj wyłącznie lokalny test stack poleceniem `docker compose down` w tym katalogu.

Dodaj/utrzymaj testy dla:

- dwóch Publisherów równolegle claimujących ten sam event: dokładnie jeden aktywny claim;
- awarii po XADD i przed DB finalization: duplikat jest możliwy, Worker wykonuje tylko jedno logiczne execution;
- Redis unavailable: Publisher zwalnia własny lease i zapisuje retry z backoff/jitter;
- próby przekraczające limit: Outbox trafia do `dead`, a recovery pozostawia audytowalny stan;
- restart Publishera: wygasły lease może być przejęty z wyższym fencing token.

Sprawdź, czy `dead` Outbox prowadzi do jednoznacznego stanu execution. Aktualnie Publisher nie ma prawa modyfikować `tool_executions`; brak Reconciliation Controller może pozostawić execution `PENDING`. Nie rozszerzaj po cichu grantów Publishera. Zaproponuj/zaimplementuj osobny, tenant-scoped reconciler albo jawnie raportuj blocker.

### P0.4.2 Domknąć token Workera w ścieżce błędu

Sprawdź `record_failure()` w `worker/main.py`. Obecnie aktualizuje execution po odczytaniu tokenu z DB, zamiast wymagać fencing tokenu otrzymanego przez bieżące przejęcie. Zmień kontrakt tak, by przekazywał `(worker_id, claimed_fencing_token)` i każda zmiana retry/FAILED wymagała:

```sql
WHERE tenant_id = $tenant
  AND task_id = $task
  AND id = $execution
  AND lease_owner = $worker
  AND fencing_token = $claimed_token
  AND lease_until > now()
```

Stary Worker ma dostać `rowcount = 0`, nie może zmienić statusu, wyniku, budżetu ani audit. Nie ufaj tylko `WORKER_ID`: każda replika musi mieć unikalną tożsamość procesu.

Dodaj failure-injection test: Worker A przejmuje execution, lease wygasa, Worker B przejmuje z tokenem N+1, a spóźniony wyjątek Worker A nie może zapisać RETRY_WAIT/FAILED ani rozliczyć budżetu.

### P0.4.3 Lease renewal i recovery

Obecny przykład `math.add` jest krótki i czysty, ale nie ma lease renewal. Przed dodaniem długiego handlera zaprojektuj heartbeat z warunkowym UPDATE po owner+token; utracony lease ma anulować dalsze wykonanie i uniemożliwić commit.

Testuj:

- Redis `XAUTOCLAIM` nie omija aktywnego execution lease;
- wygasły lease przechodzi do nowego ownera z tokenem większym od poprzedniego;
- restart po claim nie gubi execution;
- Worker A nie może zapisać wyniku, retry state ani budget po przejęciu przez B;
- execution w `RUNNING` z expired lease jest wykrywane po restarcie;
- tenant mismatch blokuje claim i finalization.

Nie utrzymuj transakcji PostgreSQL otwartej podczas długiego I/O. Żaden zewnętrzny handler nie może być dopuszczony, dopóki target API nie obsługuje idempotency/fencing albo nie istnieje jawny reconciliation flow dla wyniku nieznanego.

### P0.4.4 Reconciliation Controller

Dopiero po ustabilizowaniu Publisher/Worker dodaj kontroler, który okresowo wykrywa:

- Outbox `dead` z execution nadal `PENDING`;
- execution `RUNNING` z wygasłym lease;
- rezerwacje budżetu bez zgodnego aktywnego execution;
- execution terminal bez rozliczonego/zwolnionego budget reservation;
- niezgodne sumy `budget_reserved`, `budget_spent` i rezerwacji.

Każda naprawa musi być idempotentna, tenant-scoped, fenced i audytowana. Nie automatyzuj retry dla skutku zewnętrznego o nieznanym wyniku.

## 4. Kontrakty bezpieczeństwa

- PostgreSQL jest źródłem prawdy; Redis jest transportem.
- Gateway zapisuje execution, podpisany kontekst i Outbox w jednej transakcji.
- Redis zawiera tylko event/tenant/task/execution IDs, nie JWT, prompt ani sekrety.
- Worker czyta tenant z walidowanego kontekstu i zawsze ustawia tenant-local RLS context.
- Podpisany context nie jest samodzielną autoryzacją: Worker wiąże go z rekordem DB, aktualną polityką, cancel state, tool permissions i execution.
- RLS nie zastępuje grants. Gateway, Worker, Publisher i test admin pozostają różnymi rolami; brak `BYPASSRLS` dla ról runtime.
- Reuse `jti` przy recovery nie jest automatycznie replay attack; idempotency opiera się o execution ID, request hash, DB state i fencing.
- Nie wysyłaj `task_context` do Redis. Trzymaj kontekst w DB i weryfikuj go przy pobraniu execution.
- Publisher finalizuje wyłącznie po owner+fencing token i aktywnym lease. XADD może się powtórzyć.
- Nie loguj tokenów, kluczy, pełnych promptów ani danych wrażliwych.

## 5. Kryteria akceptacji

P0.4 może być oznaczony jako lokalnie integration-tested dopiero, gdy:

- pełny zestaw przechodzi na świeżym PostgreSQL 16 + Redis 7;
- Publisher działa jako osobny proces i dwa procesy są przetestowane współbieżnie;
- Redis outage, crash po XADD, crash po claim i XAUTOCLAIM są objęte failure-injection;
- stale Publisher/Worker nie może finalizować, retry’ować ani zmieniać budżetu;
- wszystkie query i testy są tenant-scoped, a RLS DELETE ma odrębną testową rolę;
- `pip-audit`, obrazy i Compose są zweryfikowane i opisane z wynikami;
- wszystkie NOT RUN / blockers pozostają jawne.

To nie oznacza Production GO. Produkcja nadal wymaga IdP/key rotation, lease renewal, reconciler, realnych handlerów z bezpiecznym side-effect contract, immutable audit, OTEL/Prometheus, Kubernetes hardening, load, backup/restore i DR.

## 6. Oczekiwany raport Antigravity

Na końcu zgłoś:

```text
Zakres:
Zmienione pliki:
Migracje UP/DOWN: PASS | FAIL | NOT RUN
Publisher tests: PASS | FAIL | NOT RUN
Worker fencing/recovery: PASS | FAIL | NOT RUN
Tenant/RLS: PASS | FAIL | NOT RUN
Pełna integracja: PASS | FAIL | NOT RUN
Build images / dependency audit: PASS | FAIL | NOT RUN
P0 blockers:
Ryzyka / ograniczenia:
Production gate: NO-GO | GO (GO wymaga jawnych dowodów wszystkich release gates)
```
