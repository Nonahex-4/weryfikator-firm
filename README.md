# Weryfikator firm

[![Testy](https://github.com/UZYTKOWNIK/weryfikator-firm/actions/workflows/testy.yml/badge.svg)](https://github.com/UZYTKOWNIK/weryfikator-firm/actions/workflows/testy.yml)
![Python](https://img.shields.io/badge/python-3.10%2B-blue)
![Zależności](https://img.shields.io/badge/zaleznosci-brak-brightgreen)
![Licencja](https://img.shields.io/badge/licencja-MIT-lightgrey)

Narzędzie wiersza poleceń do weryfikacji polskich podmiotów gospodarczych na podstawie numeru NIP. Źródłami danych są wykaz podatników VAT (tzw. biała lista) prowadzony przez Ministerstwo Finansów oraz Krajowy Rejestr Sądowy. Program łączy dane z obu rejestrów, sprawdza przynależność rachunku bankowego do podmiotu i zestawia wskaźniki ostrzegawcze w raporcie tekstowym, JSON, HTML lub CSV.

## Spis treści

1. [Przeznaczenie](#przeznaczenie)
2. [Zakres funkcjonalny](#zakres-funkcjonalny)
3. [Architektura i przebieg procesu](#architektura-i-przebieg-procesu)
4. [Wymagania i instalacja](#wymagania-i-instalacja)
5. [Użycie](#użycie)
6. [Wskaźniki ostrzegawcze](#wskaźniki-ostrzegawcze)
7. [Kody wyjścia](#kody-wyjścia)
8. [Przetwarzanie wsadowe](#przetwarzanie-wsadowe)
9. [Testy](#testy)
10. [Integracja ciągła](#integracja-ciągła)
11. [Struktura repozytorium](#struktura-repozytorium)
12. [Założenia projektowe](#założenia-projektowe)
13. [Bezpieczeństwo i prywatność danych](#bezpieczeństwo-i-prywatność-danych)
14. [Ograniczenia](#ograniczenia)
15. [Plan rozwoju](#plan-rozwoju)
16. [Źródła danych](#źródła-danych)
17. [Informacje o projekcie](#informacje-o-projekcie)

## Przeznaczenie

Weryfikacja kontrahenta wymaga zestawienia danych z kilku rejestrów, a każdy z nich udostępnia je w innej formie. Narzędzie automatyzuje ten proces: waliduje numery identyfikacyjne, pobiera dane rejestrowe, sprawdza rachunek wskazany na fakturze i ocenia całość według jawnie zdefiniowanych reguł.

Projekt wynika z doświadczenia zawodowego autora w obszarze umów, ofert przetargowych i windykacji należności.

## Zakres funkcjonalny

- walidacja offline numerów NIP, REGON oraz rachunków bankowych (NRB) na podstawie sum kontrolnych,
- pobranie danych podmiotu z wykazu podatników VAT,
- pobranie odpisu aktualnego z KRS: forma prawna, data wpisu, kapitał zakładowy, reprezentacja,
- weryfikacja, czy wskazany rachunek bankowy figuruje w wykazie dla danego podmiotu,
- wskaźniki ostrzegawcze w trzech poziomach ważności,
- przetwarzanie wsadowe listy podmiotów z eksportem do pliku CSV otwieranego w programie Excel,
- raport w formacie tekstowym, JSON oraz HTML (z możliwością zapisu do PDF),
- lokalna pamięć podręczna oraz automatyczne ponawianie zapytań przy błędach przejściowych,
- kody wyjścia umożliwiające użycie programu w skryptach i automatyzacji.

## Architektura i przebieg procesu

### Przebieg weryfikacji

```mermaid
flowchart TD
    A["Wejście: NIP, opcjonalnie rachunek"] --> B{"Walidacja NIP"}
    B -- niepoprawny --> X1["Kod 2: błąd danych"]
    B -- poprawny --> C["Wykaz VAT: dane podmiotu"]
    C -- brak połączenia lub błąd API --> X3["Kod 3: błąd sieci"]
    C --> D{"Podmiot w wykazie"}
    D -- nie --> X2["Kod 2: nie znaleziono"]
    D -- tak --> E{"Numer KRS"}
    E -- tak --> F["KRS: odpis aktualny"]
    E -- nie --> G{"Podano rachunek"}
    F --> G
    G -- tak --> H{"Suma kontrolna NRB"}
    H -- poprawna --> I["Wykaz VAT: przynależność rachunku"]
    H -- niepoprawna --> J
    I --> J["Wskaźniki ostrzegawcze"]
    G -- nie --> J
    J --> K["Raport: tekst, JSON lub HTML"]
    K --> L{"Wskaźnik WYSOKI"}
    L -- tak --> Y1["Kod 1"]
    L -- nie --> Y0["Kod 0"]
```

1. **Walidacja.** Numer NIP jest weryfikowany lokalnie (długość, suma kontrolna) przed wykonaniem jakiegokolwiek zapytania sieciowego.
2. **Wykaz VAT.** Pobierane są dane podmiotu według stanu na dzień bieżący.
3. **KRS.** Jeżeli podmiot posiada numer KRS, pobierany jest odpis aktualny. Niedostępność KRS nie przerywa pracy programu, raport zawiera wtedy stosowną informację.
4. **Rachunek.** Wskazany rachunek jest najpierw weryfikowany lokalnie (suma kontrolna NRB), a dopiero potem sprawdzany w wykazie.
5. **Ocena.** Dane są oceniane według reguł opisanych w sekcji [Wskaźniki ostrzegawcze](#wskaźniki-ostrzegawcze).
6. **Raport.** Wynik jest prezentowany w wybranym formacie, a program kończy działanie kodem zależnym od wyniku oceny.

### Architektura modułów

```mermaid
flowchart LR
    CLI["Interfejs CLI: argparse"] --> LOG["Logika weryfikacji"]
    LOG --> VAL["Walidacja offline: NIP, REGON, NRB"]
    LOG --> API["Klienci API: wykaz VAT, KRS"]
    API --> CACHE[("Pamięć podręczna JSON")]
    API --> NET["Transport HTTP: limit czasu, ponawianie"]
    LOG --> OCENA["Wskaźniki ostrzegawcze"]
    OCENA --> RAP["Raporty: tekst, JSON, HTML, CSV"]
```

| Warstwa | Odpowiedzialność | Główne funkcje |
|---|---|---|
| Walidacja | sumy kontrolne bez dostępu do sieci | `poprawny_nip`, `poprawny_regon`, `poprawny_nrb` |
| Transport | zapytania HTTP, limit czasu, ponawianie | `zapytaj` |
| Klienci API | pobieranie i normalizacja danych | `pobierz_podmiot`, `pobierz_krs`, `konto_nalezy_do_firmy` |
| Pamięć podręczna | zapis wyników na czas ważności wpisu | `cache_odczyt`, `cache_zapis` |
| Ocena | reguły wskaźników ostrzegawczych | `wskazniki`, `kod_wyjscia` |
| Raporty | prezentacja wyników | `linie_raportu`, `raport_tekst`, `raport_html`, `zapisz_csv` |
| Interfejs | polecenia i opcje | `zbuduj_parser`, `main` |

### Obsługa zapytań: pamięć podręczna i ponawianie

```mermaid
sequenceDiagram
    participant U as Użytkownik
    participant P as Program
    participant C as Pamięć podręczna
    participant A as API
    U->>P: polecenie sprawdz
    P->>C: odczyt wpisu
    alt wpis aktualny
        C-->>P: dane
    else brak wpisu lub wpis wygasł
        P->>A: zapytanie GET
        alt błąd przejściowy: 429 lub 5xx
            A-->>P: kod błędu
            P->>A: ponowienie po 1 s, następnie po 2 s
        end
        A-->>P: odpowiedź JSON
        P->>C: zapis wpisu
    end
    P-->>U: raport i kod wyjścia
```

## Wymagania i instalacja

- Python 3.10 lub nowszy,
- połączenie z internetem (nie dotyczy poleceń `nip`, `regon`, `iban`),
- brak zależności zewnętrznych, wyłącznie biblioteka standardowa.

```
git clone https://github.com/UZYTKOWNIK/weryfikator-firm.git
cd weryfikator-firm
python weryfikator.py wersja
```

## Użycie

```
python weryfikator.py [polecenie] [argumenty] [opcje]
```

Pominięcie polecenia jest równoznaczne z poleceniem `sprawdz`, zatem `python weryfikator.py 1234563218` działa tak samo jak `python weryfikator.py sprawdz 1234563218`.

### Polecenia

| Polecenie | Opis | Dostęp do sieci |
|---|---|---|
| `sprawdz NIP` | pełna weryfikacja podmiotu (wykaz VAT, KRS, rachunek, wskaźniki) | tak |
| `partia PLIK` | weryfikacja listy podmiotów z pliku, opcjonalnie z eksportem do CSV | tak |
| `krs NUMER` | odpis aktualny z KRS po numerze KRS | tak |
| `nip NUMER` | sprawdzenie sumy kontrolnej NIP | nie |
| `regon NUMER` | sprawdzenie sumy kontrolnej REGON (9 lub 14 cyfr) | nie |
| `iban NUMER` | sprawdzenie sumy kontrolnej rachunku NRB (26 cyfr) | nie |
| `cache [info\|wyczysc]` | informacje o pamięci podręcznej lub jej wyczyszczenie | nie |
| `wersja` | wersja programu | nie |

### Opcje polecenia `sprawdz`

| Opcja | Opis |
|---|---|
| `--konto NUMER` | sprawdza, czy rachunek figuruje w wykazie dla podmiotu |
| `--json` | wynik w formacie JSON |
| `--html PLIK` | zapisuje raport do pliku HTML |
| `--bez-krs` | pomija zapytanie do KRS |
| `--cichy` | brak wydruku, wynik wyłącznie w kodzie wyjścia |
| `--max-kont N` | limit wyświetlanych rachunków (domyślnie 10) |

### Opcje wspólne

| Opcja | Opis |
|---|---|
| `--timeout S` | limit czasu pojedynczego zapytania w sekundach (domyślnie 10) |
| `--ponowienia N` | liczba ponowień przy błędach przejściowych (domyślnie 2) |
| `--bez-cache` | pomija pamięć podręczną |
| `--bez-kolorow` | wyłącza kolorowanie wskaźników (obsługiwana jest także zmienna `NO_COLOR`) |

### Przykład wyjścia

Poniższy przykład wykorzystuje dane fikcyjne.

```
$ python weryfikator.py 1234563218 --konto 61109010140000071219812874
Nazwa:                  PRZYKŁADOWA SPÓŁKA Z OGRANICZONĄ ODPOWIEDZIALNOŚCIĄ
NIP:                    1234563218
Status VAT:             Czynny
REGON:                  123456785
KRS:                    0000123456
Adres:                  UL. PRZYKŁADOWA 1, 00-001 WARSZAWA
W VAT od:               2015-03-12
Liczba rachunków:       2
Rachunek:               61 1090 1014 0000 0712 1981 2874
Rachunek:               34 1090 1014 0000 0712 1981 2875
Sprawdzany rachunek:    61 1090 1014 0000 0712 1981 2874
Wynik sprawdzenia:      figuruje w wykazie
KRS: forma prawna:      SPÓŁKA Z OGRANICZONĄ ODPOWIEDZIALNOŚCIĄ
KRS: data wpisu:        20.03.2015
KRS: kapitał:           5000,00 PLN
KRS: reprezentacja:     J*** K****** (PREZES ZARZĄDU)
Wskaźnik [INFO]:        Podmiot posiada rachunki wirtualne
Wskaźnik [INFO]:        Niski kapitał zakładowy: 5000,00 PLN
```

Dane osobowe w odpisie KRS są maskowane przez sam interfejs rejestru.

<details>
<summary>Przykład wyjścia w formacie JSON (opcje <code>--json --bez-krs</code>)</summary>

```json
{
  "nip": "1234563218",
  "podmiot": {
    "name": "PRZYKŁADOWA SPÓŁKA Z OGRANICZONĄ ODPOWIEDZIALNOŚCIĄ",
    "nip": "1234563218",
    "statusVat": "Czynny",
    "regon": "123456785",
    "krs": "0000123456",
    "workingAddress": "UL. PRZYKŁADOWA 1, 00-001 WARSZAWA",
    "registrationLegalDate": "2015-03-12",
    "accountNumbers": [
      "61109010140000071219812874",
      "34109010140000071219812875"
    ],
    "hasVirtualAccounts": true
  },
  "krs": null,
  "konto": null,
  "konto_nrb_ok": null,
  "konto_w_wykazie": null,
  "wskazniki": [
    {
      "poziom": "INFO",
      "opis": "Podmiot posiada rachunki wirtualne"
    }
  ],
  "uwagi_systemowe": []
}
```

</details>

### Raport HTML

Opcja `--html raport.html` zapisuje raport w postaci samodzielnego pliku HTML, w którym wskaźniki są wyróżnione kolorem według poziomu ważności. Zapis do formatu PDF jest możliwy za pomocą funkcji drukowania przeglądarki (Ctrl+P, drukarka „Zapisz jako PDF”).

## Wskaźniki ostrzegawcze

| Poziom | Warunek |
|---|---|
| WYSOKI | status VAT inny niż „Czynny” |
| WYSOKI | wykreślenie z rejestru VAT |
| WYSOKI | odmowa rejestracji jako podatnik VAT |
| WYSOKI | numer rachunku ma niepoprawną sumę kontrolną |
| WYSOKI | sprawdzany rachunek nie figuruje w wykazie dla podmiotu |
| ŚREDNI | przywrócenie do rejestru VAT |
| ŚREDNI | brak rachunków bankowych w wykazie |
| ŚREDNI | rejestracja w VAT krócej niż 180 dni temu |
| ŚREDNI | wpis do KRS krócej niż 180 dni temu |
| INFO | podmiot posiada rachunki wirtualne |
| INFO | kapitał zakładowy nie większy niż 5000 |

Wskaźniki nie stanowią oceny wiarygodności podmiotu. Wskazują okoliczności, które wymagają dodatkowej weryfikacji. Wskaźniki są sortowane od najwyższego poziomu ważności.

## Kody wyjścia

| Kod | Znaczenie |
|---|---|
| 0 | brak wskaźników o poziomie WYSOKI |
| 1 | wykryto co najmniej jeden wskaźnik o poziomie WYSOKI |
| 2 | błędne dane wejściowe lub podmiot nieznaleziony |
| 3 | błąd sieci lub API |

W poleceniu `partia` zwracany jest najwyższy kod spośród przetworzonych pozycji.

Przykład użycia w skrypcie (PowerShell):

```
python weryfikator.py 1234563218 --cichy
if ($LASTEXITCODE -eq 1) { Write-Host "Wykryto wskaźnik o wysokim poziomie ważności." }
```

## Przetwarzanie wsadowe

Polecenie `partia` weryfikuje listę podmiotów zapisaną w pliku tekstowym.

```
python weryfikator.py partia przyklady/nipy.txt --csv wynik.csv
```

Format pliku wejściowego:

- jedna pozycja w wierszu: `NIP` albo `NIP;NUMER_RACHUNKU`,
- separatorem może być średnik lub przecinek,
- wiersze puste oraz zaczynające się od znaku `#` są pomijane,
- kodowanie UTF-8, z BOM lub bez.

Przykład wyjścia (dane fikcyjne):

```
NIP         Nazwa                           VAT           W/S/I   Uwagi
-----------------------------------------------------------------------
1234563218  PRZYKŁADOWA SPÓŁKA Z OGRANIC... Czynny        0/0/1   1
9876543210  DRUGA FIRMA PRZYKŁADOWA         Zwolniony     1/0/0   1
1234567890                                                        niepoprawny NIP
```

Kolumna W/S/I zawiera liczbę wskaźników o poziomach WYSOKI, ŚREDNI i INFO. Błąd dotyczący jednej pozycji (niepoprawny NIP, brak podmiotu, błąd sieci) nie przerywa przetwarzania pozostałych.

Plik CSV używa średnika jako separatora i kodowania UTF-8 z BOM, dzięki czemu otwiera się poprawnie w polskiej wersji programu Excel. Kolumny: `linia`, `nip`, `nazwa`, `status_vat`, `krs`, `konto_w_wykazie`, `wysokie`, `srednie`, `info`, `wskazniki`, `blad`. Opcja `--opoznienie S` ustawia przerwę między zapytaniami (domyślnie 0,3 s).

## Testy

```
python -m unittest -v
```

Zestaw obejmuje 67 testów jednostkowych. Testy nie korzystają z sieci, odpowiedzi interfejsów są zastępowane danymi testowymi, a pamięć podręczna jest izolowana w katalogu tymczasowym.

| Grupa | Liczba | Zakres |
|---|---|---|
| Walidacja | 11 | sumy kontrolne NIP, REGON i NRB, formatowanie, parsowanie kwot i dat |
| Wskaźniki | 12 | każda reguła oceny, sortowanie, kody wyjścia |
| KRS | 4 | parsowanie odpowiedzi, brak podmiotu, błędy HTTP, odpowiedź pusta |
| Pamięć podręczna | 6 | zapis, odczyt, wygasanie wpisów, pominięcie pamięci, brak podmiotu |
| Raporty | 7 | treść raportu, limit rachunków, kolory, ochrona przed wstrzyknięciem kodu w HTML |
| Weryfikacja | 4 | pełny przebieg, nieznany podmiot, błędny rachunek, awaria KRS |
| Interfejs CLI | 14 | polecenia, kody wyjścia, formaty wyjścia, zgodność wsteczna, obsługa błędów |
| Przetwarzanie wsadowe | 6 | odczyt listy, mieszane przypadki, błędy pojedynczych pozycji, plik CSV |
| Ponawianie zapytań | 3 | ponowienie po błędzie przejściowym, brak ponowień dla błędów klienta, wyczerpanie prób |

## Integracja ciągła

Plik `.github/workflows/testy.yml` definiuje przepływ GitHub Actions, który przy każdym wypchnięciu zmian do gałęzi `main` oraz przy każdym pull requeście uruchamia zestaw testów. Testy wykonywane są na systemach Ubuntu i Windows z wersjami Pythona 3.10, 3.12 oraz 3.14. Wynik jest widoczny w znaczku na początku dokumentu.

## Struktura repozytorium

```
weryfikator-firm/
├── .github/
│   └── workflows/
│       └── testy.yml        konfiguracja automatycznych testów
├── przyklady/
│   └── nipy.txt             przykładowa lista do polecenia partia
├── weryfikator.py           program
├── test_weryfikator.py      testy jednostkowe
├── README.md                dokumentacja
├── LICENSE                  licencja MIT
└── .gitignore
```

## Założenia projektowe

- **Biblioteka standardowa.** Brak zależności upraszcza instalację, utrzymanie i audyt bezpieczeństwa.
- **Walidacja przed zapytaniem.** Numery o błędnej sumie kontrolnej są odrzucane lokalnie, co ogranicza liczbę zbędnych wywołań publicznych interfejsów.
- **Jeden punkt dostępu do sieci.** Cała komunikacja przechodzi przez funkcję `zapytaj`, co umożliwia testowanie bez dostępu do sieci oraz centralne zarządzanie limitem czasu i ponawianiem.
- **Wspólna treść raportów.** Formaty tekstowy i HTML są generowane z jednego zestawu danych, co zapewnia ich spójność.
- **Kody wyjścia.** Wynik oceny jest dostępny dla innych programów bez parsowania wydruku.
- **Źródła urzędowe.** Wykorzystywane są wyłącznie oficjalne interfejsy, bez pozyskiwania danych ze stron internetowych.
- **Odporność na awarie częściowe.** Niedostępność KRS lub błąd pojedynczej pozycji w trybie wsadowym nie unieważnia pozostałych wyników.

## Bezpieczeństwo i prywatność danych

- Dane pochodzą wyłącznie z publicznych interfejsów. Program nie wymaga kluczy ani uwierzytelniania.
- Pamięć podręczna jest plikiem JSON w katalogu `.weryfikator` w katalogu domowym użytkownika (w systemie Windows: `C:\Users\<użytkownik>\.weryfikator`). Wpisy są ważne przez godzinę i usuwane poleceniem `cache wyczysc`. Lokalizację można zmienić zmienną środowiskową `WERYFIKATOR_CACHE_DIR`.
- Dane przedsiębiorców będących osobami fizycznymi mogą stanowić dane osobowe. Użytkownik odpowiada za zgodność przetwarzania tych danych z przepisami o ochronie danych osobowych (RODO).
- Raporty HTML, pliki CSV i listy podmiotów zawierające rzeczywiste dane nie powinny być umieszczane w repozytorium publicznym. Plik `.gitignore` wyklucza je domyślnie.
- Zapytania wsadowe są rozdzielone przerwą (domyślnie 0,3 s), a błędy przejściowe są ponawiane ze wzrastającym odstępem.

## Ograniczenia

- Dostępność i aktualność danych zależą od interfejsów Ministerstwa Finansów i Ministerstwa Sprawiedliwości.
- Program nie obejmuje danych z CEIDG ani z rejestrów zagranicznych.
- Odpis KRS dotyczy rejestru przedsiębiorców. Inne rejestry KRS nie są obsługiwane.
- Wskaźniki mają charakter informacyjny i nie zastępują formalnej weryfikacji kontrahenta.
- Testy automatyczne weryfikują logikę programu na danych testowych, nie zastępują testów z użyciem rzeczywistych interfejsów.

## Plan rozwoju

- [x] Walidacja NIP i pobranie danych z wykazu podatników VAT
- [x] Weryfikacja przynależności rachunku bankowego do podmiotu
- [x] Wskaźniki ostrzegawcze
- [x] Integracja z KRS
- [x] Eksport raportu (JSON, HTML, CSV)
- [x] Przetwarzanie wsadowe
- [x] Pamięć podręczna i ponawianie zapytań
- [x] Testy automatyczne i integracja ciągła
- [ ] Zapytania zbiorcze do wykazu VAT (wiele numerów w jednym zapytaniu)
- [ ] Testy integracyjne z rzeczywistymi interfejsami, uruchamiane osobno
- [ ] Integracja z CEIDG
- [ ] Interfejs webowy
- [ ] Publikacja jako instalowalny pakiet

## Źródła danych

- Wykaz podatników VAT, API Ministerstwa Finansów: `wl-api.mf.gov.pl`
- Krajowy Rejestr Sądowy, API Ministerstwa Sprawiedliwości: `api-krs.ms.gov.pl`

## Informacje o projekcie

Projekt powstał z wykorzystaniem narzędzi AI. Kod został przeanalizowany, przetestowany i jest rozwijany przez autora, który odpowiada za jego dalszy rozwój.

**Licencja:** MIT, szczegóły w pliku `LICENSE`.

**Autor:** Kamil Jakubcewicz, Olsztyn
