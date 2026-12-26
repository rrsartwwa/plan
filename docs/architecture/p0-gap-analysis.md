# Agent Gateway - P0 Gap Analysis

## Status

**Data audytu:** 2026-12-24  
**Zakres:** bieżące repozytorium `rrsartwwa/plan`  
**Status sprintu:** IN IMPLEMENTATION / PARTIALLY VERIFIED  
**Wynik:** utworzono minimalny punkt startowy Gateway P0 w Python/FastAPI

## Executive Summary

Repozytorium zawiera dokumenty architektoniczne i przykładowy kod usługi
uploadu dokumentów FastAPI. Nie znaleziono:

- implementacji Agent Gateway,
- Axum/Rust lub publicznych endpointów agenta,
- integracji Redis Streams,
- Workera Python,
- modelu zadań i polityk agentów,
- schematów PostgreSQL dla zadań, tenantów i agentów,
- mechanizmu uwierzytelniania i autoryzacji,
- konfiguracji Kubernetes,
- telemetry i audytu.

Poniższa analiza traktuje sprint jako potrzebę budowy minimalnej wersji P0,
a nie audytu tylko istniejącej implementacji.

## Repozytorium i publiczne punkty wejścia

| Źródło | Obecny stan | Znaleziony punkt wejścia |
|---|---|---|
| `plan.md` | Dokument architektoniczny i przykładowy kod | Przykładowe `POST /upload`, `GET /health` |
| `sclony.md` | Rozbudowany opis aplikacji prawnej | Brak działającego kodu usługi |
| `docs/` | Nieistniejący przed audytem | Dodane dokumenty P0 |
| Gateway | Nieobecny | Brak |

Przykładowy endpoint `/upload` nie zawiera tożsamości użytkownika ani
`tenant_id` i nie powinien być traktowany jako część Gateway do czasu
integracji i zastąpienia placeholderów implementacją kontrolowaną.

## Mapa przepływu danych

Na podstawie obecnych materiałów możliwy jest tylko prosty przepływ
dokumentów:

```text
Klient
  -> przykładowe FastAPI /upload
  -> MinIO/S3
  -> (TODO) PostgreSQL
  -> (TODO) kolejka do AI Analysis Service
```

Docelowy przepływ Agent Gateway wymagany do P0:

```text
Klient
  -> Gateway/HTTPS
  -> Authentication + Tenant Context
  -> Authorization + Policy Enforcement
  -> Budget/Rate/Concurrency checks
  -> Redis Streams
  -> Python Worker
  -> dozwolone narzędzia
  -> PostgreSQL / systemy zewnętrzne
```

Każdy przeskok na diagramie jest granicą zaufania i musi być
zaimplementowany z weryfikacją jednostronną lub dwustronną.

## Granice zaufania

1. **Internet -> Gateway**
   - Weryfikacja podpisu, issuer, audience i expiration JWT.
   - Wyprowadzenie `tenant_id` i uprawnień z zaufanej tożsamości.
   - Brak zaufania do `tenant_id` przekazanego przez klienta.

2. **Gateway -> Redis Streams**
   - Komunikat musi zawierać tenant, agent, task, trace i policy context.
   - Nie może zawierać sekretów lub surowych danych, które należy chronić
     poza kanałem.

3. **Redis Streams -> Worker**
   - Worker weryfikuje tenant i signed task context.
   - Worker nie może uzyskać dostępów przekraczających wymagania zadania.

4. **Worker -> narzędzia**
   - Wszystkie wywołania przechodzą przez Policy Enforcement Point.
   - Bezpośrednie wywołanie Workera jest niedopuszczalne jako obejście PEP.

5. **Gateway/Worker -> PostgreSQL**
   - Filtrowanie przez tenant na każdym zapytaniu.
   - RLS traktowane jako dodatkowe ograniczenie bazy, nie zastępstwo dla
     autoryzacji aplikacji.

6. **Deploy/CICD -> Kubernetes**
   - Wymagane approval gate i ograniczony dostęp do sekretów i RBAC.

## Istniejące mechanizmy i braki

| Kontrola | Stan | Działanie P0 |
|---|---|---|
| Uwierzytelnienie | Brak implementacji | Middleware JWT i wydanie zaufanej identity |
| Autoryzacja narzędzi | Brak | Default-deny i centralny PEP |
| Izolacja tenantów | Brak | Tenant z identity, filtracja i RLS |
| Budżet i limity | Brak | Atomowe rezerwacje i limity czasowe |
| Kill Switch | Brak | Stan cancel, propagacja i sprawdzenie przed narzędziem |
| Audit | Brak | Append-only/immutable security event log |
| Tracing | Brak | OTel przez HTTP, Redis i Worker |
| Kubernetes | Brak | SecurityContext, RBAC, NetworkPolicy i SA |
| Testy P0 | Brak | Testy auth, tenant, policy, reliability i observability |

## Rejestr blokujących luk

1. **P0-B1: brak wdrożenia Gateway** - nie można udowodnić autoryzacji ani
   egzekwowania polityk.
2. **P0-B2: brak tenant context** - nie ma źródła zaufanej izolacji.
3. **P0-B3: brak PEP** - operacje nie mają obowiązkowego punktu kontroli.
4. **P0-B4: brak kontrolowanego kanału Redis** - nie można ograniczyć ani
   audytować przekazywania zadań.
5. **P0-B5: brak kontrolek Workera** - możliwość obejścia autoryzacji i kill
   switcha.
6. **P0-B6: brak testów** - kryteria PASS nie mogą zostać zweryfikowane.
7. **P0-B7: brak konfiguracji Kubernetes** - runtime nie ma baseline
   bezpieczeństwa i ograniczenia dostępów.

## Publiczne endpointy do zaimplementowania

Minimalny kontrakt P0 powinien zostać zdefiniowany przed implementacją:

- `POST /tasks` - utworzenie zadania
- `GET /tasks/{task_id}` - odczyt własnego zadania
- `POST /tasks/{task_id}/cancel` - anulowanie własnego zadania lub przez
  uprawnionego administratora
- `POST /admin/tasks/{task_id}/cancel` - audytowane administracyjne
  anulowanie
- `GET /health/live` i `GET /health/ready`

Wszystkie endpointy oprócz świadomie publicznych endpointów zdrowotnych
muszą wymagać autoryzacji.

## PASS/FAIL dla AGW-001

- **PASS:** udokumentowany każdy publiczny punkt wejścia i granica zaufania.
- **NIEZWERYFIKOWANE:** wszystkie granice, ponieważ Agent Gateway nie istnieje.
- **Wymagane następnie:** AGW-002 przed implementacją kontroli.
