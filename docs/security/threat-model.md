# Agent Gateway - P0 Threat Model

## Cel

Model zagrożeń opisuje bezpieczne wykonanie zadań przez autonomiczne
agenty. Priorytetem jest niedopuszczenie do nieautoryzowanej operacji,
cross-tenant access, przekroczenia limitów i działania po anulowaniu.

## System i granice zaufania

```text
[Użytkownik/Agent]
       |
       | HTTPS + JWT
       v
[Gateway]
  Identity -> Tenant -> PEP -> Limits -> Audit
       |
       | Redis Streams + trace context
       v
[Python Worker]
       |
       | narzędzia i API zewnętrzne
       v
[PostgreSQL, Kubernetes, SaaS, sekrety]
```

Granice zaufania:

- klient -> Gateway,
- Gateway -> Redis,
- Redis -> Worker,
- Worker -> narzędzia,
- Worker/Gateway -> PostgreSQL,
- CICD/admin -> deployment,
- Gateway/Worker -> systemy telemetry i audytu.

## Analiza STRIDE

| Element | Spoofing | Tampering | Repudiation | Information Disclosure | DoS | Elevation of Privilege |
|---|---|---|---|---|---|---|
| API Gateway | Podrobiony JWT | Zmiana tenant/task context | Brak audytu żądań | Wyciek danych w odpowiedziach | Request flood | Brak authz |
| Redis Streams | Fałszywe zadanie | Mod. payloadu | Brak śledzenia eventów | Sekrety w payloadzie | Kolejka lag/flood | Worker odczytuje cudzy tenant |
| Worker | Podrobione task eventy | Zmiana state/task | Brak audytu wykonania | Dane innych tenantów | Infinite loop | Nadmierne RBAC/Kubernetes |
| Policy Engine | Zaufanie do lokalnej decyzji | Modyfikacja polityki | Brak wersji i autora decyzji | Wyciek polityk | Niedostępność silnika | Fail-open |
| PostgreSQL | Fałszywa identity | Zmiana cudzych danych | Brak śladu operacji | Cross-tenant SQL | Ciężkie zapytania | Obejście RLS |
| Telemetry | Podmiana trace | Usunięcie logów | Brak korelacji | Sekrety i tenant w etykietach | Kardynalność i retention | Nieograniczony eksport |
| Deployment | Nieautoryzowany deploy | Podmiana obrazu | Brak approval trail | Wycieki secretów | Nieograniczony runtime | Privileged container |

## Krytyczne scenariusze nadużyć

| ID | Zagrożenie | Kontrola | Test weryfikacyjny | Ryzyko rezydualne |
|---|---|---|---|---|
| TM-01 | Prompt injection nakazuje niedozwolone narzędzie | Tool Authorization + PEP default-deny | SEC-002; próba narzędzia spoza allowlist | Niska - zależność od jawnie autoryzowanych narzędzi |
| TM-02 | Agent A odczytuje lub zmienia zasób tenanta B | Tenant z JWT; query scope; RLS | SEC-003 | Niskie - błąd warstwy aplikacji może być ograniczony przez RLS |
| TM-03 | Agent wykonuje narzędzie bez autoryzacji | PEP przed każdym wykonaniem; worker-side enforcement | SEC-002, SEC-007 | Średnie - bezpiecznie tylko jeśli nie ma obejścia |
| TM-04 | Agent przekracza budżet tokenów | Atomowa rezerwacja, budżet i limity narzędzi | SEC-004 | Niskie |
| TM-05 | Agent wchodzi w nieskończoną pętlę | Execution timeout, tool count, concurrency limit | SEC-005 | Niskie |
| TM-06 | Worker zostaje przejęty | Non-root, minimalny SA/RBAC, read-only FS | Red-team worker/no admin Kubernetes | Średnie - kompromitacja zewnętrznego SaaS nadal możliwa |
| TM-07 | Nieautoryzowany deploy | Approval gate, signed image, CI policy | Security gate/release test | Średnie |
| TM-08 | Payload Redis prowadzi do cudzych operacji | Signed context lub enforce from trusted metadata; tenant verification | Cross-tenant, forgery and replay tests | Niskie |
| TM-09 | Po anulowaniu zadanie rozpoczyna kolejną operację | CANCEL_REQUESTED, worker pre-tool check | SEC-006 | Niskie |
| TM-10 | Ponowny dostarczenie narzędzia powtarza efekt | Idempotency key i idempotentny worker | REL-002 | Średnie dla operacji zewnętrznych |
| TM-11 | Policy Engine jest niedostępny | Fail closed; deny + audit | SEC-007 | Średnie - obowiązkowe ograniczenie dostępności |
| TM-12 | Telemetria ujawnia sekrety lub dane PII | Redaction, allowlist atrybutów, tenant-safe labels | OBS-001 i test payloadów | Średnie |

## Wymagania kontroli

### Identity i Authorization

- Tożsamość użytkownika i agenta pochodzi z walidowanego tokenu.
- Polityka stosuje default-deny.
- Agent nie może zmienić własnych uprawnień.
- `tenant_id` klienta nigdy nie jest źródłem autoryzacji.

### Policy Enforcement

- `ALLOW` albo `DENY` jest zwracane z numerem wersji polityki.
- Błąd, timeout lub niedostępność silnika skutkuje `DENY`.
- PEP obowiązkowo sprawdza każde narzędzie.
- Worker nie może uruchomić narzędzia bez pozytywnego wejścia PEP.

### Budget i Execution

- Rezerwacja budżetu i liczników jest atomowa.
- Maksymalny czas i liczba wywołań są egzekwowane po stronie Gateway i
  Workera.
- Limit współbieżności jest egzekwowany atomowo.

### Cancel i Retry

- Każde anulowanie tworzy audytowalne zdarzenie.
- Worker sprawdza stan przed każdym narzędziem.
- Zadanie w kolejce nie może zostać uruchomione po anulowaniu.
- Retries mają bezpieczną idempotencję.

## Rekomendowane ataki testowe

1. SEC-001: niepoprawny, wygasły, błędny issuer/audience JWT.
2. SEC-002: tool spoza allowedTools i deniedTools.
3. SEC-003: tenanta A próbuje odczytać i zmodyfikować zasób tenanta B.
4. SEC-004: równoległe wywołania przekraczające budżet i concurrency.
5. SEC-005: przekroczenie execution timeout.
6. SEC-006: cancel w stanie queued i running.
7. SEC-007: Policy Engine timeout/unavailable.
8. REL-001: restart Workera.
9. REL-002: wielokrotne dostarczenie tej samej wiadomości.
10. OBS-001: spójność trace gateway -> Redis -> worker.
11. AUD-001: kompletność i autentyczność security audit events.

## Kryteria zakończenia threat modeling

- Każde krytyczne zagrożenie ma przypisaną kontrolę.
- Każda kontrola ma test weryfikacyjny.
- Blockery P0 mają jawny owner i termin.
- Ryzyko rezydualne jest zaakceptowane przez właściciela produktu i
  Security/SRE przed Production Gate.
