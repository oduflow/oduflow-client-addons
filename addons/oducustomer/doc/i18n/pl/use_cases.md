<!-- i18n source=use_cases.md sha=ab50ce8654ea lang=pl -->
# Przykłady zastosowań OduCustomer

Wybierz zadanie. Każdy przykład zawiera dane początkowe, instrukcje dla użytkownika Odoo i sposób sprawdzenia wyniku. Nazwy elementów interfejsu podano po angielsku.

| Zadanie | Gdzie szukać |
| --- | --- |
| Zaimportować bazę klientów, sprawdzić profil i wyjaśnić dobór odbiorców | [People](#people) |
| Zbierać zapisy i porównać ich źródła | [Signup forms](#signup-forms) |
| Wybrać moment wejścia, ponowić start i zatrzymać kampanię | [Campaigns](#campaigns) |
| Sprawdzić ścieżkę, poczekać na reakcję i zmienić dane | [Workflow](#workflow) |
| Wstawić dane zamówienia, obliczyć kwotę i dobrać produkty | [Query Objects](#query-objects) |
| Przygotować wiadomość, sprawdzić tłumaczenie i zarządzać wysyłką | [Email](#email) |
| Zmierzyć efekt i wybrać zwycięzcę | [Experiments](#experiments) |
| Przeprowadzić wysyłkę, przypomnieć o rejestracji, publikować przegląd wiadomości | [Broadcasts](#broadcasts) |
| Podłączyć aplikację i dołączyć fakturę do wiadomości | [API](#api) |
| Wyjaśnić liczby na schemacie i przypisać przychód do wiadomości | [Reports](#reports) |
| Znaleźć źródło opóźnienia, zbadać odmowę SMTP i prześledzić drogę kontaktu | [Email service](#email-service) |

Aby sprawdzić ścieżkę bez wysyłki, zacznij od przykładu 12. Do testów samej wiadomości użyj oddzielnej bazy testowej, fikcyjnych adresów takich jak `alex@example.test` i serwera SMTP podłączonego wyłącznie do Mailpit. **Send to Mailpit** faktycznie tworzy kampanię testową oraz wpis w rejestrze dostaw. Status **SMTP accepted** oznacza, że serwer pocztowy przyjął wiadomość.

## People

### 1. Aktualizacja listy klientów po eksporcie z CRM

W **People → Import CSV** wczytaj plik UTF-8 z kolumnami `external_id`, `name`, `email`, `attribute.city` i `json.points`. Dla klienta `C-42` wpisz miasto Warsaw i liczbę 150. Przy kolejnym imporcie zachowaj identyfikator i zmień liczbę punktów na 180. W **Preview import** sprawdź liczbę aktualizacji, a w **Row errors** przejrzyj duplikaty i próby zmiany adresu. Wybierz **Import profiles**.

Po aktualizacji zobaczysz jeden profil klienta ze 180 punktami. Pusta komórka zachowuje poprzednią wartość. Od nowego klienta trzeba osobno uzyskać zgodę na wysyłkę. Kolumna zgody w pliku jej nie nadaje.

### 2. Ustalenie, dlaczego kontakt zniknął z listy odbiorców

Otwórz **People → Overview** i sprawdź adres, zgodę oraz tematy subskrypcji. W **Attributes → Recent attribute changes** porównaj poprzednią i nową wartość `plan`. W **Changed by** znajdziesz nazwę użytkownika albo nazwę kampanii i numer kroku. Wartości `false`, `0` i brak klucza mają różne znaczenie.

Porównaj **Segments** z regułami doboru odbiorców. W **Activity** znajdź zdarzenie lub wycofanie zgody, w **Journeys → View path** sprawdź decyzję podjętą w danym kroku, a w **Sent** otwórz wynik konkretnej dostawy. W ten sposób odróżnisz zmianę planu przed wejściem od pominięcia wiadomości w trakcie kampanii.

### 3. Wyszukanie stałych klientów bez zwrotów

W **Forms and data → Data Index** sprawdź, czy w zdarzeniu `purchase` właściwość `amount` ma wartość liczbową. W segmencie dynamicznym połącz trzy wymagania operatorem AND. Atrybut `plan` ma wartość `pro`, w ciągu 30 dni klient dokonał co najmniej dwóch zakupów z `amount` wynoszącym co najmniej 50 każdy i nie zarejestrowano zdarzeń `refund`.

Przy zakupach za 45 i 70 tylko jeden spełnia warunek. Sprawdź kontakt za pomocą **Explain membership**, a następnie przejrzyj **Preview audience** z uwzględnieniem subskrypcji. Aby porównać dane z CRM, wybierz **Export CSV** i ogranicz eksport do tego segmentu oraz wybranych atrybutów.

## Signup forms

### 4. Zbieranie zapisów na webinar w dwóch językach

W **Email service → Public form layout** prześlij wspólne logo oraz wpisz tekst nagłówka i stopki. W **Forms and data → Signup forms** dodaj wymagane pole „Firma” z kluczem **Attribute key** `company`. W **Design** wybierz kolory tekstu, obramowań, tła pól i przycisku. Aby użyć wspólnego układu, pozostaw nagłówek i stopkę formularza puste.

Przetłumacz tytuł i etykiety pól, sprawdź **Preview language** i opublikuj formularz. Otwórz **Copy language link** dla języka polskiego. Przy zmianie języka wpisane odpowiedzi zostaną zachowane. Wiadomość z prośbą o potwierdzenie przyjdzie w wybranym języku.

### 5. Wysłanie powitania po potwierdzeniu adresu

W **Campaigns** wybierz **Confirmed signup form**, wskaż opublikowany formularz i zaplanuj kampanię przed rejestracją. Wypełnij formularz i wyraź zgodę. W Mailpit otwórz link z pierwszej wiadomości i sprawdź dane zgłoszenia. Dopiero po wybraniu **Confirm signup** sprawdź, czy pojawił się nowy przebieg kampanii i wiadomość powitalna.

Potwierdzenie tworzy profil lub aktualizuje istniejący profil, jeśli dokładnie jeden adres pasuje. Kontakt wchodzi do tej kampanii tylko raz. Jeśli kampania dotyczy określonego tematu, kontakt musi go już subskrybować.

### 6. Porównanie reklamy i linku partnerskiego do tego samego formularza

W **Contact fields** dodaj opcjonalny klucz `campaign_source` i wpisz `utm_campaign` w **Hidden URL parameter**. Użyj linków zawierających `?lang=pl&utm_campaign=spring` i `?lang=pl&utm_campaign=partner`. W **Branch** lub **Multi-Split** wybierz **Signup source at entry** i ten sam klucz. Zaplanuj oddzielną ścieżkę dla zwykłego linku.

W **Journeys** oznaczenie źródła w chwili wejścia pozostanie widoczne nawet po zmianie profilu. Zwykły link nie dziedziczy poprzedniego źródła z profilu. Odwiedzający może zmienić parametr w pasku adresu, więc nie przyznawaj na jego podstawie dostępu.

### 7. Sprawdzenie, na którym etapie ubywa zgłoszeń

Otwórz **Signup forms → Source statistics**. Załóżmy, że od partnera pochodzą trzy przyjęte zgłoszenia, dwa potwierdzenia i jedno potwierdzenie prowadzące do wejścia do kampanii. **Email confirmed** pokaże 66,7% zgłoszeń, a **Entered a campaign** pokaże 50% potwierdzeń. Wejście do dwóch kampanii po jednym potwierdzeniu liczy się w tej statystyce jako jedno udane wejście.

Przy niskim pierwszym wskaźniku sprawdź dostarczenie wiadomości z prośbą o potwierdzenie. Przy niskim drugim sprawdź moment publikacji, temat subskrypcji i wcześniejsze wejścia. Kreska oznacza, że brakuje jeszcze danych do obliczenia wskaźnika.

### 8. Pozostawienie klientowi aktualności o produkcie bez promocji

Utwórz dwa tematy w **Subscription topics**. Otwórz **Email preferences** w wiadomości, zostaw aktualności, odznacz promocje i wybierz **Save preferences**. W **People → Activity** sprawdź wybrane tematy i język, w którym podjęto decyzję.

Szybkie wypisanie się w programie pocztowym wycofuje ogólną zgodę i zachowuje wybór tematów. Po ponownym zapisie stare żądanie wypisania nie wycofa nowej zgody. Potwierdzenia rejestracji i wiadomości transakcyjne nie zawierają tego skrótu.

## Campaigns

### 9. Oferta przedłużenia umowy trzy dni przed jej wygaśnięciem

Zapisz datę wygaśnięcia w atrybucie `renewal_date`. Wybierz **Contact attribute date**, podaj klucz, ustaw przesunięcie **Before the date** o trzy dni kalendarzowe i wybierz **Once per attribute date**. Dla daty 20 maja oczekuj wejścia 17 maja. Po przedłużeniu umowy podaj nową datę.

Sprawdź daty w **Participants**. Zmiana innego atrybutu przy niezmienionym terminie wygaśnięcia umowy nie utworzy drugiego przebiegu dla tego samego terminu.

### 10. Przypomnienia po powrocie do segmentu z tygodniowym odstępem

Dla odbiorców, którzy nie dokończyli zakupu, wybierz **Enter segment → On every segment entry**. W **Minimum re-entry interval** ustaw siedem dni i włącz **Exit on leaving segment**. Pamiętaj, że obecni członkowie segmentu kwalifikują się już w momencie publikacji.

Po zakupie klient powinien opuścić segment i przestać otrzymywać przypomnienia. Powrót dwa dni po wejściu pojawi się w **Activity** jako pominięty. Po tygodniu sama obecność w segmencie nie wystarczy. Klient musi ponownie opuścić segment i do niego wrócić.

### 11. Przeniesienie udanej sekwencji i zastąpienie aktywnej wersji

W **Workflow designer → Copy steps** wybierz potrzebne kroki i skopiuj je do wersji roboczej. Połącz początek fragmentu z resztą schematu. Sprawdź wyjścia prowadzące do pominiętych węzłów i warunki odwołujące się do nieskopiowanej wiadomości. Połączenia w obrębie wybranej grupy zostaną zachowane.

Aby utworzyć pełną kopię, użyj **New revision**. Nową wersję roboczą publikuje się osobno. Aby uniknąć dwukrotnego włączenia tych samych odbiorców, skoordynuj zatrzymanie pierwotnej kampanii ze startem nowej. **Finish current journeys** pozwala obecnym uczestnikom dokończyć ścieżkę. **Exit immediately** kończy przebiegi, ale wcześniej zatwierdzona wysyłka może jeszcze dojść do skutku.

## Workflow

### 12. Sprawdzenie schematu bez wysyłania wiadomości

W zapisanym szkicu połącz **Branch** z dwiema różnymi wiadomościami. Sprawdź, czy liczbowy atrybut profilu `points` wynosi co najmniej 100. W gałęzi **Yes** umieść wiadomość o nagrodach, w **No** powitanie. Po nagrodach dodaj **Wait Until** dla zdarzenia `purchase`. Ścieżkę zakupu połącz z podziękowaniem, a po 120 minutach bez zakupu zaplanuj przypomnienie.

Otwórz **Workflow designer → Symulator** i wybierz kontakt, który wyraził zgodę i nie ma jeszcze zakupów. W polu **Atrybuty kontaktu** wpisz `{"points":99}`. Uruchom symulację. Na ścieżce powinno być tylko powitanie. Kliknij **Edytuj scenariusz**, ustaw `{"points":100}` i uruchom ponownie. Teraz oczekuj wiadomości o nagrodach i po dwóch godzinach przypomnienia.

Dodaj `purchase` w 30. minucie w sekcji **Symulowane zdarzenia**. Kliknij **Odtwórz** i prześledź zaznaczoną ścieżkę do podziękowania. Sprawdź czas oczekiwania i otwórz podgląd tekstu. Zapisane saldo, dziennik wysyłki i liczniki pozostaną bez zmian.

### 13. Reakcja na zainteresowanie konkretnym linkiem

W zaproszeniu umieść dwa linki, jeden do programu, drugi do rejestracji. W **Wait Until → Ordered paths** ustaw czas oczekiwania na dwie doby. W pierwszej ścieżce wybierz **Specific email → Clicked** i w **Clicked link** wskaż rejestrację. W drugiej wybierz program, w trzeciej **Elapsed time** po 1440 minutach. Podłącz przypomnienie do trzeciej ścieżki i skonfiguruj wyjście **Timeout**.

Jeśli w chwili sprawdzenia znane są oba kliknięcia, decyduje pierwszy wiersz. Liczy się cały adres URL z parametrami. **Branch** z takim samym warunkiem sprawdzi już zapisane kliknięcie od razu przy wejściu, bez oczekiwania na reakcję.

### 14. Przypomnienie na godzinę przed webinarem, o ile go nie odwołano

Uruchom kampanię po zdarzeniu `registered`. Przekaż w nim `starts_at` o wartości `2027-05-10T18:00:00+02:00`. W **Wait Until** na pierwszym miejscu ustaw warunek odwołania, a następnie **Trigger event time → Before** na 60 minut. Ustaw limit oczekiwania z zapasem przed rozpoczęciem spotkania i zakończ tę ścieżkę bez przypomnienia.

Oczekiwany czas przejścia drugą ścieżką to 17:00 we wskazanej strefie. Przy opóźnieniu warunek zostanie spełniony od razu. Przy błędnej dacie nadal dostępne będą ścieżki odwołania i upływu limitu czasu.

### 15. Uwzględnienie godzin pracy klienta w innym kraju

W **Time Window → Contact time zone** ustaw dni od poniedziałku do piątku w godzinach 09:00–18:00 i zapasową strefę `Europe/Warsaw`. W **Preview for a contact** podaj moment dotarcia do kroku we własnej strefie czasowej. Jeśli u klienta jest już piątek po 18:00, krok poczeka do poniedziałku do godziny 09:00 czasu lokalnego klienta. Porównaj wynik z profilem bez `timezone`.

W przypadku nocnej zmiany wybierz piątek od 22:00 do 02:00. Sobota o 01:30 mieści się w piątkowym oknie.

### 16. Dobór godziny wysyłki na podstawie kliknięć

W **Email → Sending** włącz **Use recommended send time** i jako godzinę zapasową podaj 9. Pierwsze kliknięcia klienta w trzech różnych wiadomościach przypadły na 11:10, 11:45 i 16:00 czasu lokalnego. **Preview send time** wskaże godzinę 11. Ponowne kliknięcia w tej samej wiadomości nie zwiększają jej wagi.

Przy mniej niż trzech wiadomościach system wybierze godzinę zapasową, a przy nieznanej strefie użyje UTC. Jeśli bezpośrednio przed wiadomością znajduje się **Time Window**, sprawdź, czy wysyłka nie przesunie się na początek kolejnego okna.

### 17. Przekazanie informacji o zainteresowaniach do kolejnej kampanii

W **Set Journey Attributes** nadaj atrybutowi `interest` wartość `workshop` na czas bieżącego przebiegu. W **Create or Update Person** skopiuj ją do profilu na potrzeby przyszłych kampanii. Za pomocą **Manual Segment Update** dodaj kontakt do listy zaproszonych. Następnie **Send Event** może utworzyć zdarzenie `workshop_requested` z tym zainteresowaniem.

W drugiej kampanii wybierz **Profile event**, a w **Entry filter** ustaw warunek, by `interest` miało wartość `workshop`. Sprawdź zdarzenie w **Activity** i obie ścieżki w **Journeys**. Ręczne dodanie do segmentu zachowuje dotychczasowe zgody.

### 18. Zbiorcza aktualizacja profili po zakończeniu promocji

Skieruj jednego uczestnika do kroku **Batch Update → Update profile attributes**. Wskaż segment docelowy i usuń klucz `promo_code`. W oddzielnym zadaniu opcja **Record an event** pozwala zapisać zdarzenie dla każdego odbiorcy. Porównaj liczbę wybranych i zmienionych profili z historią atrybutów.

Każdy uczestnik dochodzący do tego kroku ponownie uruchamia przetwarzanie całego segmentu. Źródło **Profile attribute** pobiera dane konkretnego odbiorcy, natomiast dane zdarzenia i przebiegu pochodzą od inicjatora.

## Query Objects

### 19. Wysłanie właściwego potwierdzenia dla każdego z dwóch zamówień

W zainstalowanej aplikacji Sales przygotuj dwa potwierdzone zamówienia tego samego klienta, `SO-A` i `SO-B`. Powiąż profil z tym kontaktem Odoo. W kampanii wybierz **Profile event** o nazwie `purchase` i **For each matching event**. Przekaż dwa różne identyfikatory zdarzeń. We właściwości `order_number` każdego zdarzenia podaj numer odpowiedniego zamówienia.

W **Query Objects → Sales orders** wybierz **Confirmed orders** i **Order number from event** z wartością `order_number`. W **Preview for a contact** wybierz kolejno oba zakupy. Każdy przebieg powinien otrzymać właściwe zamówienie niezależnie od kolejności ich utworzenia.

### 20. Wykluczenie błędnych numerów i oferta dostawy przy zakupie od 100

W **Transitions** włącz **Branch on query result**. Połącz **Order not found** z **Finish**. Wśród dostępnych zamówień tego klienta i tej firmy dokładnie jeden numer musi pasować z uwzględnieniem wielkości liter. Zamówienie o zerowej wartości przechodzi ścieżką **Order found**.

Zapisz **Total amount** w `last_order_total`. Po **Order found** dodaj **Branch → Journey attribute → Greater than or equal to** z progiem 100. Dla kilku stawek użyj **Multi-Split**. Zakres od 100 do 150 włącznie przepuści kwotę 150. Jeśli zakresy się pokrywają, zadziała pierwszy. Porównuj kwoty w tej samej walucie.

### 21. Pokazanie waluty i wszystkich pozycji zamówienia

W zapytaniu włącz **Save order currency with the total** i **Save order items for email**. W temacie umieść `{{event.order_number}}` i `{{journey.last_order_total|money}}`, a w osobnym akapicie treści `{{journey.last_order_total_lines|order_lines}}`.

W **Preview** wskaż profil i kolejno wybierz oba przebiegi w **Sample journey**. Sprawdź produkt, ilość, cenę i wartość pozycji po uwzględnieniu rabatów i podatków. Formatowanie zachowuje walutę zamówienia bez przeliczania kwot. Zmiany w zamówieniu po wykonaniu zapytania nie nadpisują zapisanych pozycji.

### 22. Uruchomienie potwierdzenia bezpośrednio z Sales

Wybierz **Odoo record or relationship**, model `sale.order`, zmianę `state` na `sale` i kontakt kupującego. W **Additional shared fields** zezwól na przekazanie `amount_total`. Wstaw do wiadomości `{{journey.object_name}}` i `{{journey.object_amount_total|money}}`. Aby pobrać pozycje, włącz **Use the order that started this journey** w **Query Objects**.

Sprawdź bieżące dane za pomocą **Preview record trigger**. Poprzedni stan zweryfikuj, wykonując rzeczywistą zmianę w bazie testowej. Upewnij się, że opublikowana kampania ma dostęp do rekordu, a profil ma aktywną subskrypcję i należy do segmentu.

### 23. Polecanie akcesoriów dostępnych w katalogu

W **Library → Collections** dodaj statyw i akumulator, a następnie ustaw ich kolejność. W **Query Collection** filtruj według kategorii ze zdarzenia zakupu. Zapisz listę w `accessories`. W **Transitions** włącz **Branch on query result**. Na ścieżce **Items found** wstaw do wiadomości `{{journey.accessories_names}}`. Ścieżkę **Collection empty** skieruj do zwykłego podziękowania.

Sprawdź pasującą i nieznaną kategorię w **Preview collection**. Krok zapisuje wynik w profilu i w przebiegu. Pusty wynik usuwa poprzednią rekomendację.

## Email

### 24. Przygotowanie wielojęzycznej wiadomości ze wspólnych bloków

W **Library → Email templates → Design Studio** wybierz układ, logo i podpis. Dla płatnego planu ustaw **Show to** na podstawie `plan`, a pozostałym odbiorcom w **Otherwise show** zaproponuj zapoznanie się z produktem. Wstaw godziny pracy z **Snippets** za pomocą `{{snippet.support_hours}}`.

W **Languages** dodaj polską wersję tematu, treści i wiersza podglądu. Dla `locale` o wartości `pl_PL` system sprawdza kolejno `pl-pl`, `pl` i język podstawowy. Wyłącz ręczny wybór języka w **Preview** i porównaj **Desktop** z **Mobile**. Edycja wspólnego bloku zmienia wersje robocze, a opublikowane kopie zachowują poprzedni tekst.

### 25. Pomiar kliknięć bez piksela z zachowaniem podpisanego linku

W kroku **Email → Tracking** wyłącz **Track opens** i pozostaw włączone **Track clicks**. Sprawdź główny przełącznik kampanii. Jeśli jest wyłączony, oba pomiary są wyłączone we wszystkich wiadomościach. W szablonie włącz UTM w **Links**. Do **Direct links** dodaj pełny adres z podpisem.

Porównaj **Final destinations** z wiadomością testową w Mailpit. Zwykły link zachowa dotychczasowe parametry i przejdzie przez usługę. Podpisany adres pozostanie bez podstawień i zliczania kliknięć. Brak zarejestrowanego otwarcia nie dowodzi, że odbiorca nie przeczytał wiadomości.

### 26. Ręczna weryfikacja oferty i obsługa pominięcia

W **Review** sprawdź języki, podstawienia i obie wersje bloków warunkowych. System sprawdza składnię adresów, a strony docelowe należy sprawdzić osobno. W **Email → Sending** wybierz **Queue for review**. W **Delivery log → Awaiting approval** przejrzyj tekst i wybierz **Approve email** albo **Skip email**.

W kolejnym **Branch** sprawdź **Specific email → Skipped**. Brak wpisu w rejestrze dostaw nie jest równoznaczny z pominięciem. Brak subskrypcji **Additional required topic** powoduje pominięcie konkretnej wiadomości. Wycofanie ogólnej zgody kończy przebieg.

### 27. Ograniczenie częstotliwości wiadomości przy nakładających się kampaniach

W kroku ustaw limit dwóch wiadomości na 24 godziny. Jeśli inne kampanie wyczerpały już limit, ten krok zostanie pominięty. Aby wprowadzić wspólne zasady, w **Email service** skonfiguruj limity dzienne i tygodniowe oraz minimalny odstęp. Dla biuletynu o niskim priorytecie zezwól na oczekiwanie.

W **Delivery log** porównaj **Due** z **Frequency wait deadline**. Jeśli najbliższy dostępny termin przypada po upływie limitu oczekiwania, wiadomość zostanie pominięta bez próby wysyłki przez SMTP. Wiadomości transakcyjne mają pierwszeństwo i nie zużywają wspólnego limitu marketingowego.

## Experiments

### 28. Wybór między podziałem losowym a testem A/B wiadomości

Aby część kontaktów od razu otrzymała instrukcję, a pozostali najpierw wypełnili ankietę, dodaj **Random Cohort** z udziałami 50 i 50. Pozostaw włączone **Keep the same path on re-entry**, by utrzymać stały skład grup. W małej próbie faktyczne proporcje mogą się różnić.

Jeśli zmienia się jedynie temat, przygotuj dwa szablony i wybierz wariant B w kroku **Email**. Pozostałe warunki zachowaj bez zmian i porównaj jedną miarę, na przykład odsetek wiadomości z kliknięciem.

### 29. Sprawdzenie, czy wiadomości są potrzebne do aktywacji

Za pomocą **Add experiment** podziel odbiorców na trzy grupy. Przydziel 40% do instrukcji, 40% do serii dwóch wiadomości i 20% do **Holdout**. Grupę kontrolną skieruj bezpośrednio do **Finish**. Ustaw cel `trial_activated` w ciągu siedmiu dni od przydzielenia do grupy. Aktywacja po **Finish** również się liczy.

W **Path experiments** porównaj **Converted** i **Pending**. Jeśli aktywacji dokonało 37,5% odbiorców instrukcji i 25% grupy kontrolnej, różnica wynosi 12,5 punktu procentowego. Poczekaj na zakończenie okresu obserwacji.

### 30. Kierowanie nowych uczestników na najlepszą ścieżkę

Wybierz **Choose winner**. Jeśli to uzasadnione, możesz wskazać nawet grupę kontrolną. Decyzja jest ostateczna. W **Rollout** pojawią się kontakty, które po raz pierwszy dotarły do eksperymentu po podjęciu decyzji. Dotychczasowi uczestnicy zachowają swój przydział przy ponownym wejściu.

Aby zautomatyzować decyzję, ustaw wcześniej **Winner selection → Automatic**, datę zamknięcia naboru i minimalną liczebność każdej grupy. Poczekaj, aż upłynie pełny okres obserwacji ostatniego uczestnika próby. Wynik **No winner determined** pozostawia pierwotne proporcje. Sprawdź przyczynę w **Decision details**.

## Broadcasts

### 31. Jednorazowe ogłoszenie dla odbiorców z listy CRM

W **Broadcasts → Recipients → Select from CSV** wybierz dopasowanie według `email` lub `external_id`. Przy identyfikatorze zewnętrznym wielkość liter ma znaczenie. Sprawdź dopasowania i nierozpoznane wiersze w **Preview matches**, a następnie wybierz **Use matched contacts**. Powstanie segment ręczny z istniejących profili. Aby utworzyć nowe profile, skorzystaj z przykładu 1.

W **Review** sprawdź szacowaną liczbę odbiorców. Klient, który wypisał się między przygotowaniem a wysyłką, nie powinien otrzymać ogłoszenia.

### 32. Rozpoczęcie wysyłki o dziewiątej rano czasu lokalnego każdego odbiorcy

Wybierz **Schedule in each recipient’s time zone**, datę, godzinę 09:00 i zapasową strefę czasową. Wysyłka do kontaktu z Tokio będzie możliwa wcześniej niż do kontaktu z Nowego Jorku. W **Schedule → Sending limit → Emails per minute** wpisz 60. Wszystkie procesy obsługujące tę wysyłkę współdzielą jeden limit w ruchomym oknie 60 sekund.

Przy dużej liczbie odbiorców 09:00 oznacza najwcześniejszą możliwą godzinę wysyłki. Wstrzymanie wysyłki zachowa wyliczony harmonogram i wykorzystaną część limitu.

### 33. Wybór tematu na podstawie części listy

Dla 100 kwalifikujących się odbiorców włącz **Content → A/B test** z dwoma szablonami zawierającymi śledzony link. Ustaw próbę 20%, odsetek kliknięć i 60 minut obserwacji. W **Review** powinno pojawić się po dziesięciu odbiorców na wariant i 80 oczekujących na wybór.

Jeśli ważna jest istotność statystyczna, włącz jej sprawdzanie i określ działanie na wypadek nierozstrzygniętego wyniku. Porównaj końcowe grupy w wynikach wysyłki.

### 34. Przypomnienie tylko osobom, które nie kliknęły „Rejestracja”

Otwórz **Results → Most-clicked links**. Dwa kliknięcia jednej osoby liczą się jako jeden unikalny odbiorca i dwa kliknięcia. W **Content → Email preview** ten sam link na przycisku i w tekście pokaże identyczne liczby. Odbiorca nie zobaczy ich w wiadomości.

W nowej wysyłce wskaż poprzednią, wybierz **Did not click** i podaj dokładny URL rejestracji. Kliknięcie programu nie wykluczy odbiorcy. Do grupy kwalifikują się tylko wiadomości przyjęte przez SMTP ze śledzeniem wskazanego linku.

### 35. Wydawanie biuletynu co dwa tygodnie

W **Email → Recurring newsletters** wskaż segment, temat subskrypcji i szablon. Wybierz **Weekly**, odstęp 2, poniedziałek, godzinę 09:30 i `Europe/Warsaw`. Sprawdź kalendarz i wybierz **Start newsletter**.

Każde wydanie korzysta z bieżącego szablonu i dobiera dostępnych subskrybentów w momencie startu. W **Issue history** otwórz utworzoną wysyłkę lub sprawdź powód pominięcia, na przykład nakładanie się na poprzednie wydanie.

## API

### 36. Obsługa ponowionego żądania ze sklepu internetowego

Korzystaj z publicznego adresu usługi. W `POST /api/v1/identify` przekaż `external_id`, adres testowy i unikalny `request_id`. Zgodę sprawdź osobno. W `POST /api/v1/events` przekazuj dla każdego zakupu `profile_external_id`, `event_id`, `name` i `payload`. W razie zerwania połączenia ponów pierwotne żądanie z tym samym identyfikatorem.

Odpowiedź 202 oznacza przyjęcie żądania do kolejki. Sprawdzaj link z `Location` z tymi samymi uprawnieniami aż do uzyskania wyniku. Aby bezpośrednio uruchomić kampanię przez `POST /api/v1/sends`, podaj `campaign_id`, `request_key` i `profile_external_id` kontaktu testowego. Bez identyfikatora kontaktu do kampanii mogą wejść wszyscy kwalifikujący się odbiorcy. W **Journeys** ponowne dostarczenie tego samego żądania nie powinno utworzyć kolejnego przebiegu.

### 37. Wysłanie kupującemu faktury w PDF

W **Email → Transactional emails** przygotuj szablon z kluczem `invoice.ready` i numerem zamówienia `{{data.order}}`. Wybierz raport zaksięgowanej faktury i opublikuj szablon. W `POST /api/v1/transactional` podaj `template`, zewnętrzny identyfikator klienta w `recipient`, unikalny `request_id` i obiekt `data` z polami `order` i `report_id`. Ostatnie pole zawiera liczbowy identyfikator faktury w Odoo.

Sprawdź subskrypcję, powiązanie kontaktu z dokumentem, zgodność adresu i dostęp do raportu. W **API requests** sprawdź przyjęcie żądania, w **Delivery log** wynik wysyłki, a w Mailpit jeden załącznik o rozmiarze do 2 MiB.

## Reports

### 38. Ustalenie, gdzie obecnie są uczestnicy

Na opublikowanym schemacie kliknij liczbę oczekujących przy kroku. Porównaj **Waiting journeys**, **Next check** i **Condition deadline**. Jedna osoba z dwoma oczekującymi zamówieniami zajmuje jeden wiersz. Kliknij liczbę przy wyjściu z **Branch**, **Multi-Split**, **Wait Until**, zapytania, grupy losowej lub eksperymentu. Dostępne są również wyjście po upływie limitu czasu oraz grupa kontrolna.

Udział procentowy wyjścia oblicza się względem unikalnych kontaktów, które przeszły przez wyjścia danego kroku. Jeden klient może w różnych przebiegach przejść dwiema ścieżkami, więc suma bywa większa niż 100%. Podsumowanie odświeża się co minutę podczas pracy ze schematem.

### 39. Zakończenie przypomnień po zakupie

W kroku **Email → Tracking → Conversion goal** wskaż `purchase` i trzy dni od przyjęcia wiadomości przez SMTP. W **Wait Until** wybierz **Specific email → Converted** dla tej wiadomości i zakończ ścieżkę sukcesu. Przypomnienie pozostaw na wypadek upływu limitu czasu. Do jednorazowego sprawdzenia znanego już wyniku użyj **Branch**.

Sprawdź licznik konwersji na karcie. Jeśli dwie wiadomości w tej samej kampanii spełniają warunki tego celu, zakup zostanie przypisany do ostatniej pasującej wiadomości. Cel kroku nie wymaga kliknięcia w wiadomości.

### 40. Obliczenie przychodu po pierwszym kliknięciu

W **Goals** kampanii lub **Goal** wysyłki wybierz zakup w ciągu siedmiu dni od pierwszego kliknięcia. Ogranicz wybór produktu według `sku`, ustaw pola `amount` i `currency` oraz walutę USD. Kolejne kliknięcie nie wydłuży terminu. Dwa kwalifikujące się zakupy jednego klienta za 125,50 USD i 90 EUR dadzą jednego kupującego oraz 125,50 USD przychodu.

W **View attributed events** sprawdź wiadomość, wariant i przyczynę wykluczenia kwoty. W **Reports** porównaj wiadomości przyjęte w wybranych dniach wysyłki i pobierz dane za pomocą **Export CSV**. **Conversion by email** liczy unikalnych odbiorców w każdym kroku, w tym tych, którzy dokonali zakupu po zakończeniu okresu raportowego, ale jeszcze w oknie konwersji.

Aby powtórzyć analizę za tydzień, wybierz **Save period** i **Save report**. Otwórz raport w **My saved reports**. Daty pozostaną takie same, a wyniki uwzględnią też konwersje zarejestrowane od poprzedniego przeglądu. Każdy pracownik ma własną listę raportów.

## Email service

### 41. Znalezienie przyczyny opóźnienia przy masowym otwieraniu wiadomości

Dla pikseli i linków podaj publiczny adres HTTPS usługi asynchronicznej. Usługa obsługuje również formularze, subskrypcje i API. Wyniki trafiają do Odoo partiami. Ustawienia domyślne przewidują jedno żądanie do Odoo naraz, 250 różnych celów śledzenia w partii i pięciosekundowy odstęp. Przy trzech procesach roboczych Odoo można sprawdzić dwa równoczesne żądania, obserwując szybkość reakcji interfejsu.

W **Service queues** porównaj długość kolejki, wiek najstarszego elementu i liczbę potwierdzeń z ostatnich 60 sekund. **Opens and clicks** uwzględnia także powtórne żądania. Wzrost wieku przy stałym tempie potwierdzeń oznacza, że starsze żądania nadal czekają.

### 42. Sprawdzenie, dlaczego kupujący czekał w kroku Wait Until

W **Incoming events** znajdź całą kolejkę, a w **Purchases** jej część ze zdarzeniami o dokładnej nazwie `purchase`. Nie sumuj obu wartości. Rozdziel opóźnienie na czas od przyjęcia przez usługę do zapisania zdarzenia w Odoo oraz czas od zapisu do wyboru ścieżki. Porównaj potwierdzenie przyjęcia, zdarzenie i **View path**.

Nawet gdy wiele limitów czasu upływa jednocześnie, zdarzenie przyjęte przez usługę dokładnie w terminie może później trafić na ścieżkę sukcesu. Godzina odświeżenia podsumowania nie wskazuje momentu podjęcia decyzji.

### 43. Analiza czterech tymczasowych odmów SMTP

W **Service queues → SMTP retries** kliknij **Waiting to retry** lub **Retries exhausted (all time)**. W **Delivery log → Send attempts** porównaj godzinę, kod i powód każdej odmowy. Po potwierdzonych odpowiedziach 4xx wiadomość czeka kolejno 1, 5 i 15 minut od poprzedniej odmowy. Czwarta odmowa kończy próby. Przy 5xx nie ma ponowień. Przy **Unconfirmed** sprawdź Mailpit przed ręcznym podjęciem decyzji.

Jeśli w ciągu minuty trzy różne wiadomości do tej samej domeny otrzymały odpowiedź 4xx, kolejne wysyłki do tej domeny dzieli co najmniej dziesięć sekund. Zwykłe tempo wraca po pięciu minutach bez kolejnych tymczasowych odmów.

### 44. Zwiększanie wolumenu w miarę możliwości serwera pocztowego

W jednorazowej wysyłce otwórz **Schedule → Daily volume (UTC)**. Włącz **Gradually increase daily volume**, ustaw wzrost od 500 do 2000 w ciągu czterech dni i próg odpowiedzi 4xx. Przy prawidłowej wysyłce oczekuj dziennych limitów 500, 1000, 1500 i 2000.

W **Daily limit history** sprawdź odsetek różnych wiadomości z odpowiedzią 4xx i powód utrzymania limitu. Wstrzymanie wzrostu pozwala kontynuować wysyłkę na dotychczasowym poziomie. Ponowna próba nie zajmuje kolejnego miejsca. Po udanym ponowieniu ta sama wiadomość może pojawić się w kolumnie odmów i w kolumnie wiadomości przyjętych.

### 45. Prześledzenie błędnie wybranej ścieżki w pół godziny

W **Schedule** kampanii lub **Identity** kontaktu włącz **30 min**. Aby zbadać przypadek jednego klienta we wszystkich kampaniach, wybierz kontakt. Aby porównać różnych uczestników, wybierz kampanię. W dziennikach Odoo i `oducustomer_service` wyszukaj `OC_TRACE`. Zestaw `journey_id` i `delivery_id`, a kopię tego samego wpisu rozpoznaj po `trace_id`.

Sprawdź warunek, wybrane wyjście, kolejny krok i decyzję o wysyłce. Po pół godzinie śledzenie wyłączy się. Jeśli włączono je w obu miejscach, będzie działać, dopóki pozostaje aktywne w co najmniej jednym. Aby zakończyć wcześniej, kliknij **Stop** w obu miejscach.
