<!-- i18n source=admin_guide.md sha=ce829afd6378 lang=pl -->
# Administracja pocztą e-mail

Zainstaluj moduł w Odoo 20. Przydziel operatorom Customer Marketing. Osobnemu kontu usługi nadaj Customer Delivery Service i wystaw klucz RPC o odpowiednim zakresie i terminie ważności. Ustaw publiczny adres HTTPS usługi w Email service. Wszystkie odnośniki modułu przeznaczone dla odbiorców korzystają z tego adresu. Proces odczytuje klucz z zamontowanego pliku podczas uruchamiania. Aby go zmienić, zastąp plik, uruchom usługę ponownie i unieważnij poprzedni klucz.

Skieruj serwer poczty wychodzącej środowiska do Mailpit na porcie 1025. Zbuduj i uruchom proces asynchroniczny zgodnie z [opisem wdrożenia](../deploy/README.md). Sprawdź jego gotowość i porównaj przechwycone wiadomości z dziennikiem Odoo. Wyjaśnij niepewne wyniki przed ręczną interwencją. Ogranicz dostęp do skrzynki do sieci zespołu.

## API wysyłki wiadomości

Przydziel osobnemu kontu integracji grupę Customer Email API Sender. Do żądań synchronicznych użyj tokenu usługi o odpowiednim zakresie i jej adresu `/json/2/oducustomer.send.request/send`. Podaj `campaign_id`, unikatowy `request_key` i opcjonalnie `profile_external_id`. Pominięcie profilu zapisuje kwalifikujących się odbiorców opublikowanej kampanii. Przy ponawianiu użyj tego samego klucza i parametrów. Odpowiedź zawiera pierwotną liczbę uczestników i identyfikator żądania.

Publiczna usługa pocztowa musi być dostępna dla odbiorców. Śledzenie korzysta z nieprzezroczystych tokenów i przekierowuje do adresów zapisanych podczas przygotowania wiadomości. Zastępowane są tylko statyczne, bezwzględne odnośniki HTTP i HTTPS. Odnośniki do preferencji działają niezależnie od śledzenia.

## Dane wykorzystywane przez reguły przepływu

Przekaż opcjonalny obiekt JSON w `payload` do `oducustomer.event.track`, aby sprawdzać dane zdarzenia początkowego. Dla zapisów przez API przekaż opcjonalny obiekt JSON w `attributes` do `oducustomer.send.request.send`. Przy ponowieniu wyślij ten sam obiekt z tym samym kluczem idempotencji. W regule wpisz klucz najwyższego poziomu. Equals i Contains porównują wartości skalarne jako tekst. Exists sprawdza, czy wartość istnieje i jest różna od null.

Odoo zapisuje termin oczekiwania w UTC. Po przerwie kliknięcia, otwarcia i zdarzenia profilu mogą nadal spełnić warunek, jeśli zarejestrowano je najpóźniej w chwili upływu terminu. Atrybuty profilu i przynależność do segmentów nie mają historycznej migawki. Jeśli oczekiwanie zależy wyłącznie od nich i zostanie wznowione po terminie, uczestnik przejdzie ścieżką Timeout.

## Rejestrowanie celu eksperymentu

Przekaż nazwę zdarzenia ustawioną przez marketera dla właściwego profilu przez `oducustomer.event.track`. Na przykład integracja produktu może zarejestrować `trial_activated` po udanej aktywacji. Wysyłaj to zdarzenie dla wszystkich profili spełniających warunek, w tym dla osób, które nie otrzymały wiadomości z kampanii. Raport używa czasu rejestracji zdarzenia w UTC. Przy ponowieniu użyj tego samego identyfikatora zdarzenia. Okres pomiaru zaczyna się, gdy profil dotrze do karty eksperymentu.

Użytkownik grupy Customer Marketing z uprawnieniami do edycji kampanii może potwierdzić zwycięzcę w zakładce Path experiments. Włącz opcjonalne kolumny Selected by i Selected at, aby sprawdzić, kto i kiedy podjął decyzję. W kopii kampanii przydział rozpoczyna się od nowa i można wybrać kolejnego zwycięzcę.

Żądanie API może przekazać początkowe atrybuty przebiegu. W każdym przebiegu scenariusz może uzupełnić lub nadpisać jego wartości. Przy ponowieniu żądania z tym samym kluczem system sprawdza jego pierwotną treść. Bieżące wartości danego przebiegu można odczytać na ścieżce uczestnika.

Kampania wyzwalana zdarzeniem stosuje reguły odbiorców i zapisów do profilu docelowego. Wysyłka wiadomości podlega zwykłym kontrolom zgody. Każda karta Send Event rejestruje najwyżej jedno zdarzenie w danym przebiegu, również przy ponowieniu przetwarzania. Nowy zapis przez API może utworzyć osobne zdarzenie. Aby sprawdzić pochodzenie zdarzenia, otwórz je na profilu docelowym i sprawdź pola Source enrollment i Workflow step.

Usługa wysyłki sprawdza zamknięte eksperymenty podczas odświeżania segmentów, zwykle raz na minutę. Jedno z kolejnych odświeżeń kończy ocenę po zamknięciu naboru i upływie wszystkich okresów pomiaru w próbie. Po ponownym uruchomieniu usługa wznawia oczekujące oceny. Raport zachowuje liczebność próby, liczbę konwersji oraz czas decyzji. Przy kopiowaniu eksperymentu ustaw nowy termin zamknięcia.

Po ponownym uruchomieniu usługi dostarczania sprawdź termin oczekiwania i wybraną ścieżkę w widoku Participants. Oczekujący uczestnicy zachowują kolejność ścieżek z opublikowanej kampanii i pierwotny termin.

Jeżeli wiadomość dotarła o nieoczekiwanej porze, porównaj wartość pola i strefę czasową zdarzenia wejściowego z ustawieniami opublikowanej ścieżki oraz terminem oczekiwania uczestnika. Różne strefy mogą wskazywać tę samą chwilę. Ponowne uruchomienie usługi zachowuje termin oczekiwania.

Gdy brakuje otwarcia lub kliknięcia, sprawdź ustawienia kampanii i kartę Tracking konkretnej opublikowanej wiadomości. Warunek dotyczący wiadomości wymaga włączenia dla niej wybranej miary. W teście A/B włącz przynajmniej jedną miarę. Oba warianty korzystają z tych samych ustawień.

Jako administrator systemu otwórz OduCustomer → Email service. Ustaw publiczny adres HTTPS do śledzenia oraz maksymalną liczbę równoczesnych żądań do Odoo, liczbę celów w partii i odstęp między wysyłkami. Domyślne wartości to 1 połączenie, 250 różnych celów i 5 sekund. Gdy Odoo jest dostępne, usługa sprawdza ustawienia co dziesięć sekund. Większa równoległość może zająć dodatkowe procesy robocze Odoo. Osobne połączenie WebSocket odbiera powiadomienia sterujące.

Przechowuj kolejkę śledzenia na trwałym wolumenie z prawem zapisu. Zachowuj katalog tokenów i niepotwierdzone partie podczas aktualizacji. Do wykonywania kopii używaj interfejsu kopii zapasowych SQLite. Opis wdrożenia zawiera regułę routingu dla starego hosta, sposób montowania poświadczeń oraz procedurę odtwarzania.

W Email service tabela „Kolejki usługi” pokazuje liczbę oczekujących zdarzeń, wiek najstarszego w chwili raportowania oraz liczbę potwierdzeń z ostatnich 60 sekund. Wiersz „Otwarcia i kliknięcia” zlicza każde żądanie, w tym ponowne oraz wysłane w partiach oczekujących na odpowiedź. „Zdarzenia przychodzące” obejmują unikalne potwierdzenia przyjęcia zdarzeń z publicznego API. „Zakupy” są częścią tej liczby i obejmują zdarzenia o dokładnej nazwie `purchase`. Zdarzenie pozostaje w kolejce podczas ponawiania lub oczekiwania na odpowiedź. Zdarzenie odrzucone przez Odoo opuszcza kolejkę bez potwierdzenia przetworzenia. Ponowienie tego samego żądania nie zwiększa licznika.

Otwarty formularz odświeża się co dziesięć sekund i pokazuje czas raportu w strefie czasowej użytkownika. Przy pustej kolejce widać „Kolejka pusta”, a liczba ostatnich potwierdzeń może być nadal dodatnia. Przed pierwszym raportem wyświetla się komunikat o oczekiwaniu. Po minucie bez raportu pojawia się ostrzeżenie o nieaktualnych danych. Wskaźniki pominięte przez starszą wersję usługi mają oznaczenie „Brak danych”.

Integracje asynchroniczne wysyłają zdarzenia na `/api/v1/events`, a żądania wysyłki na `/api/v1/sends`. Otwórz adres potwierdzenia z odpowiedzi, używając tego samego tokenu. Status queued oznacza trwałe przyjęcie żądania. Status applied udostępnia wynik operacji w Odoo. Przy dużej wysyłce skład grupy odbiorców jest ustalany przed zakończeniem zapisywania uczestników w tle. Administratorzy korzystają z prywatnego adresu Odoo. Klucze i przejście na VPN opisuje [instrukcja wdrożenia](../deploy/README.md).

## Odczytywanie śladu scenariusza

Filtruj dzienniki Odoo i procesu roboczego według OC_TRACE. Każdy wpis zawiera obiekt JSON. Użyj profile_id dla kontaktu we wszystkich kampaniach, campaign_id dla kampanii lub journey_id dla jednego udziału w kampanii. Pole delivery_id łączy pobranie zlecenia, autoryzację i wynik SMTP. Numeracja kroków zaczyna się od jedynki, a next_step równy zero oznacza Finish. Dziennik uwzględnia tylko faktycznie sprawdzone warunki. W starszych wersjach scenariusza może brakować identyfikatora reguły lub nazwy kroku.

W Oduflow użyj dziennika środowiska Odoo i dziennika kontenera oducustomer-service. Na hoście deweloperskim poniższe polecenie wybiera przebieg z ostatniej godziny. Zastąp 18504 identyfikatorem udziału.

```sh
docker logs --since 1h oduflow-1-svc-oducustomer-service 2>&1 | sed -n 's/^.*OC_TRACE //p' | jq -c 'select(.journey_id == 18504)'
```

Odoo zapisuje obserwacje od razu. Usługa kopiuje zatwierdzone wpisy podczas zwykłego pobierania zadań. Pole trace_id pozwala rozpoznać kopie i powtórzenia. Własne wpisy SMTP usługi mają origin service. Przy śledzeniu kliknięć i otwarć czas rejestracji może różnić się od czasu przetworzenia partii. Przerwa w pracy usługi może opóźnić kopiowanie. Po 24 godzinach okresowe czyszczenie może usunąć oczekujące wpisy. Retencję dzienników aplikacji określa konfiguracja hosta. Przed każdym lokalnym wpisem SMTP usługa sprawdza termin, również dla wcześniej pobranej wysyłki. Ręczne zmiany obowiązują od następnego pobrania zadania. Wpisy zarejestrowane przed upływem terminu mogą pojawić się w dzienniku usługi później. Czas obserwacji wskazuje observed_at.

Dzienniki zawierają wewnętrzne identyfikatory rekordów i nazwy kroków ze scenariusza. Unikaj danych osobowych w tych nazwach. Pola śladu pomijają treść wiadomości, adresy odbiorców, dane zdarzeń, wartości porównań, adresy śledzące i dane uwierzytelniające. Śledzenie dużej kampanii zwiększa liczbę wpisów dla każdego uczestnika.

## Obsługa Batch Update i historii kontaktu

Batch Update korzysta ze zwykłego prywatnego zapytania usługi o zadania. Gdy stan udziału to Processing batch, zatwierdzone partie zachowują postęp po restarcie usługi. Po zakończeniu View path pokazuje liczby zmienionych i wybranych profili. Do diagnostyki włącz czasowe śledzenie kampanii źródłowej lub kontaktu docelowego.

Na karcie Attributes kontaktu użytkownicy z uprawnieniami marketingowymi widzą poprzednie wartości również po ich usunięciu. Starsze wpisy pokazują zapisane nazwy i informację o braku zapisu wartości. Starsze udziały mogą nie mieć czasu rozpoczęcia, a starsze wysyłki czasu wyniku. Karta kontaktu pokazuje dostępne zapisy. Aktywność śledzenia pokazuje ostatnią obserwację dla każdego celu. Otwórz wysyłkę, aby sprawdzić liczbę żądań.

Starsze wpisy pokazują konto Odoo użyte do wykonania zmiany, o ile jest dostępne. Może to być konto usługi. Kampania i krok są zapisywane od tej aktualizacji.

Usługa pocztowa odświeża statystyki ostatnio oglądanych opublikowanych kampanii. Przetwarza po jednej kampanii przez wspólną pulę połączeń z Odoo. Domyślny limit wynosi jedno połączenie. Dawny czas obliczenia może oznaczać, że kampania czeka w kolejce lub usługa utraciła łączność z Odoo. Regularne odświeżanie ustaje po upływie trzech minut od ostatniego żądania schematu. Zapisane dane są dostępne po ponownym otwarciu schematu.

Raport ścieżek korzysta z zapisanych decyzji i jest dostępny dla grupy Customer Marketing. Podczas aktualizacji moduł przypisuje wcześniejsze przejścia Multi-Split według opublikowanych nazw i miejsc docelowych. Jeśli dawna ścieżka użytkownika nazywała się All others i prowadziła do tego samego miejsca co ścieżka domyślna, przejścia, których nie da się rozróżnić, są pomijane w licznikach wyjść.

Podczas aktualizacji wcześniejsze decyzje Wait Until trafiają do raportu ścieżek na podstawie zapisanego wyniku i nazw ścieżek z chwili publikacji.

Podczas aktualizacji liczniki wyjść Random Cohort i Path experiment są odtwarzane z zapisanych przydziałów, także dla grupy kontrolnej i przejść po wyborze zwycięzcy. Raport korzysta z prywatnej bazy Odoo i wymaga uprawnień Customer Marketing.

Jeśli po autoryzacji minie czas na potwierdzenie wysyłki przez usługę, w jej zapisie pojawi się informacja o braku potwierdzenia w terminie. W starszych zapisach może brakować przyczyny lub czasu wyniku.

Od chwili Starts at kampania przyjmuje kwalifikujący się kontakt domyślnie jeden raz lub raz na każdą odrębną datę atrybutu, zależnie od wybranej częstotliwości. Przy każdej nowej dacie sprawdzane są zgoda, subskrypcja tematu i przynależność do segmentu. Wcześniej zaplanowane kampanie zachowują dotychczasową częstotliwość. Usługa sprawdza lokalny dzień kalendarzowy i okresowo uwzględnia zmiany daty, segmentu lub zgody w ciągu tego dnia. Zapisuj datę w formacie YYYY-MM-DD. Znaczniki czasu, brak daty i błędne wartości nie spełniają warunku. Jeśli usługa nie działa przez cały właściwy dzień, przypomnienie wygasa.

Nadaj osobny identyfikator każdemu zdarzeniu biznesowemu i użyj go ponownie tylko przy ponowieniu tych samych danych. Na przykład w temacie lub widocznym tekście wiadomości wpisz {{event.order_number}}. Przy wysyłce usługa pobiera prostą wartość pola order_number ze zdarzenia rozpoczynającego dany przebieg. Brakujące lub złożone wartości są wyświetlane jako pusty tekst. Podgląd dla profilu nie zawiera zdarzenia wejściowego. Zdarzenie utworzone przez schemat jest zapisywane, jednak nie może ponownie uruchomić kampanii już obecnej w łańcuchu przebiegów, z którego pochodzi.

W kampaniach z ponownym wejściem Odoo zapisuje zmiany członkostwa podczas edycji profili i segmentów. Usługa pobiera oczekujące wejścia partiami zgodnie z ustawionym limitem połączeń z Odoo. Przerwa w działaniu usługi między opuszczeniem segmentu a powrotem zachowuje obie zmiany. Zmiana reguły segmentu dynamicznego może ponownie zakwalifikować kontakty. Sprawdź skład segmentu przed zmianą reguł działającej kampanii.

Kontakt musi mieć zgodę ogólną i subskrypcję wymaganego tematu przy wejściu, przy tworzeniu przebiegu oraz przed wysyłką wiadomości. Wznowienie subskrypcji podczas członkostwa samo w sobie nie uruchamia przebiegu, chyba że zgoda jest warunkiem reguły segmentu. Akcja przepływu nie może uruchomić ponownie kampanii należącej już do łańcucha wejść przez zdarzenia i segmenty, z którego pochodzi.

Opcja Exit on leaving segment jest dostępna przy obu ustawieniach częstotliwości w kampaniach Enter segment. Informacje o opuszczeniu segmentu są zachowywane w razie przerwy w działaniu usługi. Wyjście anuluje szkice i wiadomości oczekujące na zatwierdzenie wysyłki. Wiadomość już dopuszczona do wysyłki może trafić do serwera SMTP. Usługa zapisze wynik dostarczenia, a zamknięty przebieg nie wyśle kolejnych wiadomości. Wcześniejsze przebiegi zachowują dane dostępne w momencie ich zakończenia.

Liczbę unikatowych kontaktów, które wyszły na poszczególnych krokach, oblicza istniejące zestawienie minutowe. Schemat odczytuje zapisane wyniki, a lista kontaktów korzysta z bieżących danych i może już zawierać nowsze wyjścia. Uwzględniane są tylko wyjścia z zapisanym krokiem. Wyjścia przed pierwszym krokiem, między krokami oraz historyczne wyjścia bez zapisanej lokalizacji nie są przypisywane do kart.

Podział na przyczyny i licznik kroku korzystają z tego samego zestawienia i czasu aktualizacji. Usługa w jednym zapytaniu liczy unikatowe kontakty dla kroku oraz dla poszczególnych przyczyn. Jeśli otwarto listę ze starszego zestawienia, po kolejnej aktualizacji wróć do schematu i ponownie otwórz listę. Wiersze listy pobierają bieżące dane. Wyjście z zapisanym krokiem i brakującą przyczyną jest uwzględniane w grupie Reason not recorded.

Przycisk przyczyny otwiera bieżące rekordy przebiegów z zachowaniem uprawnień odczytu marketera. Liczba na przycisku pochodzi z zestawienia minutowego i zlicza unikatowe kontakty. Nowsze wyjście może pojawić się na liście przed aktualizacją zestawienia. Reason not recorded otwiera wyjścia na danym kroku z brakującą przyczyną.

Usługa mierzy czas w UTC od wejścia do segmentu, które rozpoczęło poprzedni przebieg. Ustawienie jest niezależne od czasu wyjścia, przetworzenia przez usługę i dostarczenia wiadomości. Pominięte wejścia nie są odkładane do późniejszej wysyłki. Istniejące kampanie mają domyślną wartość zero, a po publikacji ustawienia są zablokowane. Zgoda jest sprawdzana przy każdym przyjęciu. Powrót bez zgody lub przed upływem odstępu zachowuje poprzedni punkt odniesienia.

Proces roboczy zapisuje przyczynę podczas przetwarzania powrotu, więc wpis w Activity może pojawić się z opóźnieniem. Rejestrowanie rozpoczyna się po tej aktualizacji. Wcześniejsze powroty i wejścia bez zgody nie otrzymują wpisu o pominięciu z powodu odstępu.

Zapisz nazwę strefy IANA w atrybucie timezone na najwyższym poziomie profilu. Możesz go edytować w People → Attributes. Każde okno ma własną strefę zapasową. Proces roboczy sprawdza czas lokalny po wejściu na ten krok i podczas kolejnej zaplanowanej kontroli. Sama zmiana atrybutu nie przyspiesza kontroli.

Marketer może sprawdzić okno dla kontaktu, do którego ma dostęp, bez zapisywania go do kampanii. Obliczenie wykorzystuje bieżące dane profilu i kalendarz wybranego kroku. Wynik zakłada, że uczestnik dotrze do tego kroku w podanym czasie i go wykona.

Formularze wyświetla publiczna usługa email. Dla formularzy udostępnij prefiks /forms usługi i ustaw publiczny adres HTTPS w Email service. Zmiany publikacji docierają do usługi zwykle w ciągu 30 sekund. Zmiana definicji formularza unieważnia oczekujące potwierdzenia poprzedniej wersji. Linki działają przez 24 godziny. Jeśli dwa kontakty mają ten sam adres, usuń niejednoznaczność i poproś o ponowienie próby. Środowisko testowe korzysta z adresów example.test i Mailpit.

W Email service → Public form layout ustaw wspólny nagłówek i stopkę. Oba pola przyjmują opcjonalny zwykły tekst z podziałem na wiersze. Strona preferencji korzysta z obu ustawień. Formularz zapisu może zastąpić każde z nich osobno. Zmiany wyglądu są widoczne po odświeżeniu katalogu i zachowują ważność oczekujących linków potwierdzających.

W Email service → Public form layout → Shared form logo prześlij plik PNG lub JPEG i zapisz zmiany. Odoo skaluje obraz do rozmiaru mieszczącego się w 640 × 240 pikselach. Usługa publiczna wyświetla logo nad tekstem nagłówka na stronach zapisu, potwierdzenia i preferencji, również przy własnym nagłówku formularza. Zastąp lub usuń obraz w tym miejscu, aby zaktualizować wszystkie formularze przy kolejnym odświeżeniu katalogu.

Po aktualizacji potwierdź przez Mailpit testową rejestrację z oznaczonego linku. W People → Journeys → View path sprawdź pierwotny formularz i link ze znacznikiem. Zapisywanie źródła rozpoczyna się od nowych wejść przez formularz. Późniejsze zmiany nazwy formularza, mapowania parametru lub atrybutu kontaktu zachowują dane wejścia.

Statystyki obejmują rejestracje przyjęte lub potwierdzone po aktualizacji. Wcześniej zakończone rejestracje są poza tym okresem. Usługa przesyła oczekujące zgłoszenia podczas synchronizacji ustawień, zwykle co dziesięć sekund. Otwórz ponownie lub odśwież formularz, aby zobaczyć aktualne dane. Potwierdzeń może być więcej niż wejść do kampanii, jeśli żadna kampania nie spełniała warunków lub kontakt już do niej dołączył.

Oba wskaźniki wykorzystują dane źródła już zgromadzone w Odoo. W istniejących wierszach wartości procentowe pojawiają się po otwarciu zaktualizowanego raportu.

Odmowa lub niepotwierdzone przekazanie wiadomości zwykle kieruje uczestnika do Needs review. Przebieg może być kontynuowany, gdy osiągalny Branch lub Wait Until w opublikowanym schemacie jawnie sprawdza ten wynik dla tej wiadomości. Szczegóły wysyłki znajdują się w dzienniku dostaw. Późniejsze potwierdzenie aktualizuje dostawę i może wznowić oczekujący krok. Nie powoduje ponownej wysyłki ani cofnięcia dokonanego wyboru ścieżki.

Query Objects odczytuje dane z aktualnymi uprawnieniami pracownika, który opublikował kampanię, w firmie wybranej przy publikacji. Do publikacji i podglądu używaj imiennego konta wewnętrznego. Przed publikacją ustal, które pola można udostępnić zespołowi marketingu, ponieważ wybrane wartości trafią do historii przebiegu. Rekordy ukryte przez reguły dostępu są pomijane. Gdy konto zostanie zarchiwizowane lub utraci dostęp do firmy, modelu albo pola, przebieg kończy się na kroku zapytania. Przyczyna jest widoczna w View path. Źródło zamówień wymaga modułu sale i uprawnień do odczytu zamówień. Proces obsługi wysyłek nie potrzebuje dodatkowych uprawnień w Odoo ani publicznych punktów dostępu.

Przed użyciem znaczników atrybutów przebiegu w szablonach zaktualizuj proces wysyłki do wersji z ich obsługą. Usługa otrzymuje wartości wraz z zadaniem wysyłki i korzysta z dotychczasowego połączenia SMTP. Przetestuj pełny przykładowy przebieg, aby krok Email miał dostęp do wartości zapisanych wcześniej.

Przed publikacją szablonów z filtrem money wdróż odpowiednią wersję obrazu workera. Preview w Odoo i worker formatują waluty zgodnie z regułami Babel. Podczas importu kontaktów podaj ustawienia regionalne, na przykład ru_RU lub en_US, w atrybucie locale. Przy braku lub nierozpoznanej wartości używane jest en_US.

Usługa asynchroniczna odświeża zalecane godziny wysyłki przez istniejące prywatne wywołanie podsumowania workflow. Po instalacji lub aktualizacji stopniowo uwzględnia zarejestrowane kliknięcia, również z wcześniejszych wiadomości. Liczbę wiadomości w próbce sprawdzisz dla kontaktu testowego w Email → Wysyłka → Podgląd czasu wysyłki. Przy opóźnieniu usługi lub eksportu kliknięć planowanie korzysta z ostatniej przetworzonej próbki i stosuje godzinę zapasową do chwili zebrania trzech wiadomości.

Marketerzy utrzymują kolekcje w firmach, do których mają dostęp. Publikuj zapytanie w firmie będącej właścicielem katalogu. Podczas wykonania odczyt pozycji odbywa się z aktualnymi uprawnieniami publikującego. Utrata dostępu kończy przebieg na kroku zapytania. Archiwizacja kolekcji daje pusty wynik w istniejących krokach. Warunki kliknięć korzystają z istniejącego prywatnego eksportu śledzenia i zarejestrowanych czasów zdarzeń.

Przesyłaj zdarzenie celu z identyfikatorem kontaktu i stałym identyfikatorem zdarzenia. Przy ponowieniu użyj tego samego identyfikatora zdarzenia. Do przypisania konwersji służy czas zarejestrowania zdarzenia. Dla zdarzeń w kolejce usługi jest to pierwotny czas przyjęcia. Cele dotyczą wysyłek z opublikowanym celem. Każda kampania przypisuje pasujące zdarzenia niezależnie.

Jeśli Wait Until czeka na zdarzenie profilu lub konwersję wiadomości i po upływie terminu nadal nie wybiera ścieżki, sprawdź potwierdzenia przyjęcia zdarzeń. Wcześniejsze zdarzenie innego kontaktu również może opóźnić decyzję. Jeśli którakolwiek ścieżka sprawdza otwarcie lub kliknięcie, sprawdź też kolejkę śledzenia. Porównaj czas zdarzenia w aktywności kontaktu z czasem decyzji w historii przebiegu.

W ustawieniach Email service limit połączeń dotyczy eksportu reakcji i przychodzących zdarzeń profilu. Przy limicie dwóch połączeń usługa może wysłać dwie partie po 32 zdarzenia, jeśli dotyczą różnych kontaktów. Zdarzenia jednego kontaktu zachowują kolejność w kolejce. W trybie wieloprocesowym Odoo ustaw wewnętrzny adres magistrali w ODOO_BUS_URL, a adres dla HTTP RPC w ODOO_URL.

Jednorazowe wysyłki korzystają z istniejącej usługi pocztowej i jej wewnętrznych wywołań do doboru odbiorców i aktualizacji statystyk. Jeśli termin wysyłki minął, a pole „Czas doboru odbiorców” jest puste, sprawdź połączenie usługi z Odoo. Po dobraniu odbiorców porównaj ich liczbę z listą i sprawdź wyniki SMTP w dzienniku wysyłki. Liczba oczekujących obejmuje osoby czekające na utworzenie przebiegu lub zakończenie wysyłki.

Zatwierdzona partia SMTP może zakończyć wysyłkę podczas przerwy. Wstrzymana wysyłka z ustaloną grupą odbiorców zachowuje oczekujące wiadomości po restarcie usługi.

Przed wymianą obrazu usługi asynchronicznej na wersję rejestrującą odpowiedzi SMTP zaktualizuj Odoo. W celu sprawdzenia diagnostyki włącz Chaos na izolowanej instancji Mailpit i wymuś po jednej odmowie dla nadawcy i odbiorcy. Wyłącz Chaos i sprawdź odbiór kolejnej wiadomości. Porównaj kod i odpowiedź serwera z Dziennikiem wysyłki. Dotychczasowe zasady obsługi wyników i ponowień nadal obowiązują.

Otwórz **Usługa e-mail → Pokaż domeny z ograniczeniem**, aby sprawdzić domeny objęte spowolnieniem po tymczasowych odmowach SMTP. Wiersz pokazuje kod i czas ostatniej odmowy 4xx, termin kolejnej wysyłki i koniec ograniczenia. Porównywana jest domena po znaku @ w adresie odbiorcy koperty, bez uwzględniania wielkości liter. Kolejna odmowa 4xx podczas spowolnienia przedłuża je o pięć minut od tej odmowy. Inne domeny i surowsze limity poszczególnych wysyłek działają niezależnie.

Ponowienia przechodzą przez zwykłą kolejkę, która ponownie sprawdza zgodę, limit wysyłki i ograniczenie domeny odbiorcy. Wysyłka może nastąpić później niż wskazany termin. Zmiana adresu lub cofnięcie zgody zatrzymuje ponowną wysyłkę. Aktualizacja zachowuje wyniki wcześniej zakończonych wysyłek.

Usługa asynchroniczna aktualizuje oba liczniki ponowień SMTP w ramach zwykłego raportu, najwyżej raz na minutę. Pod licznikami widnieje czas ostatniego pomiaru. Przed pierwszym pomiarem wartości są niedostępne. Jeśli raporty przestaną napływać, monitor zachowuje ostatni pomiar i wyświetla ostrzeżenie. Wynik pojedynczej wysyłki można sprawdzić w dzienniku wysyłki.

Licznik otwiera szczegóły dostaw administratorom z uprawnieniem do odczytu dziennika wysyłki. Zwykle uprawnienie to nadaje grupa Customer Marketing. Administratorzy mający dostęp tylko do monitora nadal widzą oba liczniki.

Przed wdrożeniem usługi zgłaszającej kod przyjęcia zaktualizuj moduł Odoo. Dla wcześniejszych wiadomości aktualizacja przenosi ostatnią próbę możliwą do ustalenia z zachowanych danych. Wcześniejszych odpowiedzi ani brakujących znaczników czasu nie można odtworzyć. Spóźnione potwierdzenie aktualizuje odpowiednią niepotwierdzoną próbę.

Stopniowy wzrost jest opcjonalny dla każdej wysyłki. Doby liczone są według UTC niezależnie od stref czasowych odbiorców. Pierwsze zatwierdzenie w nowym dniu wysyłki sprawdza poprzedni aktywny dzień. Każda wiadomość, której wysyłki próbowano tego dnia, liczona jest raz, także przy ponowieniach. Jeśli odsetek wiadomości z co najmniej jedną odmową 4xx przekroczy próg (domyślnie 5%), limit pozostaje na tym samym poziomie. Brak danych lub niepotwierdzone wyniki również wstrzymują wzrost. Po dniu z dobrym wynikiem limit rośnie o jeden poziom, również po przerwie. Ponowienia nie zajmują kolejnych miejsc w limicie dziennym. Limit minutowy i ograniczenia domenowe dotyczą każdej próby.

Odsetek odmów określa, jaka część różnych wiadomości z próbą wysyłki w danym dniu UTC otrzymała co najmniej jedną odpowiedź 4xx. Dwie odpowiedzi 451 i udane ponowienie tej samej wiadomości dają jedną wiadomość z odmową. Pusty odsetek oznacza brak próbki. Po aktualizacji historia obejmuje bieżący lub ostatni dzień oraz poprzednią decyzję, jeśli została zachowana.

Poprzednia wysyłka musi mieć ustaloną grupę odbiorców. Warunki dotyczące otwarć i kliknięć wymagają śledzenia. Brak śledzenia linku wyklucza wiadomość z grupy bez kliknięcia. Przed pilną wysyłką sprawdź, czy dane o aktywności dotarły do Odoo.

Wartości właściwości najwyższego poziomu są porównywane jako tekst z uwzględnieniem wielkości liter. Brak właściwości wyklucza dopasowanie. Domyślnie pomiar rozpoczyna się od przyjęcia przez SMTP, również w przypadku wcześniejszych wysyłek. Pomiar od otwarcia lub kliknięcia wymaga śledzenia. Kliknięcie wymaga także śledzonego linku w wiadomości.

Usługa aktualizuje dzienny wolumen wraz z minutowym podsumowaniem. Po zakończeniu wysyłki wykorzystywane są jej końcowe wyniki. Starszych wiadomości bez czasu rozpoczęcia próby nie można przypisać do dnia.

Testy A/B korzystają ze zwykłego podsumowania i cyklu pobierania zadań usługi. Uwzględnij czas ponowień, harmonogramy lokalne, limity tempa, odświeżanie podsumowania i kolejkę śledzenia. Obserwacja trwa również podczas wstrzymania. Wybór zwycięzcy i nowe wysyłki czekają na wznowienie. Pozostali odbiorcy zachowują pierwotne najwcześniejsze terminy wysyłki i podlegają kontroli zgód oraz limitów. Na wynik wpływają konwersje zgodne z celem do końca testu włącznie. Późniejsze konwersje pozostają w wynikach ogólnych.

Istotność statystyczną można włączyć dla każdej wysyłki osobno. Domyślny wariant rezerwowy to A, a przedłużenie wynosi zero minut. Przed potwierdzeniem można ustawić do 525600 dodatkowych minut. Usługa porównuje grupy tylko w zaplanowanych terminach. Przedłużenie liczy się od pierwotnego terminu, nawet przy opóźnieniu kolejki lub wstrzymaniu wysyłki. Ci sami odbiorcy mają więcej czasu na reakcję. Wielkość grupy testowej i okres pomiaru konwersji pozostają takie same.

## Odświeżanie odbiorców

Użytkownicy grupy Customer Marketing mogą przeglądać indeks danych i historię członkostwa. Usługa dostarczania aktualizuje je za pomocą prywatnego konta procesu roboczego. Aktualizuj moduł i proces roboczy razem. Katalog sprawdza zmiany co pięć minut. Nowe segmenty zwykle trafiają do kolejki w ciągu 30 sekund. Przy dużej kolejce wyniki mogą być opóźnione. Brak czasu zliczenia oznacza, że pierwsza obserwacja jest w toku.

Sprawdź pola **Indeks danych** → **Odświeżono** i **Segmenty** → **Ostatnie zliczenie**. Jeśli dane są nieaktualne, sprawdź połączenie procesu roboczego i poszukaj w dzienniku prób ponownego odświeżenia odbiorców. Podgląd i zapisy do kampanii nadal używają bieżących filtrów. Chroń nazwy kluczy i zdarzeń jako metadane. Przykładowe wartości są zamaskowane, ale nazwy są widoczne dla marketerów.

## Wspólny projekt wiadomości e-mail

Użytkownicy grupy Customer Marketing mogą zarządzać **Stylami marki**, komponentami wielokrotnego użytku i tłumaczeniami. Wybierz sześciocyfrowe kolory szesnastkowe, czcionkę i szerokość od 360 do 800 pikseli. W obrazach i przyciskach stosuj stałe publiczne adresy HTTPS. Zmiana marki lub komponentu wpływa na szkice w całym obszarze roboczym. Opublikuj nową kampanię, aby uwzględnić zmiany w przyszłych wysyłkach.

Powiąż atrybut języka szablonu z polem kontaktu zawierającym kod języka, np. `locale` z wartością `pl_PL`. Wprowadź treść tłumaczeń. Sprawdź wersję domyślną i każde tłumaczenie na fikcyjnych kontaktach z aktywną subskrypcją. Historyczne dostarczenia bez zapisanego szablonu i języka nie wchodzą do statystyk językowych. Testy Mailpit utworzone w nowym edytorze liczą się jako dostarczenia.

## API wiadomości transakcyjnych

Przyznaj integracji usługi pocztowej zakres `transactional`. Jej wewnętrzne konto Odoo musi należeć do grup Customer Service Ingress i Customer Email API Sender. Wyślij JSON pod adres `POST /api/v1/transactional` usługi pocztowej z tokenem Bearer tej integracji.

```json
{
  "template": "order.confirmed",
  "recipient": "customer-42",
  "request_id": "order-598",
  "data": {"order": "598"}
}
```

Podaj klucz opublikowanego szablonu i zewnętrzny identyfikator jednego istniejącego profilu. Opcjonalny obiekt `data` przekazuje wartości tylko dla tej wiadomości. Wybierz `request_id` o długości od 1 do 200 znaków, unikalny wśród wszystkich integracji wysyłających wiadomości w tej bazie danych. Przy ponawianiu zachowaj ten sam identyfikator i treść żądania.

Kod HTTP 202 potwierdza dodanie do kolejki. Sprawdzaj adres z nagłówka `Location` z tym samym tokenem Bearer, aż status żądania zmieni się na `applied` lub `rejected`. Ponowne żądanie zwraca dotychczasowe potwierdzenie z kodem HTTP 200. Dopóki potwierdzenie jest przechowywane, zmiana treści przy tym samym identyfikatorze powoduje błąd HTTP 409. Potwierdzenie przetworzonego żądania zawiera wewnętrzny numer żądania i liczbę zakwalifikowanych odbiorców `enrolled`. Sprawdź dostawę w dzienniku wysyłki i w Mailpit.

## Globalne limity wiadomości marketingowych

W ustawieniach **Usługi pocztowej** określ limity na kontakt w ciągu ostatnich 24 godzin i siedmiu dni oraz minimalny odstęp w minutach. Zero wyłącza daną regułę. Domyślnie wszystkie trzy wartości wynoszą zero. Na przykład wartości 1, 3 i 480 dopuszczają jedną wiadomość w ciągu dowolnych 24 godzin i trzy w tygodniu przy odstępie co najmniej ośmiu godzin. Osiągnięcie limitu danego kroku nadal powoduje pominięcie wiadomości.

Wybierz natychmiastowe pominięcie lub oczekiwanie na możliwość wysyłki. Maksymalny czas oczekiwania wynosi domyślnie 48 godzin od pierwszego odroczenia. Zmiany obowiązują przy kolejnej autoryzacji i nie przyspieszają już odroczonych wysyłek. Wiadomości transakcyjne nie zużywają limitu marketingowego i nie czekają na jego zwolnienie. Nadal obowiązują zgody, subskrypcje tematów i ograniczenia transportowe.

## Publikacja, linki i zarządzanie kampaniami

Grupa Customer Marketing zarządza wspólną biblioteką fragmentów, publikacją szablonów i stanem kampanii. Nie umieszczaj sekretów we fragmentach, adresach, parametrach ani udostępnionych polach. Marketing korzysta ze wspólnej przestrzeni w tej bazie. Przy wyzwalaczu rekordu autor publikacji udostępnia identyfikator źródła, nazwę, śledzone pole lub relację oraz jawnie dodane pola, w tym wcześniejsze wartości dla tego samego odbiorcy. Przed publikacją potwierdź zgodę na udostępnienie tych danych. Zachowaj dostęp autora do firmy i rekordów źródłowych.

Najpierw zaktualizuj Odoo, następnie obraz usługi. Zachowaj prywatny klucz RPC, publiczny adres HTTPS usługi, wolumin śledzenia i trasę Mailpit. Usługa sprawdza zatrzymania w zwykłym cyklu przyjmowania uczestników. Jeśli kampania nadal kończy ścieżki, sprawdź historię statusów, oczekujące zatwierdzenia i niepewne wyniki SMTP. Przed ponowieniem sprawdź wynik poprzedniej próby.

Podgląd linków i kontrola wiadomości działają lokalnie. Żaden ekran nie sprawdza dostępności zewnętrznych usług. Wyłącz podpisane adresy z modyfikacji. Twórz wspólną kopię katalogu SQLite i Odoo, aby zachować przekierowania, parametry i historię pomiarów.

## Uprawnienia i limity plików CSV z kontaktami

Użytkownicy grupy Customer Marketing mogą importować do 1000 wierszy danych i 32 kolumn w pliku o rozmiarze do 2 MiB. Użyj kodowania UTF-8 i oddziel wartości przecinkami, średnikami lub tabulatorami. Nadaj każdej kolumnie unikalny nagłówek. Kreator przyjmuje tekst i pojedyncze wartości JSON. Nie umieszczaj poufnych danych w pliku źródłowym, nawet w pomijanych kolumnach. Każdy użytkownik ma dostęp wyłącznie do własnych plików tymczasowych i mapowań kolumn.

Eksport wymaga również uprawnienia do eksportu w Odoo. Plik o rozmiarze do 10 MiB może zawierać do 10 000 widocznych profili, cztery standardowe kolumny oraz do 28 wybranych atrybutów. Segment obejmuje również profile bez subskrypcji, chyba że zaznaczysz **Tylko profile z subskrypcją**. Znaki rozpoczynające formuły w arkuszach kalkulacyjnych są poprzedzane apostrofem. Sprawdź takie komórki przed ponownym importem pliku. Pobierz pliki przed zamknięciem kreatora i przestrzegaj zasad ochrony danych osobowych.

## Podłączanie źródła profili

1. Włącz zakres `identify` tylko dla zaufanego źródła, które może aktualizować profile w całej bazie. Dla każdego źródła utwórz osobne wewnętrzne konto Odoo z grupami **Customer Service Ingress** i **Customer Profile API Writer**. Podczas rotacji kluczy zachowaj tożsamość integracji i użytkownika Odoo.
2. Z tokenem usługi i typem treści `application/json` wyślij `POST /api/v1/identify` z treścią `{"request_id":"sync-1","external_id":"profile-1","email":"ada@example.test","name":"Ada","attributes":{"plan":"trial"}}`. Do utworzenia profilu użyj wolnego adresu testowego. Przy aktualizacji możesz pominąć adres. Każdej zmianie nadaj nowy losowy identyfikator żądania. Nie umieszczaj w nim sekretów ani danych osobowych.
3. HTTP 202 potwierdza dodanie do kolejki. Sprawdzaj adres z `Location` z tym samym tokenem, aż status `queued` się zmieni. Po `applied` sprawdź profil przed wysłaniem powiązanych zdarzeń. Przy `rejected` sprawdź identyfikator zewnętrzny, adres i atrybuty. Nie można przenosić adresów między profilami. Jeśli odpowiedź zaginęła, ponów żądanie z identyczną treścią. HTTP 409 oznacza użycie tego samego identyfikatora z inną treścią. Przed ponowną wysyłką porównaj pierwotne żądanie.
4. Twórz wspólną kopię zapasową kolejki i Odoo. System usuwa potwierdzenia zakończonych żądań starsze niż siedem dni podczas kolejnego przetwarzania. Oba systemy zachowują klucze i skróty chroniące przed powtórzeniami. Przed wyłączeniem zakresu zaczekaj na przetworzenie żądań.

## Dostęp do wyzwalaczy rekordów i wysyłka

Publikuj z imiennego konta wewnętrznego użytkownika marketingu z prawem odczytu rekordów źródłowych i dostępem do właściwej firmy. Powiąż każdy profil z kontaktem Odoo. Kontakty są dostępne domyślnie. Sprzedaż, CRM, Księgowość, Zakupy, Magazyn, Projekty, Wydarzenia i Pomoc techniczna wymagają odpowiednich aplikacji. Źródło księgowe obejmuje faktury klientów. Usługa ponownie sprawdza aktualne uprawnienia osoby publikującej oraz firmę. Odebranie dostępu lub zmiana powiązania z odbiorcą mogą zakończyć aktywną ścieżkę.

Do obsługi wejść, sprawdzania dat i wyjść użyj istniejącej usługi pocztowej. Nowe wyzwalacze zmian obserwują zmiany zapisane w Odoo od chwili uruchomienia. Nie importują wcześniejszych zmian. Wyzwalacze daty rekordu sprawdzają też istniejące rekordy i powtarzają sprawdzanie mniej więcej co 15 minut. Aby zweryfikować konfigurację, zmień miasto kontaktu testowego, otwórz ścieżkę uczestnika i sprawdź w Mailpit dostarczenie wiadomości na adres z aktywną subskrypcją w domenie `example.test`.

## Przekazywanie kwot do celów

Przekaż unikalny zewnętrzny identyfikator zdarzenia dla każdego zakupu. Przy ponowieniu użyj tego samego identyfikatora. Przypisz kwotę i kod waluty do dwóch odrębnych właściwości najwyższego poziomu. Podaj nieujemną liczbę dziesiętną lub tekst z kropką dziesiętną bez separatorów tysięcy. Wysyłaj kod waluty celu z każdym zdarzeniem. Usługa zaokrągla każdą kwotę zgodnie z ustawieniami waluty i nie przelicza walut po kursie.

Istniejąca usługa podsumowań aktualizuje wyniki celów i szczegóły przypisania. Otwórz raport, aby zlecić odświeżenie, i sprawdź pole **Aktualizacja celu**. Jeśli suma wydaje się za niska, przejrzyj **Zdarzenia bez przychodu** i sprawdź zapisaną nazwę zdarzenia, okno, właściwości i walutę. Różne kampanie mogą uwzględnić ten sam zakup.

## Planowanie newsletterów

Usługa dostarczania sprawdza kalendarz raz na minutę. Harmonogram może uruchomić lub wznowić użytkownik z uprawnieniami marketingowymi i dostępem do wybranej firmy. Utrata dostępu lub błąd weryfikacji szablonu wstrzymuje harmonogram. Rozwiąż problem i wznów wysyłkę. Wydanie jest pomijane, jeśli opóźnienie przekracza godzinę lub poprzednia wysyłka jeszcze trwa. Przed wznowieniem wstrzymanej wysyłki sprawdź sekcję **Historia wydań**.

## Konfiguracja raportów PDF w wiadomościach transakcyjnych

Do publikacji użyj imiennego konta użytkownika wewnętrznego z grupy **Customer Marketing**, który ma prawo drukować dokument w wybranej firmie. Raport z danymi kontaktowymi jest już dostępny. Dla zamówień zainstaluj aplikację Sprzedaż, a dla faktur i korekt aplikację Księgowość. Sprawdź, czy Odoo może wydrukować wybrany raport za pomocą mechanizmu PDF i wczytać zasoby raportu. Przed włączeniem załączników zaktualizuj jednocześnie Odoo i usługę wysyłki.

Dla szablonu z domyślnym kluczem przekaż `"data": {"report_id": 598}` w zwykłym żądaniu wysyłki wiadomości transakcyjnej. Zastąp `598` identyfikatorem rekordu Odoo. Integracja nie może wybierać raportu ani przesyłać plików. Każda wiadomość może zawierać jeden PDF o rozmiarze do 2 MiB. W potwierdzeniu sprawdź, czy żądanie zostało odrzucone. Późniejsze błędy znajdziesz w dzienniku wysyłki. Sprawdź powiązanie z kontaktem, zgodność adresów, stan dokumentu i uprawnienia osoby publikującej. Po błędzie generowania usługa ponawia próbę po 1, 5 i 15 minutach. Czwarty błąd kończy wysyłkę.

## Języki stron publicznych

Aktywuj w Odoo języki używane przez zespół. W sekcji **Usługa poczty → Wygląd formularzy publicznych** przetłumacz wspólny nagłówek i stopkę. Moduł zawiera angielskie, polskie i rosyjskie wersje elementów sterujących. Pozostałe aktywowane języki korzystają z katalogu tłumaczeń modułu. Jeśli brakuje tłumaczenia, pojawia się tekst angielski. W nowych linkach pozostaw parametr `lang` do wyboru języka.

Najpierw zaktualizuj moduł, potem odpowiedni obraz usługi i zachowaj wolumen SQLite. Poczekaj około 30 sekund na odświeżenie katalogu formularzy. Przetestuj polski formularz z adresem w domenie `example.test`. W Mailpit sprawdź, czy wartość nagłówka `Content-Language` jest zgodna z parametrem `lang` w linku do potwierdzenia zapisu. Otwórz link, potwierdź zapis i sprawdź stronę ustawień subskrypcji. Zmiana tytułu, wprowadzenia lub definicji pola może unieważnić oczekujące potwierdzenia w danym języku. Zmiana kolorów, logo, nagłówka lub stopki pozwala nadal korzystać z tych samych linków.

## Rezygnacja jednym kliknięciem

Zaktualizuj moduł i usługę razem. Zachowaj istniejące przekierowanie publicznego prefiksu ustawień subskrypcji do usługi. W Mailpit sprawdź obecność nagłówków `List-Unsubscribe` i `List-Unsubscribe-Post` w źródle wiadomości marketingowej. Zachowaj adres URL w tajemnicy. Dla testowego kontaktu wyślij na ten adres żądanie POST z wartością formularza `List-Unsubscribe=One-Click`. Sprawdź, czy wysyłka jest wyłączona, tematy pozostały zaznaczone, a historia zgód zawiera tylko jedno wycofanie zgody mimo powtórzenia żądania. Konfiguracja Mailpit nie obejmuje podpisywania DKIM i nie gwarantuje wyświetlenia przycisku rezygnacji w aplikacji pocztowej.

## Symulator ścieżki i przykłady zastosowań

Oba narzędzia są dostępne dla grupy **Customer Marketing**. Zapytania w symulatorze uwzględniają prawa odczytu bieżącego użytkownika i wybraną firmę. Opublikowane zapytania wymagają również zachowania dostępu przez osobę publikującą. Jeśli zapytanie jest niedostępne, sprawdź pola, firmę i uprawnienia do zamówień, kontaktów lub kolekcji. Podczas prezentacji korzystaj z kontaktu testowego i przykładowych wartości.

Symulator działa w Odoo bez usługi wysyłkowej, konta SMTP czy adresu publicznego. Scenariusz jest przechowywany tylko w bieżącym widoku. Aby osobno sprawdzić wysyłkę, skieruj całą pocztę z bazy testowej do Mailpit i wybierz polecenie wysyłki testowej. Strona **Przykłady zastosowań** wyświetla poradnik z zainstalowanego modułu w języku użytkownika, a przy braku tłumaczenia po angielsku. Przełącznik języka korzysta z dołączonych tłumaczeń, nawet jeśli w Odoo włączony jest tylko angielski.
