# Agent Gateway P0 — mTLS test checklist (staging)

**Owner:** TBD | **Environment:** staging | **Change:** TBD | **Evidence:** TBD

## Preconditions

- [ ] Zatwierdzone CA i certyfikaty serwera/klienta dostarczone przez ExternalSecret/Secret; nigdy nie commituj ich do Git.
- [ ] SAN certyfikatu serwera pasuje do DNS Collectora; certyfikaty są ważne.
- [ ] Receiver wymaga certyfikatu klienta dla OTLP gRPC `4317` i HTTP `4318`.
- [ ] NetworkPolicy dopuszcza wyłącznie zatwierdzonych klientów i endpointy monitoringu.
- [ ] Testy negatywne wykonuj na izolowanych klientach testowych, nie na workloadach produkcyjnych.

## Testy pozytywne i negatywne

- [ ] **PASS autoryzowany klient:** zaufany certyfikat klienta i zaufana CA serwera pozwalają zestawić TLS i wysłać nieszkodliwy sample OTLP.
- [ ] **FAIL brak certyfikatu klienta:** połączenie/ingest odrzucone.
- [ ] **FAIL niezaufana CA klienta:** połączenie odrzucone.
- [ ] **FAIL wygasły certyfikat klienta:** połączenie odrzucone.
- [ ] **FAIL zła nazwa hosta serwera:** klient odrzuca certyfikat.
- [ ] **FAIL niezaufana CA serwera:** klient odrzuca certyfikat.
- [ ] **FAIL downgrade TLS:** wersje niższe niż skonfigurowane minimum są odrzucane.
- [ ] **PASS rotacja certyfikatu:** zatwierdzona rotacja nie powoduje nieautoryzowanego dostępu ani trwałej przerwy.
- [ ] **PASS izolacja sieci:** niezatwierdzony namespace/źródło nie łączy się z receiverami.
- [ ] **PASS audytowalność:** odrzucone handshake są obserwowalne bez logowania kluczy prywatnych lub poświadczeń.

## Kontrole niedestrukcyjne

```bash
# Replace with approved DNS and local certificate paths from secret mounts.
openssl s_client -connect otel-collector.observability.svc.cluster.local:4317 \
  -servername otel-collector.observability.svc.cluster.local \
  -CAfile /secure/ca.crt -cert /secure/client.crt -key /secure/client.key \
  -verify_return_error -brief </dev/null

# Negative test: omit client certificate; it must not authenticate an OTLP client.
openssl s_client -connect otel-collector.observability.svc.cluster.local:4317 \
  -servername otel-collector.observability.svc.cluster.local \
  -CAfile /secure/ca.crt -verify_return_error -brief </dev/null
```

`openssl s_client` sam nie dowodzi poprawnego uwierzytelnionego ingestu OTLP. Potwierdź export przez zaufanego klienta OTLP i liczniki Collectora. Niektóre stosy TLS zgłaszają błąd certyfikatu klienta dopiero po przesłaniu danych aplikacyjnych.

## Bramka wyjścia

- [ ] Wszystkie scenariusze pozytywne/negatywne mają logi i znaczniki czasu.
- [ ] Brak błędów P0; nieautoryzowany klient nie może wysłać telemetrii.
- [ ] Właściciel bezpieczeństwa zatwierdził wyniki; w przeciwnym razie **BLOCKED**.
