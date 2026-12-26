# Agent Gateway P0 — staging deployment checklist

**Environment:** staging | **Owner:** TBD | **Change ID:** TBD | **Approval:** TBD

> Nie wdrażaj produkcji na podstawie samego parsowania YAML. Oznacz każdy punkt PASS / FAIL / NOT RUN i dołącz dowód.

## A. Przed wdrożeniem

- [ ] Potwierdź repozytorium, obrazy/digests, wersje, change ticket, właścicieli i zatwierdzony namespace staging.
- [ ] Zweryfikuj `AGENTS.md`, ADR-y, threat model, rollback i kontakty incydentowe.
- [ ] Uruchom dependency audit, SBOM i weryfikację podpisu obrazów; zapisz dowody.
- [ ] Sprawdź Kubernetes RBAC, Pod Security, limity zasobów, NetworkPolicy i egress.
- [ ] Dostarcz certyfikat/klucz serwera i CA klientów przez zatwierdzony secret controller; sprawdź SAN, ważność i rotację.
- [ ] Potwierdź, że sekrety i wrażliwe payloady telemetryczne nie trafiły do Git.
- [ ] Zatwierdź backendy śladów/logów; `debug` exporter nie może otrzymywać danych wrażliwych.

## B. Walidacja statyczna

- [ ] `promtool check rules prometheus-alerts.yaml` kończy się kodem 0.
- [ ] `promtool test rules prometheus-alerts.test.yaml` kończy się kodem 0 (pięć scenariuszy).
- [ ] `otelcol-contrib validate --config=otel-collector.yaml` kończy się kodem 0 dla przypiętej dystrybucji.
- [ ] Zweryfikuj Helm/manifests zatwierdzonymi narzędziami projektu.
- [ ] Potwierdź, że rzeczywiste nazwy metryk, etykiety, buckety histogramu i scrape `job` odpowiadają regułom.

## C. Wdrożenie staging

- [ ] Wdrażaj wyłącznie zatwierdzonym pipeline CI/CD dla staging.
- [ ] Potwierdź gotowość podów Collectora; receiverów nie wystawiaj poza zatwierdzoną sieć.
- [ ] Potwierdź test mTLS pozytywny (autoryzowany klient) i negatywne (brak certyfikatu, błędna CA, certyfikat wygasły).
- [ ] Potwierdź scrape `9464` przez ograniczoną sieć i zdrowy target Prometheusa.
- [ ] Potwierdź propagację trace Axum → Redis Streams → Python Worker, jeśli te komponenty są wdrożone.
- [ ] Potwierdź, że logi/ślady nie zawierają sekretów, surowych poświadczeń ani wrażliwych promptów.
- [ ] Potwierdź dashboard Grafana, routing Alertmanager i powiadomienia on-call w staging.

## D. Ćwiczenia alertów

- [ ] TargetDown: kontrolowane przerwanie scrape wyzwala alert, a przywrócenie go czyści.
- [ ] High5xxRate: syntetyczny ruch 5xx wyzwala alert bez wpływu na zewnętrznych użytkowników.
- [ ] HighP95Latency: syntetyczne opóźnienie wyzwala alert i czyści go po odzyskaniu.
- [ ] WorkerFailures: syntetyczne błędy zadań wyzwalają alert i są sprzątane idempotentnie.
- [ ] MetricsMissing: kontrolowana przerwa instrumentacji wyzwala alert i czyści go po naprawie.
- [ ] Każde ćwiczenie ma właściciela, czas, dowody i odnośnik do `runbook-alerts.md`.

## E. Kryteria wyjścia

- [ ] Brak otwartych P0 bezpieczeństwa, dostępności lub telemetrii.
- [ ] Wszystkie kontrole mają dowody; FAIL i NOT RUN są jawne.
- [ ] Akceptacja staging przez właścicieli platformy, bezpieczeństwa i usługi.
- [ ] Zatwierdzona ścieżka rollbacku przećwiczona; promocja produkcyjna wymaga osobnej zgody.

## F. Dodatkowe bramki

- [ ] Uzupełnij [MTLS-TEST-CHECKLIST.md](./MTLS-TEST-CHECKLIST.md).
- [ ] Przećwicz [STAGING-ROLLBACK.md](./STAGING-ROLLBACK.md) względem znanego dobrego wydania staging.
- [ ] Workflow GitHub Actions przechodzi na PR z zatwierdzonymi i niezmiennymi referencjami narzędzi.
- [ ] Przejrzyj [CI-SECRETS.md](./CI-SECRETS.md); workflow walidacyjny PR nie potrzebuje poświadczeń klastra.
- [ ] Trivy vulnerability/secret/misconfiguration scan przechodzi zgodnie z zatwierdzoną polityką.
- [ ] Uruchom `staging-rollback-test.sh` tylko w autoryzowanym kontekście staging; to preflight read-only, nie rollback.

## Rejestr wykonania

| Kontrola | Status: PASS / FAIL / NOT RUN / BLOCKED | Dowód / właściciel |
| --- | --- | --- |
| Walidacja YAML |  |  |
| Prometheus rules |  |  |
| Prometheus synthetic tests |  |  |
| Collector config |  |  |
| mTLS handshake |  |  |
| Staging deployment |  |  |
| Production readiness |  |  |

Brak dowodu oznacza NOT RUN, nie PASS.
