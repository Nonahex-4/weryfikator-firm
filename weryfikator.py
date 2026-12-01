import json
import sys
import urllib.error
import urllib.request
from datetime import date

API_URL = "https://wl-api.mf.gov.pl/api/search/nip/{nip}?date={data}"


def poprawny_nip(nip: str) -> bool:
    """Sprawdza długość i sumę kontrolną NIP."""
    if not (nip.isdigit() and len(nip) == 10):
        return False
    wagi = [6, 5, 7, 2, 3, 4, 5, 6, 7]
    suma = sum(w * int(c) for w, c in zip(wagi, nip[:9]))
    return suma % 11 == int(nip[9])


def pobierz_dane(nip: str) -> dict:
    """Pobiera dane podmiotu z białej listy VAT Ministerstwa Finansów."""
    url = API_URL.format(nip=nip, data=date.today().isoformat())
    with urllib.request.urlopen(url, timeout=10) as odpowiedz:
        return json.load(odpowiedz)


def pokaz_raport(dane: dict) -> None:
    podmiot = (dane.get("result") or {}).get("subject")
    if not podmiot:
        print("Nie znaleziono podmiotu o tym NIP na białej liście VAT.")
        return
    adres = podmiot.get("workingAddress") or podmiot.get("residenceAddress")
    print(f"Nazwa:       {podmiot.get('name')}")
    print(f"NIP:         {podmiot.get('nip')}")
    print(f"Status VAT:  {podmiot.get('statusVat')}")
    print(f"REGON:       {podmiot.get('regon')}")
    print(f"KRS:         {podmiot.get('krs') or 'brak'}")
    print(f"Adres:       {adres}")
    print(f"Data rejestracji jako podatnik VAT: {podmiot.get('registrationLegalDate')}")
    konta = podmiot.get("accountNumbers") or []
    print(f"Rachunki bankowe ({len(konta)}):")
    for konto in konta:
        print(f"  - {konto}")


def main() -> None:
    if len(sys.argv) != 2:
        print("Użycie: python weryfikator.py NIP")
        return
    nip = sys.argv[1].replace("-", "").strip()
    if not poprawny_nip(nip):
        print("Niepoprawny NIP (musi mieć 10 cyfr i prawidłową sumę kontrolną).")
        return
    try:
        pokaz_raport(pobierz_dane(nip))
    except urllib.error.HTTPError as blad:
        print(f"Błąd API (kod {blad.code}). Spróbuj ponownie później.")
    except urllib.error.URLError:
        print("Brak połączenia z API. Sprawdź internet.")


if __name__ == "__main__":
    main()