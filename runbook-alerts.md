# Agent Gateway P0 — Alert Runbook

> Przykładowa procedura operacyjna. Klasyfikacje P0/P1 i progi wymagają zatwierdzenia. Nie zmieniaj produkcji ani nie wyłączaj kontroli bezpieczeństwa bez autoryzacji.

## Pierwsza reakcja

1. Zapisz nazwę alertu, środowisko, czas początku, wpływ, dashboardy, trace IDs i właściciela incydentu.
2. Sprawdź aktualność sygnałów (`up`, targets, stan Collectora) i porównaj logi, ślady, metryki oraz ostatnie wdrożenia.
3. Eskaluj P0 natychmiast zatwierdzonym kanałem on-call; P1 zgodnie z udokumentowaną ścieżką.
4. Użyj rollbacku, ograniczenia ruchu lub feature flag wyłącznie po autoryzacji i ocenie bezpieczeństwa. Nie używaj `git reset --hard`.
5. Zamknij incydent dopiero po odtworzeniu SLI, skasowaniu alertu, potwierdzeniu zdrowej telemetrii i zapisaniu dowodów.

## AgentGatewayTargetDown (proponowane P0)

- **Znaczenie:** `up{job="agent-gateway"} == 0` przez 2 minuty. Błąd scrape sam w sobie nie dowodzi niedostępności usługi.
- **Triage:** sprawdź Prometheus Targets, gotowość/restarty podów, Service/EndpointSlice, NetworkPolicy i dostęp Collectora.
- **Przykładowe odczyty:** `kubectl -n <namespace> get pods,svc,endpointslices`; `kubectl -n <namespace> describe pod <pod>`; `kubectl -n <namespace> logs <pod> --since=15m`.
- **Mitigacja:** przywróć łączność scrape lub zdrowie usługi zgodnie z dowodami; rollback tylko zatwierdzoną ścieżką.
- **Rozwiązanie:** scrape działa, niezależna sonda użytkowa potwierdza zdrowie i nie ma otwartego P0.

## AgentGatewayHigh5xxRate (proponowane P1)

- **Znaczenie:** przykładowy stosunek 5xx >5% przez 5 min przy minimalnym ruchu; próg niezatwierdzony.
- **Triage:** segmentuj według route/status, sprawdź błędy śladów, Redis/Postgres/provider, timeouty i ostatnie wydania.
- **Mitigacja:** zatwierdzony rollback, rate limit lub failover tylko jeśli nie narusza polityk bezpieczeństwa.
- **Rozwiązanie:** stosunek błędów spełnia zatwierdzony SLO i stabilny powrót jest udowodniony.

## AgentGatewayHighP95Latency (proponowane P1)

- **Znaczenie:** przykładowe p95 >2 s przez 10 min; wynik zależy od bucketów histogramu.
- **Triage:** porównaj p50/p95/p99, kolejkę, DB, Workera, CPU/pamięć i timeouty upstream.
- **Mitigacja:** skalowanie w zatwierdzonych limitach, izolacja wolnej zależności lub zatwierdzone load shedding.
- **Rozwiązanie:** latency SLI spełnia zatwierdzony cel przy reprezentatywnym ruchu.

## AgentGatewayWorkerFailures (proponowane P1)

- **Znaczenie:** przykładowe błędy Workera >0.1 zadań/s przez 10 min.
- **Triage:** sprawdź logi Workera, pending entries Redis Streams, retry/dead-letter, błędy PostgreSQL i wadliwe wiadomości.
- **Mitigacja:** zatrzymaj niebezpieczne pętle retry; kwarantannuj błędne zadania wyłącznie zatwierdzoną procedurą, zachowując idempotencję i audyt.
- **Rozwiązanie:** liczba błędów wróciła do normy, kolejka maleje, nie ma niewyjaśnionych utraconych zadań.

## AgentGatewayMetricsMissing (proponowane P1)

- **Znaczenie:** brak serii `agent_gateway_requests_total` przez 10 min; możliwy jest też brak ruchu lub zmiana nazwy metryki.
- **Triage:** sprawdź `/metrics`, receiver OTLP, pipeline Collectora, targets Prometheusa, nazwy metryk i kardynalność.
- **Mitigacja:** przywróć instrumentację/scrape bez wyłączania TLS ani omijania kontroli dostępu.
- **Rozwiązanie:** oczekiwane metryki są dostępne, a ich aktualność potwierdzona; nie uznawaj pustego query za zdrowie.

## Dowody po incydencie

Zapisz oś czasu, wpływ, przyczynę (podejrzaną/potwierdzoną), działania, zatwierdzenia, linki do dashboardów/śladów, wpływ na SLO, właścicieli i terminy działań następczych. Każdą weryfikację oznacz PASS / FAIL / NOT RUN; niewiadome nie są PASS.
