"""Weryfikator firm: weryfikacja polskich podmiotów gospodarczych.

Źródła danych:
- wykaz podatników VAT (biała lista), API Ministerstwa Finansów,
- Krajowy Rejestr Sądowy, API Ministerstwa Sprawiedliwości.

Kody wyjścia (przydatne w skryptach i automatyzacji):
    0  brak wskaźników o wysokim poziomie ważności
    1  wykryto co najmniej jeden wskaźnik o poziomie WYSOKI
    2  błędne dane wejściowe lub podmiot nieznaleziony
    3  błąd sieci lub API
"""

import argparse
import csv
import html
import json
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import date, datetime
from pathlib import Path

WERSJA = "3.0.0"
API_VAT = "https://wl-api.mf.gov.pl/api"
API_KRS = "https://api-krs.ms.gov.pl/api/krs/OdpisAktualny"
TTL_CACHE = 3600

POZIOMY = {"WYSOKI": 0, "SREDNI": 1, "INFO": 2}
KOLORY = {"WYSOKI": "\033[91m", "SREDNI": "\033[93m", "INFO": "\033[96m"}
KONIEC_KOLORU = "\033[0m"
KOD_OK, KOD_OSTRZEZENIA, KOD_DANE, KOD_SIEC = 0, 1, 2, 3
POLECENIA = {"sprawdz", "nip", "regon", "iban", "krs", "partia", "cache", "wersja"}

USTAWIENIA = {"timeout": 10, "ponowienia": 2}


# --------------------------------------------------------------------------
# Walidacja offline
# --------------------------------------------------------------------------

def tylko_cyfry(tekst: str) -> str:
    return "".join(c for c in str(tekst) if c.isdigit())


def poprawny_nip(nip: str) -> bool:
    """Sprawdza długość i sumę kontrolną NIP."""
    if not (nip.isdigit() and len(nip) == 10):
        return False
    wagi = [6, 5, 7, 2, 3, 4, 5, 6, 7]
    suma = sum(w * int(c) for w, c in zip(wagi, nip[:9]))
    return suma % 11 == int(nip[9])


def poprawny_regon(regon: str) -> bool:
    """Sprawdza sumę kontrolną REGON (9 lub 14 cyfr)."""
    if not (regon.isdigit() and len(regon) in (9, 14)):
        return False
    if len(regon) == 9:
        wagi = [8, 9, 2, 3, 4, 5, 6, 7]
    else:
        if not poprawny_regon(regon[:9]):
            return False
        wagi = [2, 4, 8, 5, 0, 9, 7, 3, 6, 1, 2, 4, 8]
    suma = sum(w * int(c) for w, c in zip(wagi, regon[:-1]))
    return suma % 11 % 10 == int(regon[-1])


def poprawny_nrb(numer: str) -> bool:
    """Sprawdza sumę kontrolną polskiego numeru rachunku (NRB, 26 cyfr)."""
    cyfry = tylko_cyfry(numer)
    if len(cyfry) != 26:
        return False
    przestawione = cyfry[2:] + "2521" + cyfry[:2]
    return int(przestawione) % 97 == 1


def formatuj_nip(nip: str) -> str:
    return f"{nip[:3]}-{nip[3:6]}-{nip[6:8]}-{nip[8:]}"


def formatuj_nrb(numer: str) -> str:
    cyfry = tylko_cyfry(numer)
    if len(cyfry) != 26:
        return str(numer)
    return cyfry[:2] + " " + " ".join(cyfry[i:i + 4] for i in range(2, 26, 4))


def parsuj_kwote(wartosc) -> float | None:
    """Zamienia kwotę z API (np. '48856500,00') na liczbę."""
    if wartosc is None:
        return None
    if isinstance(wartosc, (int, float)):
        return float(wartosc)
    tekst = str(wartosc).replace(" ", "").replace(" ", "").replace(",", ".")
    try:
        return float(tekst)
    except ValueError:
        return None


def dni_od(data_tekst: str | None) -> int | None:
    """Liczba dni od daty w formacie RRRR-MM-DD lub DD.MM.RRRR."""
    if not data_tekst:
        return None
    for format_daty in ("%Y-%m-%d", "%d.%m.%Y"):
        try:
            return (date.today() - datetime.strptime(data_tekst, format_daty).date()).days
        except ValueError:
            continue
    return None


# --------------------------------------------------------------------------
# Pamięć podręczna
# --------------------------------------------------------------------------

def katalog_cache() -> Path:
    return Path(os.environ.get("WERYFIKATOR_CACHE_DIR") or Path.home() / ".weryfikator")


def _plik_cache() -> Path:
    return katalog_cache() / "cache.json"


def cache_odczyt(klucz: str, ttl: int = TTL_CACHE):
    try:
        zawartosc = json.loads(_plik_cache().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    wpis = zawartosc.get(klucz)
    if wpis and time.time() - wpis.get("t", 0) < ttl:
        return wpis.get("dane")
    return None


def cache_zapis(klucz: str, dane, ttl: int = TTL_CACHE) -> None:
    try:
        katalog_cache().mkdir(parents=True, exist_ok=True)
        try:
            zawartosc = json.loads(_plik_cache().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            zawartosc = {}
        teraz = time.time()
        zawartosc = {k: v for k, v in zawartosc.items() if teraz - v.get("t", 0) < ttl}
        zawartosc[klucz] = {"t": teraz, "dane": dane}
        _plik_cache().write_text(json.dumps(zawartosc, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass


# --------------------------------------------------------------------------
# Zapytania sieciowe
# --------------------------------------------------------------------------

def zapytaj(url: str) -> dict:
    """Wykonuje zapytanie GET z ponawianiem przy błędach przejściowych."""
    zadanie = urllib.request.Request(
        url, headers={"Accept": "application/json", "User-Agent": f"weryfikator-firm/{WERSJA}"}
    )
    proby = USTAWIENIA["ponowienia"]
    for proba in range(proby + 1):
        try:
            with urllib.request.urlopen(zadanie, timeout=USTAWIENIA["timeout"]) as odpowiedz:
                return json.load(odpowiedz)
        except urllib.error.HTTPError as blad:
            if blad.code in (429, 500, 502, 503, 504) and proba < proby:
                time.sleep(2 ** proba)
                continue
            raise
        except urllib.error.URLError:
            if proba < proby:
                time.sleep(2 ** proba)
                continue
            raise
    raise RuntimeError("niedostępne")  # pragma: no cover


def dzisiaj() -> str:
    return date.today().isoformat()


def pobierz_podmiot(nip: str, uzyj_cache: bool = True) -> dict | None:
    klucz = f"vat:{nip}:{dzisiaj()}"
    if uzyj_cache:
        z_cache = cache_odczyt(klucz)
        if z_cache is not None:
            return z_cache or None
    dane = zapytaj(f"{API_VAT}/search/nip/{nip}?date={dzisiaj()}")
    podmiot = (dane.get("result") or {}).get("subject")
    if uzyj_cache:
        cache_zapis(klucz, podmiot or {})
    return podmiot


def konto_nalezy_do_firmy(nip: str, konto: str) -> bool:
    konto = tylko_cyfry(konto)
    dane = zapytaj(f"{API_VAT}/check/nip/{nip}/bank-account/{konto}?date={dzisiaj()}")
    return (dane.get("result") or {}).get("accountAssigned") == "TAK"


def pobierz_krs(numer_krs: str, uzyj_cache: bool = True) -> dict | None:
    """Pobiera aktualny odpis z KRS (rejestr przedsiębiorców)."""
    numer_krs = tylko_cyfry(numer_krs).zfill(10)
    klucz = f"krs:{numer_krs}:{dzisiaj()}"
    if uzyj_cache:
        z_cache = cache_odczyt(klucz)
        if z_cache is not None:
            return z_cache or None
    try:
        dane = zapytaj(f"{API_KRS}/{numer_krs}?rejestr=P&format=json")
    except urllib.error.HTTPError as blad:
        if blad.code == 404:
            return None
        raise
    odpis = dane.get("odpis") or {}
    dzial1 = (odpis.get("dane") or {}).get("dzial1") or {}
    dzial2 = (odpis.get("dane") or {}).get("dzial2") or {}
    kapital = (dzial1.get("kapital") or {}).get("wysokoscKapitaluZakladowego") or {}
    zarzad = []
    for osoba in (dzial2.get("reprezentacja") or {}).get("sklad") or []:
        nazwisko = (osoba.get("nazwisko") or {}).get("nazwiskoICzlon", "")
        imie = (osoba.get("imiona") or {}).get("imie", "")
        funkcja = osoba.get("funkcjaWOrganie", "")
        zarzad.append(f"{imie} {nazwisko} ({funkcja})".strip())
    wynik = {
        "numer": numer_krs,
        "nazwa": (dzial1.get("danePodmiotu") or {}).get("nazwa"),
        "forma_prawna": (dzial1.get("danePodmiotu") or {}).get("formaPrawna"),
        "data_rejestracji": (odpis.get("naglowekA") or {}).get("dataRejestracjiWKRS"),
        "kapital": kapital.get("wartosc"),
        "waluta": kapital.get("waluta"),
        "zarzad": zarzad,
    }
    if uzyj_cache:
        cache_zapis(klucz, wynik)
    return wynik


# --------------------------------------------------------------------------
# Logika oceny
# --------------------------------------------------------------------------

def wskazniki(podmiot: dict, krs: dict | None, konto_ok: bool | None,
              nrb_ok: bool | None = None) -> list[tuple[str, str]]:
    """Zwraca listę wskaźników ostrzegawczych jako pary (poziom, opis)."""
    lista: list[tuple[str, str]] = []
    status = podmiot.get("statusVat")
    if status != "Czynny":
        lista.append(("WYSOKI", f"Status VAT inny niż „Czynny”: {status}"))
    if podmiot.get("removalDate"):
        lista.append(("WYSOKI", f"Wykreślenie z rejestru VAT: {podmiot['removalDate']} "
                                f"(podstawa: {podmiot.get('removalBasis')})"))
    if podmiot.get("restorationDate"):
        lista.append(("SREDNI", f"Przywrócenie do rejestru VAT: {podmiot['restorationDate']}"))
    if podmiot.get("registrationDenialDate"):
        lista.append(("WYSOKI", f"Odmowa rejestracji VAT: {podmiot['registrationDenialDate']}"))
    if nrb_ok is False:
        lista.append(("WYSOKI", "Numer rachunku ma niepoprawną sumę kontrolną"))
    if konto_ok is False:
        lista.append(("WYSOKI", "Sprawdzany rachunek nie figuruje w wykazie dla tego podmiotu"))
    if not podmiot.get("accountNumbers"):
        lista.append(("SREDNI", "Brak rachunków bankowych w wykazie"))
    if podmiot.get("hasVirtualAccounts"):
        lista.append(("INFO", "Podmiot posiada rachunki wirtualne"))
    dni = dni_od(podmiot.get("registrationLegalDate"))
    if dni is not None and dni < 180:
        lista.append(("SREDNI", f"Rejestracja w VAT: {dni} dni temu"))
    if krs:
        dni_krs = dni_od(krs.get("data_rejestracji"))
        if dni_krs is not None and dni_krs < 180:
            lista.append(("SREDNI", f"Wpis do KRS: {dni_krs} dni temu"))
        kapital = parsuj_kwote(krs.get("kapital"))
        if kapital is not None and kapital <= 5000:
            lista.append(("INFO", f"Niski kapitał zakładowy: {krs.get('kapital')} {krs.get('waluta') or ''}".strip()))
    return sorted(lista, key=lambda wpis: POZIOMY[wpis[0]])


def kod_wyjscia(uwagi: list[tuple[str, str]]) -> int:
    return KOD_OSTRZEZENIA if any(poziom == "WYSOKI" for poziom, _ in uwagi) else KOD_OK


def weryfikuj(nip: str, konto: str | None = None, uzyj_krs: bool = True,
              uzyj_cache: bool = True) -> dict | None:
    """Pełna weryfikacja podmiotu. Zwraca None, gdy podmiotu nie ma w wykazie."""
    podmiot = pobierz_podmiot(nip, uzyj_cache)
    if not podmiot:
        return None
    systemowe: list[str] = []
    krs = None
    if uzyj_krs and podmiot.get("krs"):
        try:
            krs = pobierz_krs(podmiot["krs"], uzyj_cache)
        except (urllib.error.URLError, ValueError):
            systemowe.append("Nie udało się pobrać danych z KRS, raport bez tej sekcji.")
    konto_ok = nrb_ok = None
    if konto:
        nrb_ok = poprawny_nrb(konto)
        if nrb_ok:
            konto_ok = konto_nalezy_do_firmy(nip, konto)
    return {
        "nip": nip,
        "podmiot": podmiot,
        "krs": krs,
        "konto": konto,
        "konto_nrb_ok": nrb_ok,
        "konto_w_wykazie": konto_ok,
        "wskazniki": wskazniki(podmiot, krs, konto_ok, nrb_ok),
        "uwagi_systemowe": systemowe,
    }


# --------------------------------------------------------------------------
# Raporty
# --------------------------------------------------------------------------

def linie_raportu(wynik: dict, max_kont: int = 10) -> list[tuple[str, str]]:
    """Wspólna treść raportu: lista par (etykieta, wartość)."""
    podmiot, krs = wynik["podmiot"], wynik["krs"]
    adres = podmiot.get("workingAddress") or podmiot.get("residenceAddress")
    wiersze = [
        ("Nazwa", str(podmiot.get("name"))),
        ("NIP", str(podmiot.get("nip"))),
        ("Status VAT", str(podmiot.get("statusVat"))),
        ("REGON", str(podmiot.get("regon"))),
        ("KRS", str(podmiot.get("krs") or "brak")),
        ("Adres", str(adres)),
        ("W VAT od", str(podmiot.get("registrationLegalDate"))),
    ]
    konta = podmiot.get("accountNumbers") or []
    wiersze.append(("Liczba rachunków", str(len(konta))))
    for konto in konta[:max_kont]:
        wiersze.append(("Rachunek", formatuj_nrb(konto)))
    if len(konta) > max_kont:
        wiersze.append(("Rachunek", f"... i {len(konta) - max_kont} kolejnych (opcja --max-kont)"))
    if wynik["konto"]:
        wiersze.append(("Sprawdzany rachunek", formatuj_nrb(wynik["konto"])))
        if wynik["konto_nrb_ok"] is False:
            opis = "niepoprawna suma kontrolna, zapytania nie wysłano"
        elif wynik["konto_w_wykazie"]:
            opis = "figuruje w wykazie"
        else:
            opis = "NIE figuruje w wykazie"
        wiersze.append(("Wynik sprawdzenia", opis))
    if krs:
        wiersze += [
            ("KRS: forma prawna", str(krs.get("forma_prawna"))),
            ("KRS: data wpisu", str(krs.get("data_rejestracji"))),
            ("KRS: kapitał", f"{krs.get('kapital')} {krs.get('waluta') or ''}".strip()),
        ]
        for osoba in krs.get("zarzad") or []:
            wiersze.append(("KRS: reprezentacja", osoba))
    if wynik["wskazniki"]:
        for poziom, opis in wynik["wskazniki"]:
            wiersze.append((f"Wskaźnik [{poziom}]", opis))
    else:
        wiersze.append(("Wskaźniki", "brak"))
    return wiersze


def linie_krs(krs: dict) -> list[tuple[str, str]]:
    wiersze = [
        ("Numer KRS", str(krs.get("numer"))),
        ("Nazwa", str(krs.get("nazwa"))),
        ("Forma prawna", str(krs.get("forma_prawna"))),
        ("Data wpisu", str(krs.get("data_rejestracji"))),
        ("Kapitał", f"{krs.get('kapital')} {krs.get('waluta') or ''}".strip()),
    ]
    for osoba in krs.get("zarzad") or []:
        wiersze.append(("Reprezentacja", osoba))
    return wiersze


def poziom_wiersza(etykieta: str) -> str | None:
    for poziom in POZIOMY:
        if etykieta == f"Wskaźnik [{poziom}]":
            return poziom
    return None


def raport_tekst(wiersze: list[tuple[str, str]], kolory: bool = False) -> str:
    linie = []
    for etykieta, wartosc in wiersze:
        linia = f"{etykieta + ':':<24}{wartosc}"
        poziom = poziom_wiersza(etykieta)
        if kolory and poziom:
            linia = f"{KOLORY[poziom]}{linia}{KONIEC_KOLORU}"
        linie.append(linia)
    return "\n".join(linie)


def raport_html(wiersze: list[tuple[str, str]], nip: str) -> str:
    komorki = []
    for etykieta, wartosc in wiersze:
        poziom = poziom_wiersza(etykieta)
        klasa = f' class="{poziom.lower()}"' if poziom else ""
        komorki.append(f"<tr{klasa}><th>{html.escape(etykieta)}</th><td>{html.escape(wartosc)}</td></tr>")
    tabela = "\n".join(komorki)
    return f"""<!DOCTYPE html>
<html lang="pl">
<head>
<meta charset="utf-8">
<title>Raport weryfikacji: NIP {html.escape(nip)}</title>
<style>
body {{ font-family: Arial, sans-serif; max-width: 800px; margin: 2rem auto; color: #1a1a1a; }}
h1 {{ font-size: 1.4rem; border-bottom: 2px solid #1a1a1a; padding-bottom: .4rem; }}
table {{ border-collapse: collapse; width: 100%; }}
th, td {{ text-align: left; padding: .4rem .6rem; border-bottom: 1px solid #ccc; vertical-align: top; }}
th {{ width: 30%; font-weight: 600; }}
tr.wysoki td, tr.wysoki th {{ color: #b00020; }}
tr.sredni td, tr.sredni th {{ color: #8a5a00; }}
tr.info td, tr.info th {{ color: #00566b; }}
footer {{ margin-top: 1.5rem; font-size: .8rem; color: #555; }}
</style>
</head>
<body>
<h1>Raport weryfikacji podmiotu (NIP {html.escape(nip)})</h1>
<table>
{tabela}
</table>
<footer>Wygenerowano: {datetime.now().strftime("%Y-%m-%d %H:%M")}. Źródła: wykaz podatników VAT (MF), KRS (MS).
Raport ma charakter informacyjny i nie zastępuje formalnej weryfikacji kontrahenta.
Zapis do PDF: Ctrl+P w przeglądarce, drukarka „Zapisz jako PDF”.</footer>
</body>
</html>
"""


def wynik_do_json(wynik: dict) -> dict:
    kopia = dict(wynik)
    kopia["wskazniki"] = [{"poziom": p, "opis": o} for p, o in wynik["wskazniki"]]
    return kopia


# --------------------------------------------------------------------------
# Przetwarzanie wsadowe
# --------------------------------------------------------------------------

def wczytaj_liste(sciezka: str) -> list[tuple[int, str, str | None]]:
    """Wczytuje plik: jedna pozycja w linii, 'NIP' lub 'NIP;KONTO'. Linie z # są pomijane."""
    pozycje = []
    with open(sciezka, encoding="utf-8-sig") as plik:
        for numer, linia in enumerate(plik, 1):
            linia = linia.strip()
            if not linia or linia.startswith("#"):
                continue
            czesci = [c.strip() for c in linia.replace(",", ";").split(";")]
            konto = czesci[1] if len(czesci) > 1 and czesci[1] else None
            pozycje.append((numer, tylko_cyfry(czesci[0]), konto))
    return pozycje


def przetworz_partie(pozycje, opoznienie: float = 0.3, uzyj_krs: bool = True,
                     uzyj_cache: bool = True) -> list[dict]:
    wiersze = []
    for numer_linii, nip, konto in pozycje:
        wiersz = {"linia": numer_linii, "nip": nip, "nazwa": "", "status_vat": "", "krs": "",
                  "konto_w_wykazie": "", "wysokie": 0, "srednie": 0, "info": 0,
                  "wskazniki": "", "blad": "", "kod": KOD_OK}
        if not poprawny_nip(nip):
            wiersz.update(blad="niepoprawny NIP", kod=KOD_DANE)
            wiersze.append(wiersz)
            continue
        try:
            wynik = weryfikuj(nip, konto, uzyj_krs, uzyj_cache)
        except urllib.error.HTTPError as blad:
            wiersz.update(blad=f"błąd API ({blad.code})", kod=KOD_SIEC)
        except urllib.error.URLError:
            wiersz.update(blad="brak połączenia", kod=KOD_SIEC)
        else:
            if wynik is None:
                wiersz.update(blad="nie znaleziono w wykazie", kod=KOD_DANE)
            else:
                uwagi = wynik["wskazniki"]
                podmiot = wynik["podmiot"]
                wiersz.update(
                    nazwa=str(podmiot.get("name")),
                    status_vat=str(podmiot.get("statusVat")),
                    krs=str(podmiot.get("krs") or ""),
                    konto_w_wykazie={True: "tak", False: "nie", None: ""}[wynik["konto_w_wykazie"]],
                    wysokie=sum(1 for p, _ in uwagi if p == "WYSOKI"),
                    srednie=sum(1 for p, _ in uwagi if p == "SREDNI"),
                    info=sum(1 for p, _ in uwagi if p == "INFO"),
                    wskazniki=" | ".join(f"[{p}] {o}" for p, o in uwagi),
                    kod=kod_wyjscia(uwagi),
                )
        wiersze.append(wiersz)
        time.sleep(opoznienie)
    return wiersze


def tabela_partii(wiersze: list[dict]) -> str:
    naglowek = f"{'NIP':<12}{'Nazwa':<32}{'VAT':<14}{'W/S/I':<8}Uwagi"
    linie = [naglowek, "-" * len(naglowek)]
    for w in wiersze:
        nazwa = (w["nazwa"][:28] + "...") if len(w["nazwa"]) > 31 else w["nazwa"]
        uwagi = w["blad"] or ("brak" if not w["wskazniki"] else f"{w['wysokie'] + w['srednie'] + w['info']}")
        licznik = "" if w["blad"] else f"{w['wysokie']}/{w['srednie']}/{w['info']}"
        linie.append(f"{w['nip']:<12}{nazwa:<32}{w['status_vat']:<14}{licznik:<8}{uwagi}")
    return "\n".join(linie)


POLA_CSV = ["linia", "nip", "nazwa", "status_vat", "krs", "konto_w_wykazie",
            "wysokie", "srednie", "info", "wskazniki", "blad"]


def zapisz_csv(sciezka: str, wiersze: list[dict]) -> None:
    """Zapis w formacie przyjaznym polskiemu Excelowi (średnik, UTF-8 z BOM)."""
    with open(sciezka, "w", encoding="utf-8-sig", newline="") as plik:
        zapis = csv.DictWriter(plik, fieldnames=POLA_CSV, delimiter=";", extrasaction="ignore")
        zapis.writeheader()
        zapis.writerows(wiersze)


# --------------------------------------------------------------------------
# Polecenia CLI
# --------------------------------------------------------------------------

def kolory_wlaczone(args) -> bool:
    return sys.stdout.isatty() and "NO_COLOR" not in os.environ and not getattr(args, "bez_kolorow", False)


def blad(tekst: str) -> None:
    print(tekst, file=sys.stderr)


def cmd_sprawdz(args) -> int:
    nip = tylko_cyfry(args.nip)
    if not poprawny_nip(nip):
        blad("Niepoprawny NIP (10 cyfr i prawidłowa suma kontrolna).")
        return KOD_DANE
    wynik = weryfikuj(nip, args.konto, not args.bez_krs, not args.bez_cache)
    if wynik is None:
        blad("Nie znaleziono podmiotu w wykazie podatników VAT.")
        return KOD_DANE
    kod = kod_wyjscia(wynik["wskazniki"])
    if args.cichy:
        return kod
    if args.json:
        print(json.dumps(wynik_do_json(wynik), ensure_ascii=False, indent=2))
        return kod
    wiersze = linie_raportu(wynik, args.max_kont)
    print(raport_tekst(wiersze, kolory_wlaczone(args)))
    for uwaga in wynik["uwagi_systemowe"]:
        print(f"\nUwaga: {uwaga}")
    if args.html:
        with open(args.html, "w", encoding="utf-8") as plik:
            plik.write(raport_html(wiersze, nip))
        print(f"\nZapisano raport HTML: {args.html}")
    return kod


def cmd_nip(args) -> int:
    nip = tylko_cyfry(args.numer)
    if poprawny_nip(nip):
        print(f"NIP {formatuj_nip(nip)}: poprawna suma kontrolna")
        return KOD_OK
    print(f"NIP {args.numer}: niepoprawny (10 cyfr i prawidłowa suma kontrolna)")
    return KOD_DANE


def cmd_regon(args) -> int:
    regon = tylko_cyfry(args.numer)
    if poprawny_regon(regon):
        print(f"REGON {regon}: poprawna suma kontrolna")
        return KOD_OK
    print(f"REGON {args.numer}: niepoprawny (9 lub 14 cyfr i prawidłowa suma kontrolna)")
    return KOD_DANE


def cmd_iban(args) -> int:
    if poprawny_nrb(args.numer):
        print(f"Rachunek PL{formatuj_nrb(args.numer)}: poprawna suma kontrolna")
        return KOD_OK
    print(f"Rachunek {args.numer}: niepoprawny (26 cyfr i prawidłowa suma kontrolna)")
    return KOD_DANE


def cmd_krs(args) -> int:
    cyfry = tylko_cyfry(args.numer)
    if not cyfry or len(cyfry) > 10:
        blad("Numer KRS musi mieć od 1 do 10 cyfr.")
        return KOD_DANE
    krs = pobierz_krs(cyfry, not args.bez_cache)
    if krs is None:
        blad("Nie znaleziono podmiotu w rejestrze przedsiębiorców KRS.")
        return KOD_DANE
    if args.json:
        print(json.dumps(krs, ensure_ascii=False, indent=2))
    else:
        print(raport_tekst(linie_krs(krs)))
    return KOD_OK


def cmd_partia(args) -> int:
    try:
        pozycje = wczytaj_liste(args.plik)
    except OSError as wyjatek:
        blad(f"Nie można odczytać pliku: {wyjatek}")
        return KOD_DANE
    if not pozycje:
        blad("Plik nie zawiera żadnych pozycji.")
        return KOD_DANE
    wiersze = przetworz_partie(pozycje, args.opoznienie, not args.bez_krs, not args.bez_cache)
    print(tabela_partii(wiersze))
    if args.csv:
        zapisz_csv(args.csv, wiersze)
        print(f"\nZapisano wynik: {args.csv}")
    return max(w["kod"] for w in wiersze)


def cmd_cache(args) -> int:
    plik = _plik_cache()
    if args.akcja == "wyczysc":
        try:
            plik.unlink()
            print("Pamięć podręczna wyczyszczona.")
        except FileNotFoundError:
            print("Pamięć podręczna jest pusta.")
        return KOD_OK
    try:
        wpisy = len(json.loads(plik.read_text(encoding="utf-8")))
        rozmiar = plik.stat().st_size
    except (OSError, ValueError):
        wpisy, rozmiar = 0, 0
    print(f"Katalog: {katalog_cache()}\nWpisy: {wpisy}\nRozmiar: {rozmiar} B\nWażność wpisu: {TTL_CACHE} s")
    return KOD_OK


def cmd_wersja(args) -> int:
    print(f"weryfikator-firm {WERSJA}")
    return KOD_OK


PRZYKLADY = """przykłady:
  python weryfikator.py 1234567890
  python weryfikator.py sprawdz 1234567890 --konto 12345678901234567890123456 --html raport.html
  python weryfikator.py partia lista.txt --csv wynik.csv
  python weryfikator.py krs 123456
  python weryfikator.py regon 123456785
  python weryfikator.py iban 12345678901234567890123456
"""


def zbuduj_parser() -> argparse.ArgumentParser:
    wspolne = argparse.ArgumentParser(add_help=False)
    wspolne.add_argument("--timeout", type=int, default=10, help="limit czasu zapytania w sekundach")
    wspolne.add_argument("--ponowienia", type=int, default=2, help="liczba ponowień przy błędach przejściowych")
    wspolne.add_argument("--bez-cache", action="store_true", help="pomiń pamięć podręczną")
    wspolne.add_argument("--bez-kolorow", action="store_true", help="wyłącz kolory w terminalu")

    parser = argparse.ArgumentParser(
        prog="weryfikator.py",
        description="Weryfikacja polskich podmiotów gospodarczych (wykaz VAT MF, KRS).",
        epilog=PRZYKLADY + "\nkody wyjścia: 0 ok, 1 wskaźnik WYSOKI, 2 błąd danych, 3 błąd sieci",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    sub = parser.add_subparsers(dest="polecenie", required=True, metavar="polecenie")

    p = sub.add_parser("sprawdz", parents=[wspolne], help="pełna weryfikacja podmiotu po NIP (domyślne)")
    p.add_argument("nip", help="NIP, z myślnikami lub bez")
    p.add_argument("--konto", help="numer rachunku z faktury do sprawdzenia")
    p.add_argument("--json", action="store_true", help="wynik w formacie JSON")
    p.add_argument("--html", metavar="PLIK", help="zapisz raport do pliku HTML")
    p.add_argument("--bez-krs", action="store_true", help="pomiń zapytanie do KRS")
    p.add_argument("--cichy", action="store_true", help="bez wydruku, tylko kod wyjścia")
    p.add_argument("--max-kont", type=int, default=10, help="limit wyświetlanych rachunków (domyślnie 10)")
    p.set_defaults(funkcja=cmd_sprawdz)

    p = sub.add_parser("nip", help="sprawdź sumę kontrolną NIP (offline)")
    p.add_argument("numer")
    p.set_defaults(funkcja=cmd_nip)

    p = sub.add_parser("regon", help="sprawdź sumę kontrolną REGON (offline)")
    p.add_argument("numer")
    p.set_defaults(funkcja=cmd_regon)

    p = sub.add_parser("iban", help="sprawdź sumę kontrolną rachunku NRB (offline)")
    p.add_argument("numer")
    p.set_defaults(funkcja=cmd_iban)

    p = sub.add_parser("krs", parents=[wspolne], help="odpis z KRS po numerze KRS")
    p.add_argument("numer")
    p.add_argument("--json", action="store_true", help="wynik w formacie JSON")
    p.set_defaults(funkcja=cmd_krs)

    p = sub.add_parser("partia", parents=[wspolne], help="weryfikacja listy podmiotów z pliku")
    p.add_argument("plik", help="plik tekstowy: NIP lub NIP;KONTO w każdej linii")
    p.add_argument("--csv", metavar="PLIK", help="zapisz wynik do pliku CSV (Excel)")
    p.add_argument("--opoznienie", type=float, default=0.3, help="przerwa między zapytaniami w sekundach")
    p.add_argument("--bez-krs", action="store_true", help="pomiń zapytania do KRS")
    p.set_defaults(funkcja=cmd_partia)

    p = sub.add_parser("cache", help="informacje o pamięci podręcznej lub jej czyszczenie")
    p.add_argument("akcja", nargs="?", choices=["info", "wyczysc"], default="info")
    p.set_defaults(funkcja=cmd_cache)

    p = sub.add_parser("wersja", help="wyświetl wersję programu")
    p.set_defaults(funkcja=cmd_wersja)
    return parser


def main(argv: list[str] | None = None) -> int:
    for strumien in (sys.stdout, sys.stderr):
        try:
            strumien.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    if os.name == "nt":
        os.system("")  # włącza obsługę kolorów ANSI w konsoli Windows

    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] not in POLECENIA and not argv[0].startswith("-"):
        argv.insert(0, "sprawdz")  # zgodność wsteczna: weryfikator.py NIP [opcje]

    args = zbuduj_parser().parse_args(argv)
    USTAWIENIA["timeout"] = getattr(args, "timeout", 10)
    USTAWIENIA["ponowienia"] = getattr(args, "ponowienia", 2)
    try:
        return args.funkcja(args)
    except urllib.error.HTTPError as wyjatek:
        blad(f"Błąd API (kod {wyjatek.code}). Spróbuj ponownie później.")
        return KOD_SIEC
    except urllib.error.URLError:
        blad("Brak połączenia z API. Sprawdź internet.")
        return KOD_SIEC


if __name__ == "__main__":
    sys.exit(main())
