# Monitoring zimy na Śląsku

GitHub Actions pobiera z Open-Meteo dane dla Częstochowy (50,81°N, 19,12°E) oraz Gliwic (50,29°N, 18,67°E) i Mstowa (50,8320°N, 19,2895°E). Harmonogram uruchamia pełną aktualizację co godzinę, o :57 czasu polskiego. Przebieg można też uruchomić przez Actions → Monitoring zimy na Śląsku → Run workflow.

- `latest.md` i `latest.json` zawierają ostatnią migawkę.
- `czestochowa.md` i `gliwice.md` zawierają pełne tabele dla danego miasta.
- `previous.md` pojawia się po zmianie daty i przechowuje ostatnią migawkę z poprzedniej dostępnej daty. Dla wcześniejszych migawek można użyć historii Git.

Każda prognoza obejmuje 14 dat i noc po ostatniej dacie. Dzień trwa od 07:00 do 19:00, noc od 19:00 do 07:00 następnego dnia (Europe/Warsaw). Maksimum i minimum uwzględniają obie granice czasowe. Sumy opadów używają wartości za godziny kończące się po początku okresu, aż do końca włącznie. Przy zmianie czasu noc ma 11 albo 13 godzin. Braki to kreska lub null. Szansa w prognozie ogólnej to maksimum godzinowych prawdopodobieństw w danym oknie.

Jawne modele to DWD ICON-EU (krótki termin), NOAA GFS (operacyjnie `ncep_gfs_global`), ECMWF IFS 9 km, GEFS 0,5° (31 członków) i ECMWF ENS 0,25° (51 członków). Dokładny cykl podajemy tylko po zweryfikowaniu odpowiedzi Single Runs. Prognoza ogólna pochodzi z Open-Meteo Best Match. Status kompletności dotyczy temperatury i opadów, a dostępność śniegu, jego pokrywy i rodzaju opadu widać osobno. Jeśli wszystkie źródła zawodzą, workflow zgłasza błąd i zachowuje ostatnie pliki z ich pierwotną datą.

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


## METEO 2 – IMGW i porównanie modeli

Miejscowości: Częstochowa (TERYT 2464), Gliwice (2466) i Mstów (2404,
powiat częstochowski, współrzędne centrum miejscowości). ICON-EU (DWD)
ma krótszy horyzont od modeli globalnych; nie ekstrapolujemy braków.
Na wykresach liniowych wiązek pokazujemy obszar P10–P90.

Prognozy modeli, ostrzeżenia meteorologiczne IMGW, radar SRI, pomiary SYNOP
i dostępne warstwy mapy są aktualizowane co godzinę (:57) wraz ze stroną. Ostrzeżenia obejmują
aktywne i przyszłe komunikaty dopasowane według TERYT. Dane starsze niż
100 minut lub niedostępny endpoint nie są potwierdzeniem braku zagrożeń.
Otwarta strona sprawdza ostrzeżenia bezpośrednio w IMGW przy wejściu i co pięć minut.
Aktualne ostrzeżenia i radar: https://meteo.imgw.pl/.

Warunki lokalne pochodzą z 15-minutowej prognozy Open-Meteo. Bieżący opad
obejmuje poprzedni kwadrans. Prognoza na godzinę później sumuje opad
z czterech kolejnych kwadransów i pokazuje najsilniejszy poryw w tym oknie.
Ciśnienie jest zredukowane do poziomu morza. Radar przedstawia obserwację,
a pozostałe warstwy mapy prognozę IMGW ICON 2,5 km dla wybranej pełnej godziny.
Kafelki i legendy są pobierane bezpośrednio z IMGW.

Ranking D+1 zapisuje pierwszą dostępną migawkę każdego dnia i porównuje
maksima/minima z kompletnymi godzinowymi pomiarami stacji SYNOP,
na tych samych dniach dla wszystkich modeli. MAE i bias są podawane
po co najmniej 7 kompletnych dniach; okno historii 90 dni.
Stacja Częstochowa jest używana dla Częstochowy i zastępczo dla Mstowa,
a Katowice jako zastępcza dla Gliwic. To porównanie z próbkami stacji,
nie pomiar dokładnie w punkcie siatki. Na razie oceniamy temperaturę
oraz wiatr; okresy sum opadów i pomiary porywów wymagają dodatkowych danych.

Źródło danych pomiarowych i ostrzeżeń: IMGW-PIB,
https://danepubliczne.imgw.pl/pl/apiinfo. Radar: IMGW-PIB (SRI).

## Źródła lokalne i odświeżanie awaryjne

Źródło bieżącej pogody i model prognozy godzinowej wybiera się osobno.
Dostępne są Best Match, DWD ICON-EU, DMI HARMONIE-AROME i Météo-France
ARPEGE Europe przez Open-Meteo oraz MET Norway (CC BY 4.0) bezpośrednio
z jego API. Dla bieżącej pogody można wybrać też pomiar IMGW SYNOP.
Karta IMGW wskazuje nazwę stacji i oznacza stacje zastępcze.

Wybrany model godzinowy zasila kartę najbliższego terminu i wykres 12 godzin.
Linia pokazuje temperaturę w °C, a słupki sumę opadu w mm za godzinę
kończącą się o wskazanej porze. Pod wykresem można rozwinąć tabelę. Brak
wartości jest oznaczony kreską. Godziny są wyświetlane w strefie Europe/Warsaw.
Domyślna prognoza jest zapisana w HTML. Strona online pobiera dane wybranego
modelu na żądanie i uzupełnia domyślną prognozę godzinową bezpośrednio z API,
gdy w migawce brakuje aktualnych terminów.

Gdy migawka GitHub Pages jest starsza niż 75 minut, strona pobiera prognozę
ogólną bezpośrednio z Open-Meteo.
Po zmianie `refresh-request.txt` GitHub Actions wykonuje pełną aktualizację.


### Watchdog GitHub Actions

Niezależny workflow [METEO – watchdog](https://github.com/piecu92/METEO/actions/workflows/meteo-watchdog.yml)
sprawdza co godzinę (:27) aktualność `latest.json` i znaczników czasu
map oraz obserwacji w `imgw.json` na gałęzi `main`. Próg to 75 minut;
kontrolowany jest też status obu źródeł IMGW. Przy zdrowych danych nic nie uruchamia.
W razie problemu wywołuje istniejący `weather.yml` przez `workflow_dispatch`
i sprawdza jego zakończenie oraz świeże dane. Nie uruchamia drugiego
kolektora, gdy trwa już aktualizacja; stosuje 15-minutową karencję po
zakończonym przebiegu i 45-minutową karencję po wywołaniu awaryjnym.
Nie modyfikuje pliku `refresh-request.txt`.

Jeśli odzyskiwanie nie powiedzie się, workflow kończy się błędem i otwiera
jedno zgłoszenie GitHub Issues przypisane właścicielowi (bez duplikatów);
zamyka je po przywróceniu zdrowych danych. Dostarczenie powiadomienia zależy
od ustawień powiadomień GitHub. Harmonogramy Actions mogą być opóźniane
przez GitHub; watchdog nie gwarantuje alertu podczas awarii całej platformy.
