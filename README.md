# Monitoring zimy na Śląsku

GitHub Actions pobiera z Open-Meteo dane dla Częstochowy (50,81°N, 19,12°E) i Gliwic (50,29°N, 18,67°E). Harmonogram działa codziennie o 06:17, 12:17 i 18:17 czasu polskiego. Przebieg można też uruchomić przez Actions → Monitoring zimy na Śląsku → Run workflow.

- `latest.md` i `latest.json` zawierają ostatnią migawkę.
- `czestochowa.md` i `gliwice.md` zawierają pełne tabele dla danego miasta.
- `previous.md` pojawia się po zmianie daty i przechowuje ostatnią migawkę z poprzedniej dostępnej daty. Dla wcześniejszych migawek można użyć historii Git.

Każda prognoza obejmuje 14 dat i noc po ostatniej dacie. Dzień trwa od 07:00 do 19:00, noc od 19:00 do 07:00 następnego dnia (Europe/Warsaw). Maksimum i minimum uwzględniają obie granice czasowe. Sumy opadów używają wartości za godziny kończące się po początku okresu, aż do końca włącznie. Przy zmianie czasu noc ma 11 albo 13 godzin. Braki to kreska lub null. Szansa w prognozie ogólnej to maksimum godzinowych prawdopodobieństw w danym oknie.

Jawne modele to NOAA GFS (operacyjnie `ncep_gfs_global`), ECMWF IFS 9 km, GEFS 0,5° (31 członków) i ECMWF ENS 0,25° (51 członków). Dokładny cykl podajemy tylko po zweryfikowaniu odpowiedzi Single Runs. Prognoza ogólna pochodzi z Open-Meteo Best Match. Status kompletności dotyczy temperatury i opadów, a dostępność śniegu, jego pokrywy i rodzaju opadu widać osobno. Jeśli wszystkie źródła zawodzą, workflow zgłasza błąd i zachowuje ostatnie pliki z ich pierwotną datą.

Do uruchomienia lokalnego wystarczy Python 3.10+ (na Windows może być potrzebne `tzdata`).

```sh
python3 collector.py --self-test
python3 collector.py --output .
```

Dane NOAA i ECMWF za pośrednictwem [Open-Meteo](https://open-meteo.com/). [Warunki publicznego API](https://open-meteo.com/en/terms).

## Interaktywny raport HTML

**[Otwórz aktualny raport online](https://piecu92.github.io/METEO/)** — publiczna strona z wykresami, bez logowania. Jest publikowana automatycznie po każdym udanym pobraniu prognoz.

`METEO-Slask.html` jest generowany automatycznie po każdym pobraniu. Pobierz go
z repozytorium lub z sekcji Artifacts ostatniego przebiegu Actions i otwórz
w przeglądarce. Nie wymaga połączenia z internetem po pobraniu. Możesz zmienić
miasto i model, zobaczyć wykresy temperatury, opadów, śniegu i wiatru oraz
pełną tabelę dzienną i nocną. Wiatr i porywy są w km/h na wysokości 10 m;
podano maksima okresów. Dla zespołów P50 [P10; P90] obliczono z maksimów
poszczególnych członków. Suma median okresów nie jest medianą łącznej sumy
opadu w zespole.

```sh
python3 dashboard.py
```
