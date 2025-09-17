Specyfikacja Projektu: Internetowa Kancelaria Prawna (AtomAI.pl)
Architektura Projektu (architektura.md)
1. Ogólna Architektura
Projekt będzie oparty na architekturze mikroserwisów, co pozwoli na skalowalność, elastyczność i łatwość w utrzymaniu. Komunikacja między mikroserwisami będzie odbywać się za pomocą kolejek komunikatów (np. RabbitMQ/Kafka) lub API RESTful. Frontend będzie stanowić niezależną aplikację.
code
Mermaid
graph TD
    A[Klient / Użytkownik] --> B(Frontend - Next.js/Shadcn UI)
    B --> C(API Gateway)
    C --> D(Auth Service - Python/FastAPI)
    C --> E(User Management Service - Python/FastAPI)
    C --> F(Document Upload Service - Python/FastAPI)
    C --> G(AI Analysis Service - Python/FastAPI)
    C --> H(Document Generation Service - Python/FastAPI)
    C --> I(Payment Service - Python/FastAPI)
    C --> J(Notification Service - Python/FastAPI)
    C --> K(Operator Panel Service - Python/FastAPI)
    D --> L(PostgreSQL Database)
    E --> L
    F --> M(Object Storage - S3/MinIO)
    G --> N(AI/ML Models - spaCy/Transformers/Custom)
    H --> M
    I --> O(Payment Gateway API - e.g., Autopay)
    J --> P(Email/SMS Provider)
    K --> L
    K --> M
    K --> N
    K --> P
2. Elementy Back-end (Python/FastAPI)
a. Podstawowe Usługi:
Auth Service:
Rejestracja/Logowanie (Social Media, Google, Email/SMS z kodem)
Zarządzanie sesjami (JWT)
Resetowanie hasła
User Management Service:
Profile użytkowników (dane osobowe, historia spraw)
Zarządzanie subskrypcjami/pakietami
Ustawienia konta
Document Upload Service:
Przyjmowanie plików (PDF, JPG, PNG) z walidacją rozmiaru i formatu.
Przechowywanie plików w Object Storage (S3-compatible).
Generowanie podglądów/miniautur.
AI Analysis Service:
OCR (Optical Character Recognition) dla przesłanych dokumentów.
Ekstrakcja kluczowych informacji prawnych z tekstu (NER, klasyfikacja tekstu).
Analiza zgodności/niezgodności z kontekstem użytkownika.
Sugestie pism prawnych na podstawie analizy.
Document Generation Service:
Generowanie spersonalizowanych pism prawnych na podstawie szablonów i danych z analizy.
Wsparcie dla różnych typów pism (skargi, pozwy, wezwania, uchylenia itp.).
Eksport do PDF.
Payment Service:
Integracja z bramkami płatności (Autopay, BLIK, karty, przelewy).
Zarządzanie transakcjami, historią płatności.
Obsługa różnych opcji płatności (analiza standardowa/priorytetowa, pakiety, abonamenty).
Notification Service:
Wysyłanie powiadomień email/SMS (o gotowej analizie, realizacji płatności, statusie sprawy).
Wiadomości wewnętrzne w panelu użytkownika.
Operator Panel Service:
Interfejs dla operatorów do zarządzania sprawami.
Podgląd wgranych dokumentów i analiz.
Możliwość ręcznej weryfikacji i edycji analiz.
Generowanie i wystawianie pism klientom.
Komunikacja z klientami (np. prośby o lepsze skany).
Zarządzanie szablonami pism.
b. Bazy Danych:
PostgreSQL: Główna baza danych dla danych użytkowników, spraw, transakcji, metadanych dokumentów, logów.
Schema:
users: id, email, password_hash, role, created_at, updated_at
cases: id, user_id, name, status, created_at, updated_at
documents: id, case_id, type, filename, storage_url, uploaded_at, status, content_text (po OCR)
analyses: id, document_id, result_json, suggested_letters_json, created_at
letters: id, analysis_id, type, price, generated_url, status, purchased_at
transactions: id, user_id, amount, currency, status, payment_gateway_id, created_at
notifications: id, user_id, type, message, is_read, created_at
operators: id, email, password_hash, role
operator_actions: id, operator_id, case_id, action, timestamp
Redis (cache/queues): Do przechowywania tymczasowych danych, sesji, kolejek zadań (np. dla OCR/AI).
c. Kolejki Komunikatów (RabbitMQ/Kafka):
Do asynchronicznej komunikacji między mikroserwisami (np. po załadowaniu dokumentu, wysyłane jest zdarzenie do AI Analysis Service).
d. Object Storage (S3/MinIO):
Do przechowywania oryginalnych i przetworzonych dokumentów.
3. Elementy Front-end (Next.js/Shadcn UI)
a. Strona Główna:
Opis usługi, zalety, jak to działa, cennik.
CTA: "Zamów analizę i pismo".
Przykładowy dokument/analiza.
Integracja z systemami płatności (ikony).
b. Proces Zamawiania Analizy/Pisma:
Krok 1: Wgranie pisma do analizy.
Drag-and-drop obszar, przycisk do wyboru pliku.
Możliwość robienia zdjęć (telefonem).
Obsługa PDF, JPG, PNG.
Walidacja rozmiaru/ilości plików.
Krok 2: Opis czego oczekuje użytkownik.
Pole tekstowe na kontekst (zgadza się/nie zgadza, dlaczego).
Podpowiedzi, aby wydobyć jak najwięcej informacji.
Możliwość nagrania opisu głosowego (do 2 minut, transkrypcja w tle).
Krok 3: Wybór opcji analizy i płatność.
Prezentacja pakietów: Standard, Priorytetowa, Premium (z różnymi cenami, czasami realizacji, zakresem).
Opcje płatności (karta, BLIK, przelew, Google Pay, Apple Pay).
Formularz danych do faktury (konsument/przedsiębiorca).
Zaznaczenie zgód (OWU, RODO).
c. Konto Użytkownika ("Moje Sprawy"):
Historia Spraw:
Lista spraw z możliwością nadawania własnych nazw.
Status sprawy (w toku, gotowa, zakończona).
Podgląd wgranych pism.
Podgląd analizy (możliwość udostępniania częściowo z opcją płatności za pełny dostęp).
Kafelki z sugerowanymi pismami do kupienia po analizie (z cenami, malejącymi przy kolejnych zakupach).
Możliwość dodania odpowiedzi od sądu/komornika do istniejącej sprawy.
Przycisk "Dodaj Nową Sprawę" do wgrania kolejnego pisma.
Analiza Pisma / Pismo:
Wyświetlanie treści analizy i pism.
Przestrzeń na komentarze użytkownika.
Opcja pobierania zakupionych pism.
d. Strony Informacyjne:
O nas, Jak to działa, Cennik.
Regulamin, RODO, Odpowiedzialność.
e. Powiadomienia:
Informacje o statusie zamówienia, gotowej analizie, wysłaniu pism.
4. Technologiczny Stack
Back-end: Python, FastAPI, Pydantic, SQLAlchemy, Celery (dla zadań asynchronicznych), RabbitMQ/Kafka.
Front-end: Next.js (React), TypeScript, Shadcn UI, Tailwind CSS.
Bazy Danych: PostgreSQL, Redis.
Object Storage: MinIO (lokalnie/chmurowo) lub AWS S3.
AI/ML: spaCy, Transformers (Hugging Face), scikit-learn (do customowych modeli), Tesseract (OCR).
Deployment: Docker, Kubernetes (opcjonalnie), Vercel (dla Frontendu), chmura (AWS/GCP/Azure).
5. Skórki i Domeny (Multibranding)
System będzie wspierał różne "skórki" (frontendy) pod różnymi domenami (pismoodkomornika.pl, pismzsadu.pl, atomai.pl, Kancelaria X).
Back-end będzie działał jako wspólny silnik, a konfiguracja (ceny, pakiety, branding) będzie zarządzana per domena/marka.
Plan Realizacji Projektu (plan.md)
Faza 1: Architektura i MVP (Miesiące 1-2)
Definicja Szczegółowych Wymagań:
Uszczegółowienie user stories dla każdej funkcji.
Stworzenie mockups/wireframes dla wszystkich kluczowych ekranów.
Ustanowienie Podstawowej Architektury:
Konfiguracja środowiska deweloperskiego (Docker, Git).
Implementacja baz danych (PostgreSQL, Redis).
Konfiguracja API Gateway (np. Nginx/Traefik).
Implementacja Back-endu (MVP):
Auth Service: Rejestracja/Logowanie (email/hasło), JWT.
User Management Service: Podstawowy profil użytkownika.
Document Upload Service: Upload plików do Object Storage.
Payment Service: Podstawowa integracja z jedną bramką płatności.
Core AI Analysis Service (Placeholder): Prosty OCR i identyfikacja typu dokumentu.
Implementacja Front-endu (MVP):
Strona główna z cennikiem i CTA.
Prosty formularz uploadu dokumentu.
Strona płatności z podstawowymi opcjami.
Minimalne konto użytkownika z listą spraw.
Faza 2: Rozwój Funkcjonalności (Miesiące 3-6)
Rozbudowa Back-endu:
Auth Service: Dodanie Social Media / Google / SMS login.
AI Analysis Service:
Zaawansowany OCR.
Ekstrakcja kluczowych danych (NER) dla pism prawnych.
Implementacja logiki analizy kontekstu użytkownika i sugestii pism.
Wykorzystanie kolejek komunikatów dla zadań asynchronicznych (Celery).
Document Generation Service:
Stworzenie szablonów pism.
Generowanie PDF z pism.
Notification Service: Implementacja powiadomień email.
Operator Panel Service: Podstawowy interfejs dla operatorów do przeglądania spraw i statusów.
Rozbudowa Front-endu:
Udoskonalenie procesu zamawiania (krok 1 i 2).
Pełne konto użytkownika z historią spraw, podglądem analiz, kafelkami sugerowanych pism.
Implementacja możliwości dodawania odpowiedzi do spraw.
Wdrożenie Shadcn UI dla spójnego wyglądu.
Integracje:
Pełna integracja z wybranymi bramkami płatności.
Integracja z dostawcami email/SMS.
Faza 3: Testowanie i Optymalizacja (Miesiące 7-8)
Testy Jednostkowe i Integracyjne: Pokrycie kodu testami.
Testy Systemowe: Sprawdzenie działania wszystkich modułów razem.
Testy Wydajnościowe: Obciążenie systemu, optymalizacja zapytań do bazy danych.
Testy Bezpieczeństwa: Weryfikacja podatności.
Testy Użyteczności (UX): Zbieranie feedbacku od użytkowników.
Optymalizacja AI/ML: Dalsze dopracowywanie modeli, poprawa dokładności analizy.
Refaktoryzacja Kodu: Poprawa czystości i utrzymywalności kodu.
Wdrożenie Skórek/Multibrandingu: Konfiguracja dla różnych domen i cenników.
Faza 4: Wdrożenie i Monitoring (Miesiąc 9+)
Przygotowanie do Produkcji:
Konfiguracja środowiska produkcyjnego.
Wdrożenie ciągłej integracji/ciągłego wdrażania (CI/CD).
Wdrożenie Publiczne: Launch platformy.
Monitoring:
Narzędzia do monitorowania wydajności (APM).
Logowanie błędów.
Zbieranie metryk użytkowania.
Utrzymanie i Rozwój:
Regularne aktualizacje i poprawki.
Zbieranie feedbacku od użytkowników i operatorów.
Implementacja nowych funkcjonalności i ulepszeń.
Przykładowy Kod (kod.md)
Poniżej przedstawiam przykładowy fragment kodu dla usługi API w FastAPI (Python) oraz komponentu frontendowego w Next.js/Shadcn UI.
Back-end (Python/FastAPI) - document_upload_service.py
code
Python
# main.py - główna aplikacja FastAPI dla Document Upload Service

from fastapi import FastAPI, UploadFile, File, HTTPException, Depends, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from typing import List
import os
import uuid
import boto3 # Dla S3/MinIO
from botocore.exceptions import ClientError
from datetime import datetime

# --- Konfiguracja ---
# W rzeczywistej aplikacji te wartości byłyby w zmiennych środowiskowych
S3_ENDPOINT_URL = os.getenv("S3_ENDPOINT_URL", "http://localhost:9000") # MinIO
S3_ACCESS_KEY = os.getenv("S3_ACCESS_KEY", "minioadmin")
S3_SECRET_KEY = os.getenv("S3_SECRET_KEY", "minioadmin")
S3_BUCKET_NAME = os.getenv("S3_BUCKET_NAME", "documents")
MAX_FILE_SIZE_MB = 10
ALLOWED_EXTENSIONS = ["pdf", "jpg", "jpeg", "png"]

app = FastAPI(
    title="Document Upload Service",
    description="API for handling document uploads and storage.",
    version="1.0.0"
)

# Inicjalizacja klienta S3
s3_client = boto3.client(
    "s3",
    endpoint_url=S3_ENDPOINT_URL,
    aws_access_key_id=S3_ACCESS_KEY,
    aws_secret_access_key=S3_SECRET_KEY
)

# Pydantic models for request/response validation
class UploadResponse(BaseModel):
    document_id: str = Field(..., example="a1b2c3d4-e5f6-7890-1234-567890abcdef")
    filename: str = Field(..., example="my_legal_letter.pdf")
    storage_url: str = Field(..., example="http://localhost:9000/documents/a1b2c3d4-e5f6-7890-1234-567890abcdef.pdf")
    message: str = Field(..., example="Document uploaded successfully.")

class ErrorResponse(BaseModel):
    detail: str = Field(..., example="Invalid file type.")

# --- Helper Functions ---
def create_s3_bucket_if_not_exists():
    try:
        s3_client.head_bucket(Bucket=S3_BUCKET_NAME)
    except ClientError as e:
        error_code = e.response['Error']['Code']
        if error_code == '404':
            s3_client.create_bucket(Bucket=S3_BUCKET_NAME)
            print(f"Bucket '{S3_BUCKET_NAME}' created.")
        else:
            raise

@app.on_event("startup")
async def startup_event():
    create_s3_bucket_if_not_exists()

# --- API Endpoints ---
@app.post(
    "/upload",
    response_model=UploadResponse,
    status_code=status.HTTP_201_CREATED,
    responses={400: {"model": ErrorResponse}}
)
async def upload_document(
    file: UploadFile = File(...)
):
    """
    Uploads a document for analysis.
    Supports PDF, JPG, PNG files.
    """
    file_extension = file.filename.split(".")[-1].lower()
    if file_extension not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid file type. Allowed types: {', '.join(ALLOWED_EXTENSIONS)}"
        )

    if file.size > MAX_FILE_SIZE_MB * 1024 * 1024:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"File too large. Max size: {MAX_FILE_SIZE_MB}MB"
        )

    document_id = str(uuid.uuid4())
    object_name = f"{document_id}.{file_extension}"
    
    try:
        # Read file content in chunks
        file_content = await file.read()
        s3_client.put_object(Bucket=S3_BUCKET_NAME, Key=object_name, Body=file_content, ContentType=file.content_type)
        
        storage_url = f"{S3_ENDPOINT_URL}/{S3_BUCKET_NAME}/{object_name}"

        # TODO: Zapisz metadane dokumentu do PostgreSQL
        # np. db.save_document(document_id, user_id, file.filename, storage_url, file.content_type)

        # TODO: Wyślij zdarzenie do kolejki komunikatów dla AI Analysis Service
        # np. await message_queue.publish({"document_id": document_id, "storage_url": storage_url, "user_id": user_id})

        return UploadResponse(
            document_id=document_id,
            filename=file.filename,
            storage_url=storage_url,
            message="Document uploaded successfully."
        )
    except ClientError as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to upload file to storage: {e}"
        )
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"An unexpected error occurred: {e}"
        )

@app.get("/health")
async def health_check():
    """Health check endpoint."""
    return {"status": "ok"}

# Example of a protected endpoint (requires authentication)
# from auth_service import get_current_user # Przykład zależności
# @app.post("/protected_upload")
# async def protected_upload_document(
#     file: UploadFile = File(...),
#     current_user: dict = Depends(get_current_user) # Zależność od serwisu autentykacji
# ):
#     # Logic for protected upload
#     pass

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8001)
Front-end (Next.js/Shadcn UI) - components/document-upload-form.tsx
code
TypeScript
// components/document-upload-form.tsx
"use client";

import { useState, useCallback } from "react";
import { useDropzone } from "react-dropzone";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { Label } from "@/components/ui/label";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { useToast } from "@/components/ui/use-toast";
import { Loader2, UploadCloud, FileText, Mic } from "lucide-react";

interface DocumentUploadFormProps {
  onUploadSuccess: (data: any) => void;
}

export function DocumentUploadForm({ onUploadSuccess }: DocumentUploadFormProps) {
  const [file, setFile] = useState<File | null>(null);
  const [context, setContext] = useState<string>("");
  const [isLoading, setIsLoading] = useState<boolean>(false);
  const { toast } = useToast();

  const onDrop = useCallback((acceptedFiles: File[]) => {
    if (acceptedFiles.length > 0) {
      const uploadedFile = acceptedFiles[0];
      const allowedTypes = ["application/pdf", "image/jpeg", "image/png"];
      const maxSizeMb = 10; // Max 10MB

      if (!allowedTypes.includes(uploadedFile.type)) {
        toast({
          title: "Błąd pliku",
          description: "Dozwolone formaty: PDF, JPG, PNG.",
          variant: "destructive",
        });
        return;
      }

      if (uploadedFile.size > maxSizeMb * 1024 * 1024) {
        toast({
          title: "Błąd pliku",
          description: `Plik jest za duży. Maksymalny rozmiar: ${maxSizeMb}MB.`,
          variant: "destructive",
        });
        return;
      }

      setFile(uploadedFile);
      toast({
        title: "Plik dodany",
        description: `Gotowy do wysłania: ${uploadedFile.name}`,
      });
    }
  }, [toast]);

  const { getRootProps, getInputProps, isDragActive } = useDropzone({ onDrop });

  const handleSubmit = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!file) {
      toast({
        title: "Brak pliku",
        description: "Proszę przeciągnąć lub wybrać plik.",
        variant: "destructive",
      });
      return;
    }

    setIsLoading(true);
    const formData = new FormData();
    formData.append("file", file);
    // Możesz również dodać context, jeśli backend będzie go przetwarzał w tym samym endpointcie
    // formData.append("context", context); 

    try {
      const response = await fetch("http://localhost:8001/upload", { // Adres URL Document Upload Service
        method: "POST",
        body: formData,
      });

      if (!response.ok) {
        const errorData = await response.json();
        throw new Error(errorData.detail || "Wystąpił błąd podczas przesyłania.");
      }

      const data = await response.json();
      toast({
        title: "Sukces!",
        description: "Dokument został pomyślnie przesłany.",
      });
      onUploadSuccess(data); // Przekazanie danych o wgranym dokumencie
      setFile(null); // Reset formularza
      setContext("");
    } catch (error: any) {
      console.error("Upload error:", error);
      toast({
        title: "Błąd przesyłania",
        description: error.message || "Nie udało się przesłać dokumentu.",
        variant: "destructive",
      });
    } finally {
      setIsLoading(false);
    }
  };

  return (
    <Card className="w-full max-w-2xl mx-auto">
      <CardHeader>
        <CardTitle>Wgraj pismo do analizy</CardTitle>
        <CardDescription>
          Krok 1: Prześlij dokument. Krok 2: Opisz swoje oczekiwania.
        </CardDescription>
      </CardHeader>
      <CardContent>
        <form onSubmit={handleSubmit} className="space-y-6">
          <div
            {...getRootProps()}
            className="flex flex-col items-center justify-center p-6 border-2 border-dashed rounded-lg cursor-pointer hover:border-primary transition-colors h-48"
          >
            <input {...getInputProps()} />
            {isDragActive ? (
              <p className="text-muted-foreground">Upuść plik tutaj...</p>
            ) : file ? (
              <div className="flex items-center space-x-2 text-primary">
                <FileText className="h-6 w-6" />
                <span>{file.name}</span>
              </div>
            ) : (
              <div className="flex flex-col items-center gap-2">
                <UploadCloud className="h-10 w-10 text-muted-foreground" />
                <p className="text-muted-foreground text-center">
                  Upuść plik tutaj lub <span className="text-primary font-medium">kliknij, aby wybrać</span>
                </p>
                <span className="text-sm text-muted-foreground">PDF, JPG, PNG (maks. 10MB)</span>
              </div>
            )}
          </div>

          <div className="flex flex-col space-y-2">
            <Label htmlFor="context">Opisz, czego oczekujesz od analizy:</Label>
            <Textarea
              id="context"
              placeholder="Np. 'Otrzymałem pismo od komornika i nie zgadzam się z kwotą, którą mi naliczono. Chciałbym to zakwestionować.'"
              value={context}
              onChange={(e) => setContext(e.target.value)}
              rows={5}
            />
            <p className="text-sm text-muted-foreground">
              Wpisz, czy zgadzasz się z treścią pisma i dlaczego.
            </p>
          </div>

          <div className="flex items-center gap-2">
            <Button type="button" variant="outline" className="flex-1">
              <Mic className="h-4 w-4 mr-2" /> Nagraj opis (do 2 minut)
            </Button>
            <Button type="submit" className="flex-1" disabled={isLoading || !file}>
              {isLoading && <Loader2 className="mr-2 h-4 w-4 animate-spin" />}
              {isLoading ? "Przesyłanie..." : "Wgraj i kontynuuj"}
            </Button>
          </div>
        </form>
      </CardContent>
    </Card>
  );
}
Komendy Deweloperskie (komendy.md)
1. Ogólne Komendy
Klonowanie Repozytorium:
code
Bash
git clone [URL_REPOZYTORIUM]
cd atomai-project
Aktualizacja zależności:
code
Bash
# W katalogu back-endu
pip install -r requirements.txt
# W katalogu front-endu
npm install
Uruchamianie środowiska lokalnego (Docker Compose):
code
Bash
docker-compose up --build -d
Po uruchomieniu:
FastAPI services: http://localhost:8001, http://localhost:8002, etc.
Next.js frontend: http://localhost:3000
MinIO: http://localhost:9000 (user: minioadmin, pass: minioadmin)
PostgreSQL: localhost:5432
RabbitMQ: localhost:5672 (management UI: http://localhost:15672 user: guest, pass: guest)
Zatrzymywanie środowiska lokalnego:
code
Bash
docker-compose down
Czyszczenie środowiska (usunięcie woluminów danych):
code
Bash
docker-compose down -v
2. Komendy Back-end (Python/FastAPI)
Instalacja zależności (w wirtualnym środowisku):
code
Bash
python -m venv .venv
source .venv/bin/activate  # Linux/macOS
# .venv\Scripts\activate  # Windows
pip install -r requirements.txt
Uruchamianie serwisu lokalnie (pojedynczy serwis, bez Dockera):
code
Bash
# Przykład dla Document Upload Service
uvicorn main:app --reload --host 0.0.0.0 --port 8001
Dla innych serwisów należy zmienić port i nazwę modułu (np. auth_service:app).
Uruchamianie zadań Celery (w osobnym terminalu, po uruchomieniu RabbitMQ):
code
Bash
celery -A your_app_module.celery_worker worker --loglevel=info
Migracje bazy danych (Alembic):
code
Bash
alembic revision --autogenerate -m "Initial migration"
alembic upgrade head
Uruchamianie testów:
code
Bash
pytest
3. Komendy Front-end (Next.js/Shadcn UI)
Instalacja zależności:
code
Bash
npm install
# lub
yarn install
Uruchamianie serwera deweloperskiego:
code
Bash
npm run dev
# lub
yarn dev
Budowanie aplikacji do produkcji:
code
Bash
npm run build
# lub
yarn build
Uruchamianie zbudowanej aplikacji:
code
Bash
npm start
# lub
yarn start
Konfiguracja Shadcn UI (przy pierwszym uruchomieniu lub zmianach):
code
Bash
npx shadcn-ui@latest init
npx shadcn-ui@latest add button # przykład dodawania komponentu
Uruchamianie testów (jeśli zaimplementowano):
code
Bash
npm test
Lintowanie kodu:
code
Bash
npm run lint
4. Komendy AI/ML (jeśli wymagają osobnych środowisk)
Instalacja bibliotek AI:
code
Bash
pip install spacy transformers scikit-learn pytesseract
python -m spacy download pl_core_news_sm # Pobranie polskiego modelu spaCy
Uruchamianie serwera dla modeli AI (jeśli oddzielny serwis):
code
Bash
# Przykładowo, jeśli AI Service jest oddzielną aplikacją FastAPI
uvicorn ai_service_main:app --reload --host 0.0.0.0 --port 8003
Struktura Plików i Katalogów (struktura.md)
Poniżej przedstawiono przykładową strukturę plików i katalogów dla projektu, podzieloną na back-end, front-end i wspólne elementy.
code
Code
atomai-project/
├── .git/
├── docker-compose.yml
├── README.md
├── backend/
│   ├── requirements.txt
│   ├── alembic.ini
│   ├── alembic/
│   │   ├── versions/
│   │   └── env.py
│   ├── services/
│   │   ├── auth_service/
│   │   │   ├── main.py
│   │   │   ├── models.py
│   │   │   ├── schemas.py
│   │   │   ├── crud.py
│   │   │   └── Dockerfile
│   │   ├── user_management_service/
│   │   │   ├── main.py
│   │   │   ├── models.py
│   │   │   ├── schemas.py
│   │   │   ├── crud.py
│   │   │   └── Dockerfile
│   │   ├── document_upload_service/
│   │   │   ├── main.py
│   │   │   ├── schemas.py
│   │   │   └── Dockerfile
│   │   ├── ai_analysis_service/
│   │   │   ├── main.py
│   │   │   ├── models/           # Katalog na wytrenowane modele AI
│   │   │   │   ├── ner_model/
│   │   │   │   └── text_classifier/
│   │   │   ├── pipelines.py      # Logika przetwarzania AI
│   │   │   └── Dockerfile
│   │   ├── document_generation_service/
│   │   │   ├── main.py
│   │   │   ├── templates/        # Sz
