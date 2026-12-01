# weryfikator-firm
Weryfikacja polskich firm po NIP na podstawie publicznych rejestrów

Narzędzie wiersza poleceń do weryfikacji polskich podmiotów gospodarczych na podstawie numeru NIP. Źródłem danych jest wykaz podatników VAT (tzw. biała lista) prowadzony przez Ministerstwo Finansów. 

Polecenie `python weryfikator.py <NIP>` sprawdza poprawność podanego numeru NIP i pobiera dane firmy z rejestru:

```bash
python weryfikator.py <NIP>
```

## Przeznaczenie

Weryfikacja kontrahenta wymaga zestawienia danych z kilku rejestrów. Narzędzie automatyzuje pierwszy etap tego procesu: walidację numeru NIP oraz pobranie podstawowych danych rejestrowych podmiotu z urzędowego źródła.

Pracowałem przy umowach, ofertach przetargowych i windykacji. Wiem z praktyki,
że weryfikacja firmy jest bardzo ważna, a prawie nikt nie chce jej robić ręcznie.
Zbudowałem narzędzie, które to robi to za mnie.

## Zakres funkcjonalny

- walidacja formalna numeru NIP (długość, suma kontrolna),
- pobranie danych podmiotu z API wykazu podatników VAT,
- prezentacja raportu w terminalu,
- obsługa błędów sieciowych i błędów API.

## Przebieg procesu

```mermaid
flowchart TD
    A[Wejście: numer NIP] --> B{Walidacja formalna}
    B -- niepoprawny --> X[Komunikat o błędzie]
    B -- poprawny --> C[Zapytanie do API MF]
    C -- błąd połączenia lub odpowiedzi --> Z[Komunikat o błędzie]
    C -- odpowiedź --> D{Podmiot w wykazie}
    D -- nie --> Y[Informacja o braku podmiotu]
    D -- tak --> E[Raport w terminalu]
```

1. **Wejście.** Numer NIP przekazywany jest jako argument, z myślnikami lub bez.
2. **Walidacja.** Weryfikowane są długość (10 cyfr) oraz suma kontrolna (wagi 6, 5, 7, 2, 3, 4, 5, 6, 7; modulo 11). Numery błędne są odrzucane przed wykonaniem zapytania sieciowego.
3. **Zapytanie.** Dane pobierane są z publicznego API według stanu na dzień bieżący.
4. **Raport.** Wynik wyświetlany jest w terminalu.

## Dane wyjściowe

| Pole | Opis |
|---|---|
| Nazwa | Nazwa podmiotu |
| NIP | Numer identyfikacji podatkowej |
| Status VAT | Czynny, zwolniony lub niezarejestrowany |
| REGON | Numer w rejestrze REGON |
| KRS | Numer w Krajowym Rejestrze Sądowym, jeżeli dotyczy |
| Adres | Adres siedziby lub miejsca prowadzenia działalności |
| Data rejestracji | Data rejestracji jako podatnik VAT |
| Rachunki bankowe | Rachunki widniejące w wykazie |

## Wymagania

- Python 3.10 lub nowszy,
- połączenie z internetem,
- brak zależności zewnętrznych (wyłącznie biblioteka standardowa).

## Uruchomienie

```
python weryfikator.py <NIP>
```

Przykłady poprawnych form wejścia:

```
python weryfikator.py 1234567890
python weryfikator.py 123-456-78-90
```

## Obsługa błędów

| Sytuacja | Zachowanie programu |
|---|---|
| Niepoprawny NIP | Komunikat o błędzie, brak zapytania do API |
| Podmiot nieobecny w wykazie | Komunikat o braku podmiotu |
| Błąd odpowiedzi API (HTTP) | Komunikat z kodem błędu |
| Brak połączenia sieciowego | Komunikat o braku połączenia |

## Założenia projektowe

- **Biblioteka standardowa.** Wyeliminowanie zależności upraszcza instalację i utrzymanie.
- **Walidacja przed zapytaniem.** Ogranicza liczbę zbędnych wywołań publicznego API.
- **Źródło urzędowe.** Wykorzystywane są wyłącznie dane z oficjalnego interfejsu, bez pozyskiwania danych ze stron internetowych.

## Ograniczenia

- Dostępność i aktualność danych zależą od API Ministerstwa Finansów.
- Narzędzie nie obejmuje danych z KRS ani CEIDG.
- Wynik ma charakter informacyjny i nie zastępuje formalnej weryfikacji kontrahenta.

## Plan rozwoju

- [x] Walidacja NIP i pobranie danych z wykazu podatników VAT
- [ ] Weryfikacja przynależności rachunku bankowego do podmiotu
- [ ] Wskaźniki ostrzegawcze (status VAT, brak rachunków, krótki okres działalności)
- [ ] Integracja z KRS
- [ ] Eksport raportu do PDF
- [ ] Interfejs webowy

## Źródło danych

Wykaz podatników VAT, API Ministerstwa Finansów: `wl-api.mf.gov.pl`.

## Informacje o projekcie

Projekt powstał z wykorzystaniem narzędzi AI. Kod został przeanalizowany i przetestowany przez autora, który odpowiada za jego dalszy rozwój.

**Autor:** Kamil Jakubcewicz, Olsztyn