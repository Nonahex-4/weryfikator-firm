"""Testy automatyczne weryfikatora firm.

Uruchomienie (z katalogu projektu):
    python -m unittest -v

Testy nie korzystają z sieci: odpowiedzi API są zastępowane danymi testowymi.
"""

import contextlib
import io
import json
import os
import tempfile
import unittest
import urllib.error
from datetime import date, timedelta
from unittest import mock

import weryfikator as w

NIP = "7451549097"
KONTO = "02883800052001000636690002"
KONTO_BLEDNE = "02883800052001000636690003"


def podmiot_testowy(**zmiany) -> dict:
    podmiot = {
        "name": "FIRMA TESTOWA SP. Z O.O.",
        "nip": NIP,
        "statusVat": "Czynny",
        "regon": "519452476",
        "krs": None,
        "workingAddress": "UL. TESTOWA 1, 00-001 MIASTO",
        "registrationLegalDate": "2002-05-20",
        "accountNumbers": [KONTO],
        "hasVirtualAccounts": False,
    }
    podmiot.update(zmiany)
    return podmiot


ODPOWIEDZ_KRS = {
    "odpis": {
        "naglowekA": {"dataRejestracjiWKRS": "15.09.2004"},
        "dane": {
            "dzial1": {
                "danePodmiotu": {"nazwa": "FIRMA TESTOWA", "formaPrawna": "SPÓŁKA Z OGRANICZONĄ ODPOWIEDZIALNOŚCIĄ"},
                "kapital": {"wysokoscKapitaluZakladowego": {"wartosc": "48856500,00", "waluta": "PLN"}},
            },
            "dzial2": {
                "reprezentacja": {
                    "sklad": [
                        {"nazwisko": {"nazwiskoICzlon": "K******"}, "imiona": {"imie": "J***"},
                         "funkcjaWOrganie": "PREZES ZARZĄDU"},
                    ]
                }
            },
        },
    }
}


def uruchom(*argv) -> tuple[int, str, str]:
    """Uruchamia main() i zwraca (kod, stdout, stderr)."""
    wyjscie, bledy = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(wyjscie), contextlib.redirect_stderr(bledy):
        kod = w.main(list(argv))
    return kod, wyjscie.getvalue(), bledy.getvalue()


class BazaTestow(unittest.TestCase):
    """Izoluje pamięć podręczną w katalogu tymczasowym."""

    def setUp(self):
        self.katalog = tempfile.TemporaryDirectory()
        self.addCleanup(self.katalog.cleanup)
        wzorzec = mock.patch.dict(os.environ, {"WERYFIKATOR_CACHE_DIR": self.katalog.name})
        wzorzec.start()
        self.addCleanup(wzorzec.stop)
        sen = mock.patch("weryfikator.time.sleep")
        sen.start()
        self.addCleanup(sen.stop)


class TestWalidacja(unittest.TestCase):
    def test_nip_poprawny(self):
        self.assertTrue(w.poprawny_nip(NIP))

    def test_nip_zla_suma_kontrolna(self):
        self.assertFalse(w.poprawny_nip("7451549098"))

    def test_nip_zla_dlugosc_i_znaki(self):
        for zly in ("123", "74515490971", "745154909A", ""):
            self.assertFalse(w.poprawny_nip(zly), zly)

    def test_regon_9_cyfr(self):
        self.assertTrue(w.poprawny_regon("519452476"))
        self.assertFalse(w.poprawny_regon("519452477"))

    def test_regon_14_cyfr(self):
        self.assertTrue(w.poprawny_regon("51945247600000"))
        self.assertFalse(w.poprawny_regon("51945247600001"))

    def test_regon_zla_dlugosc(self):
        self.assertFalse(w.poprawny_regon("12345"))

    def test_nrb_poprawny_z_odstepami(self):
        self.assertTrue(w.poprawny_nrb(KONTO))
        self.assertTrue(w.poprawny_nrb("02 8838 0005 2001 0006 3669 0002"))

    def test_nrb_bledny(self):
        self.assertFalse(w.poprawny_nrb(KONTO_BLEDNE))
        self.assertFalse(w.poprawny_nrb("123"))

    def test_formatowanie(self):
        self.assertEqual(w.formatuj_nip(NIP), "745-154-90-97")
        self.assertEqual(w.formatuj_nrb(KONTO), "02 8838 0005 2001 0006 3669 0002")
        self.assertEqual(w.formatuj_nrb("123"), "123")

    def test_parsowanie_kwoty(self):
        self.assertEqual(w.parsuj_kwote("48856500,00"), 48856500.0)
        self.assertEqual(w.parsuj_kwote("5 000,50"), 5000.5)
        self.assertEqual(w.parsuj_kwote(5000), 5000.0)
        self.assertIsNone(w.parsuj_kwote("brak"))
        self.assertIsNone(w.parsuj_kwote(None))

    def test_dni_od_obsluguje_oba_formaty(self):
        wczoraj = date.today() - timedelta(days=1)
        self.assertEqual(w.dni_od(wczoraj.isoformat()), 1)
        self.assertEqual(w.dni_od(wczoraj.strftime("%d.%m.%Y")), 1)
        self.assertIsNone(w.dni_od("nie-data"))
        self.assertIsNone(w.dni_od(None))


class TestWskazniki(unittest.TestCase):
    def poziomy(self, uwagi):
        return [poziom for poziom, _ in uwagi]

    def test_podmiot_czysty_nie_ma_wskaznikow(self):
        self.assertEqual(w.wskazniki(podmiot_testowy(), None, None), [])

    def test_status_inny_niz_czynny_jest_wysoki(self):
        uwagi = w.wskazniki(podmiot_testowy(statusVat="Zwolniony"), None, None)
        self.assertEqual(self.poziomy(uwagi), ["WYSOKI"])

    def test_wykreslenie_i_odmowa_rejestracji(self):
        podmiot = podmiot_testowy(removalDate="2024-01-01", removalBasis="art. 96",
                                  registrationDenialDate="2023-01-01")
        self.assertEqual(self.poziomy(w.wskazniki(podmiot, None, None)).count("WYSOKI"), 2)

    def test_konto_poza_wykazem(self):
        uwagi = w.wskazniki(podmiot_testowy(), None, False)
        self.assertIn("WYSOKI", self.poziomy(uwagi))

    def test_blad_sumy_kontrolnej_rachunku(self):
        uwagi = w.wskazniki(podmiot_testowy(), None, None, nrb_ok=False)
        self.assertEqual(uwagi[0][0], "WYSOKI")
        self.assertIn("sumę kontrolną", uwagi[0][1])

    def test_brak_rachunkow_jest_sredni(self):
        uwagi = w.wskazniki(podmiot_testowy(accountNumbers=[]), None, None)
        self.assertEqual(self.poziomy(uwagi), ["SREDNI"])

    def test_mloda_firma(self):
        nowa = (date.today() - timedelta(days=30)).isoformat()
        uwagi = w.wskazniki(podmiot_testowy(registrationLegalDate=nowa), None, None)
        self.assertEqual(self.poziomy(uwagi), ["SREDNI"])

    def test_rachunki_wirtualne_to_info(self):
        uwagi = w.wskazniki(podmiot_testowy(hasVirtualAccounts=True), None, None)
        self.assertEqual(self.poziomy(uwagi), ["INFO"])

    def test_niski_kapital_z_przecinkiem_dziesietnym(self):
        krs = {"kapital": "5000,00", "waluta": "PLN", "data_rejestracji": "01.01.2000"}
        self.assertEqual(self.poziomy(w.wskazniki(podmiot_testowy(), krs, None)), ["INFO"])

    def test_wysoki_kapital_bez_wskaznika(self):
        krs = {"kapital": "48856500,00", "waluta": "PLN", "data_rejestracji": "15.09.2004"}
        self.assertEqual(w.wskazniki(podmiot_testowy(), krs, None), [])

    def test_sortowanie_wedlug_waznosci(self):
        podmiot = podmiot_testowy(statusVat="Zwolniony", hasVirtualAccounts=True, accountNumbers=[])
        poziomy = self.poziomy(w.wskazniki(podmiot, None, None))
        self.assertEqual(poziomy, sorted(poziomy, key=lambda p: w.POZIOMY[p]))

    def test_kod_wyjscia(self):
        self.assertEqual(w.kod_wyjscia([("INFO", "x"), ("SREDNI", "y")]), w.KOD_OK)
        self.assertEqual(w.kod_wyjscia([("WYSOKI", "x")]), w.KOD_OSTRZEZENIA)


class TestKrs(BazaTestow):
    def test_parsowanie_odpowiedzi(self):
        with mock.patch("weryfikator.zapytaj", return_value=ODPOWIEDZ_KRS):
            krs = w.pobierz_krs("123456", uzyj_cache=False)
        self.assertEqual(krs["numer"], "0000123456")
        self.assertEqual(krs["forma_prawna"], "SPÓŁKA Z OGRANICZONĄ ODPOWIEDZIALNOŚCIĄ")
        self.assertEqual(krs["data_rejestracji"], "15.09.2004")
        self.assertEqual(krs["kapital"], "48856500,00")
        self.assertEqual(krs["zarzad"], ["J*** K****** (PREZES ZARZĄDU)"])

    def test_brak_podmiotu_zwraca_none(self):
        blad = urllib.error.HTTPError("url", 404, "Not Found", {}, None)
        with mock.patch("weryfikator.zapytaj", side_effect=blad):
            self.assertIsNone(w.pobierz_krs("1", uzyj_cache=False))

    def test_inny_blad_http_jest_propagowany(self):
        blad = urllib.error.HTTPError("url", 500, "Error", {}, None)
        with mock.patch("weryfikator.zapytaj", side_effect=blad):
            with self.assertRaises(urllib.error.HTTPError):
                w.pobierz_krs("1", uzyj_cache=False)

    def test_pusta_odpowiedz_nie_powoduje_wyjatku(self):
        with mock.patch("weryfikator.zapytaj", return_value={}):
            krs = w.pobierz_krs("1", uzyj_cache=False)
        self.assertIsNone(krs["kapital"])
        self.assertEqual(krs["zarzad"], [])


class TestPamiecPodreczna(BazaTestow):
    def test_zapis_i_odczyt(self):
        w.cache_zapis("klucz", {"a": 1})
        self.assertEqual(w.cache_odczyt("klucz"), {"a": 1})

    def test_wygasniecie_wpisu(self):
        w.cache_zapis("klucz", {"a": 1})
        self.assertIsNone(w.cache_odczyt("klucz", ttl=-1))

    def test_brak_wpisu(self):
        self.assertIsNone(w.cache_odczyt("nie-ma"))

    def test_drugie_zapytanie_nie_korzysta_z_sieci(self):
        odpowiedz = {"result": {"subject": podmiot_testowy()}}
        with mock.patch("weryfikator.zapytaj", return_value=odpowiedz) as zapytanie:
            w.pobierz_podmiot(NIP)
            w.pobierz_podmiot(NIP)
        self.assertEqual(zapytanie.call_count, 1)

    def test_bez_cache_pyta_za_kazdym_razem(self):
        odpowiedz = {"result": {"subject": podmiot_testowy()}}
        with mock.patch("weryfikator.zapytaj", return_value=odpowiedz) as zapytanie:
            w.pobierz_podmiot(NIP, uzyj_cache=False)
            w.pobierz_podmiot(NIP, uzyj_cache=False)
        self.assertEqual(zapytanie.call_count, 2)

    def test_brak_podmiotu_tez_trafia_do_cache(self):
        with mock.patch("weryfikator.zapytaj", return_value={"result": {"subject": None}}) as zapytanie:
            self.assertIsNone(w.pobierz_podmiot(NIP))
            self.assertIsNone(w.pobierz_podmiot(NIP))
        self.assertEqual(zapytanie.call_count, 1)


class TestRaporty(unittest.TestCase):
    def wynik(self, **zmiany):
        podmiot = podmiot_testowy(**zmiany)
        return {"nip": NIP, "podmiot": podmiot, "krs": None, "konto": None,
                "konto_nrb_ok": None, "konto_w_wykazie": None,
                "wskazniki": w.wskazniki(podmiot, None, None), "uwagi_systemowe": []}

    def test_raport_zawiera_podstawowe_pola(self):
        tekst = w.raport_tekst(w.linie_raportu(self.wynik()))
        for fragment in ("FIRMA TESTOWA", "745", "Czynny", "519452476", "brak"):
            self.assertIn(fragment, tekst)

    def test_limit_rachunkow(self):
        konta = [KONTO] * 15
        wiersze = w.linie_raportu(self.wynik(accountNumbers=konta), max_kont=3)
        self.assertEqual(sum(1 for e, _ in wiersze if e == "Rachunek"), 4)  # 3 + linia "i N kolejnych"
        self.assertIn(("Liczba rachunków", "15"), wiersze)

    def test_wynik_sprawdzenia_konta(self):
        wynik = self.wynik()
        wynik.update(konto=KONTO, konto_nrb_ok=True, konto_w_wykazie=True)
        self.assertIn(("Wynik sprawdzenia", "figuruje w wykazie"), w.linie_raportu(wynik))
        wynik.update(konto_w_wykazie=False)
        self.assertIn(("Wynik sprawdzenia", "NIE figuruje w wykazie"), w.linie_raportu(wynik))
        wynik.update(konto=KONTO_BLEDNE, konto_nrb_ok=False, konto_w_wykazie=None)
        opis = dict(w.linie_raportu(wynik))["Wynik sprawdzenia"]
        self.assertIn("niepoprawna suma kontrolna", opis)

    def test_kolory_tylko_dla_wskaznikow(self):
        wiersze = [("Nazwa", "X"), ("Wskaźnik [WYSOKI]", "Y")]
        bez = w.raport_tekst(wiersze, kolory=False)
        z = w.raport_tekst(wiersze, kolory=True)
        self.assertNotIn("\033[", bez)
        self.assertEqual(z.count("\033[91m"), 1)

    def test_html_escapuje_znaki_specjalne(self):
        wiersze = [("Nazwa", "<script>alert(1)</script> & Spółka")]
        dokument = w.raport_html(wiersze, NIP)
        self.assertNotIn("<script>", dokument)
        self.assertIn("&lt;script&gt;", dokument)
        self.assertIn("&amp;", dokument)

    def test_html_oznacza_poziom_wskaznika(self):
        dokument = w.raport_html([("Wskaźnik [WYSOKI]", "x")], NIP)
        self.assertIn('class="wysoki"', dokument)

    def test_json_wskaznikow_jest_serializowalny(self):
        wynik = self.wynik(statusVat="Zwolniony")
        tekst = json.dumps(w.wynik_do_json(wynik), ensure_ascii=False)
        self.assertIn('"poziom": "WYSOKI"', tekst)


class TestWeryfikacja(BazaTestow):
    def odpowiedzi(self, podmiot, konto_przypisane=True):
        def zapytanie(url):
            if "/check/nip/" in url:
                return {"result": {"accountAssigned": "TAK" if konto_przypisane else "NIE"}}
            if "api-krs" in url:
                return ODPOWIEDZ_KRS
            return {"result": {"subject": podmiot}}
        return zapytanie

    def test_pelna_weryfikacja_ze_spolka(self):
        podmiot = podmiot_testowy(krs="0000123456")
        with mock.patch("weryfikator.zapytaj", side_effect=self.odpowiedzi(podmiot)):
            wynik = w.weryfikuj(NIP, KONTO)
        self.assertEqual(wynik["krs"]["forma_prawna"], "SPÓŁKA Z OGRANICZONĄ ODPOWIEDZIALNOŚCIĄ")
        self.assertTrue(wynik["konto_w_wykazie"])
        self.assertEqual(wynik["wskazniki"], [])

    def test_nieznany_podmiot(self):
        with mock.patch("weryfikator.zapytaj", return_value={"result": {"subject": None}}):
            self.assertIsNone(w.weryfikuj(NIP))

    def test_bledny_numer_konta_nie_wywoluje_zapytania_o_konto(self):
        wywolane = []

        def zapytanie(url):
            wywolane.append(url)
            return {"result": {"subject": podmiot_testowy()}}

        with mock.patch("weryfikator.zapytaj", side_effect=zapytanie):
            wynik = w.weryfikuj(NIP, KONTO_BLEDNE)
        self.assertFalse(any("/check/" in url for url in wywolane))
        self.assertFalse(wynik["konto_nrb_ok"])
        self.assertEqual(w.kod_wyjscia(wynik["wskazniki"]), w.KOD_OSTRZEZENIA)

    def test_awaria_krs_nie_przerywa_raportu(self):
        podmiot = podmiot_testowy(krs="0000123456")

        def zapytanie(url):
            if "api-krs" in url:
                raise urllib.error.URLError("brak sieci")
            return {"result": {"subject": podmiot}}

        with mock.patch("weryfikator.zapytaj", side_effect=zapytanie):
            wynik = w.weryfikuj(NIP)
        self.assertIsNone(wynik["krs"])
        self.assertEqual(len(wynik["uwagi_systemowe"]), 1)


class TestCli(BazaTestow):
    def test_zgodnosc_wsteczna_bez_polecenia(self):
        odpowiedz = {"result": {"subject": podmiot_testowy()}}
        with mock.patch("weryfikator.zapytaj", return_value=odpowiedz):
            kod, wyjscie, _ = uruchom(NIP)
        self.assertEqual(kod, w.KOD_OK)
        self.assertIn("FIRMA TESTOWA", wyjscie)

    def test_niepoprawny_nip(self):
        kod, _, bledy = uruchom("sprawdz", "1234567890")
        self.assertEqual(kod, w.KOD_DANE)
        self.assertIn("Niepoprawny NIP", bledy)

    def test_nieznaleziony_podmiot(self):
        with mock.patch("weryfikator.zapytaj", return_value={"result": {"subject": None}}):
            kod, _, bledy = uruchom(NIP)
        self.assertEqual(kod, w.KOD_DANE)
        self.assertIn("Nie znaleziono", bledy)

    def test_kod_wyjscia_przy_wskazniku_wysokim(self):
        odpowiedz = {"result": {"subject": podmiot_testowy(statusVat="Zwolniony")}}
        with mock.patch("weryfikator.zapytaj", return_value=odpowiedz):
            kod, _, _ = uruchom(NIP, "--cichy")
        self.assertEqual(kod, w.KOD_OSTRZEZENIA)

    def test_tryb_cichy_nic_nie_drukuje(self):
        odpowiedz = {"result": {"subject": podmiot_testowy()}}
        with mock.patch("weryfikator.zapytaj", return_value=odpowiedz):
            kod, wyjscie, _ = uruchom(NIP, "--cichy")
        self.assertEqual((kod, wyjscie), (w.KOD_OK, ""))

    def test_json(self):
        odpowiedz = {"result": {"subject": podmiot_testowy()}}
        with mock.patch("weryfikator.zapytaj", return_value=odpowiedz):
            kod, wyjscie, _ = uruchom(NIP, "--json")
        self.assertEqual(json.loads(wyjscie)["podmiot"]["nip"], NIP)

    def test_zapis_html(self):
        sciezka = os.path.join(self.katalog.name, "raport.html")
        odpowiedz = {"result": {"subject": podmiot_testowy()}}
        with mock.patch("weryfikator.zapytaj", return_value=odpowiedz):
            uruchom(NIP, "--html", sciezka)
        with open(sciezka, encoding="utf-8") as plik:
            self.assertIn("<table>", plik.read())

    def test_blad_sieci(self):
        with mock.patch("weryfikator.zapytaj", side_effect=urllib.error.URLError("x")):
            kod, _, bledy = uruchom(NIP)
        self.assertEqual(kod, w.KOD_SIEC)
        self.assertIn("Brak połączenia", bledy)

    def test_blad_http(self):
        blad = urllib.error.HTTPError("url", 503, "x", {}, None)
        with mock.patch("weryfikator.zapytaj", side_effect=blad):
            kod, _, bledy = uruchom(NIP)
        self.assertEqual(kod, w.KOD_SIEC)
        self.assertIn("503", bledy)

    def test_polecenia_offline(self):
        self.assertEqual(uruchom("nip", "745-154-90-97")[0], w.KOD_OK)
        self.assertEqual(uruchom("nip", "7451549098")[0], w.KOD_DANE)
        self.assertEqual(uruchom("regon", "519452476")[0], w.KOD_OK)
        self.assertEqual(uruchom("iban", KONTO)[0], w.KOD_OK)
        self.assertEqual(uruchom("iban", KONTO_BLEDNE)[0], w.KOD_DANE)

    def test_polecenie_krs(self):
        with mock.patch("weryfikator.zapytaj", return_value=ODPOWIEDZ_KRS):
            kod, wyjscie, _ = uruchom("krs", "123456")
        self.assertEqual(kod, w.KOD_OK)
        self.assertIn("0000123456", wyjscie)

    def test_krs_niepoprawny_numer(self):
        self.assertEqual(uruchom("krs", "abc")[0], w.KOD_DANE)
        self.assertEqual(uruchom("krs", "12345678901")[0], w.KOD_DANE)

    def test_wersja(self):
        kod, wyjscie, _ = uruchom("wersja")
        self.assertEqual(kod, w.KOD_OK)
        self.assertIn(w.WERSJA, wyjscie)

    def test_cache_info_i_czyszczenie(self):
        w.cache_zapis("k", {"a": 1})
        self.assertIn("Wpisy: 1", uruchom("cache")[1])
        self.assertIn("wyczyszczona", uruchom("cache", "wyczysc")[1])
        self.assertIn("Wpisy: 0", uruchom("cache", "info")[1])


class TestPartia(BazaTestow):
    def zapisz_liste(self, tresc: str) -> str:
        sciezka = os.path.join(self.katalog.name, "lista.txt")
        with open(sciezka, "w", encoding="utf-8") as plik:
            plik.write(tresc)
        return sciezka

    def test_wczytywanie_listy(self):
        sciezka = self.zapisz_liste(f"# komentarz\n\n{NIP}\n745-154-90-97;{KONTO}\n{NIP},{KONTO}\n")
        pozycje = w.wczytaj_liste(sciezka)
        self.assertEqual(pozycje, [(3, NIP, None), (4, NIP, KONTO), (5, NIP, KONTO)])

    def test_przetwarzanie_mieszanych_przypadkow(self):
        pozycje = [(1, NIP, None), (2, "1234567890", None), (3, "5260250274", None)]

        def zapytanie(url):
            if NIP in url:
                return {"result": {"subject": podmiot_testowy()}}
            return {"result": {"subject": None}}

        with mock.patch("weryfikator.zapytaj", side_effect=zapytanie):
            wiersze = w.przetworz_partie(pozycje)
        self.assertEqual(wiersze[0]["kod"], w.KOD_OK)
        self.assertEqual(wiersze[1]["blad"], "niepoprawny NIP")
        self.assertEqual(wiersze[2]["blad"], "nie znaleziono w wykazie")

    def test_blad_sieci_w_jednej_pozycji_nie_przerywa_reszty(self):
        pozycje = [(1, NIP, None), (2, "5260250274", None)]
        wywolania = {"n": 0}

        def zapytanie(url):
            wywolania["n"] += 1
            if wywolania["n"] == 1:
                raise urllib.error.URLError("x")
            return {"result": {"subject": None}}

        with mock.patch("weryfikator.zapytaj", side_effect=zapytanie):
            wiersze = w.przetworz_partie(pozycje, uzyj_cache=False)
        self.assertEqual(wiersze[0]["kod"], w.KOD_SIEC)
        self.assertEqual(wiersze[1]["blad"], "nie znaleziono w wykazie")

    def test_polecenie_partia_zapisuje_csv_dla_excela(self):
        sciezka = self.zapisz_liste(f"{NIP}\n")
        wynik_csv = os.path.join(self.katalog.name, "wynik.csv")
        odpowiedz = {"result": {"subject": podmiot_testowy(statusVat="Zwolniony")}}
        with mock.patch("weryfikator.zapytaj", return_value=odpowiedz):
            kod, wyjscie, _ = uruchom("partia", sciezka, "--csv", wynik_csv)
        self.assertEqual(kod, w.KOD_OSTRZEZENIA)
        with open(wynik_csv, "rb") as plik:
            zawartosc = plik.read()
        self.assertTrue(zawartosc.startswith(b"\xef\xbb\xbf"))  # BOM dla Excela
        self.assertIn(b"nip;nazwa;status_vat", zawartosc)
        self.assertIn(NIP.encode(), zawartosc)

    def test_brak_pliku(self):
        self.assertEqual(uruchom("partia", "nie_ma_takiego_pliku.txt")[0], w.KOD_DANE)

    def test_pusty_plik(self):
        self.assertEqual(uruchom("partia", self.zapisz_liste("# tylko komentarz\n"))[0], w.KOD_DANE)


class TestPonawianie(unittest.TestCase):
    def test_ponawia_przy_bledzie_przejsciowym_i_konczy_sukcesem(self):
        blad = urllib.error.HTTPError("url", 503, "x", {}, None)
        odpowiedz = mock.MagicMock()
        odpowiedz.__enter__.return_value = io.StringIO('{"ok": true}')
        with mock.patch("weryfikator.urllib.request.urlopen", side_effect=[blad, odpowiedz]) as otwarcie, \
                mock.patch("weryfikator.time.sleep"), \
                mock.patch.dict(w.USTAWIENIA, {"ponowienia": 2, "timeout": 1}):
            self.assertEqual(w.zapytaj("https://przyklad.test"), {"ok": True})
        self.assertEqual(otwarcie.call_count, 2)

    def test_nie_ponawia_bledu_klienta(self):
        blad = urllib.error.HTTPError("url", 404, "x", {}, None)
        with mock.patch("weryfikator.urllib.request.urlopen", side_effect=blad) as otwarcie, \
                mock.patch("weryfikator.time.sleep"), \
                mock.patch.dict(w.USTAWIENIA, {"ponowienia": 2, "timeout": 1}):
            with self.assertRaises(urllib.error.HTTPError):
                w.zapytaj("https://przyklad.test")
        self.assertEqual(otwarcie.call_count, 1)

    def test_poddaje_sie_po_wyczerpaniu_prob(self):
        with mock.patch("weryfikator.urllib.request.urlopen", side_effect=urllib.error.URLError("x")) as otwarcie, \
                mock.patch("weryfikator.time.sleep"), \
                mock.patch.dict(w.USTAWIENIA, {"ponowienia": 2, "timeout": 1}):
            with self.assertRaises(urllib.error.URLError):
                w.zapytaj("https://przyklad.test")
        self.assertEqual(otwarcie.call_count, 3)


if __name__ == "__main__":
    unittest.main()
