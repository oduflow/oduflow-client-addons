<!-- i18n source=user_guide.md sha=c668875dbcb4 lang=pl -->
# Kampanie e-mail

Praktyczne przykłady znajdziesz w **OduCustomer → Przykłady zastosowań**. Wybierz temat lub wyszukaj frazę, na przykład **Wait Until**. Wpisz `#12`, aby otworzyć przykład symulacji ścieżki. Liczby obok tematów wskazują, ile przykładów pasuje do wyszukiwania. Kliknij tytuł, aby zobaczyć kroki i oczekiwany wynik, lub wybierz **Rozwiń wszystko**, aby porównać przykłady. W nagłówku strony wybierz English, Русский lub Polski. Zmiana języka dotyczy tylko poradnika, a wybrany numer przykładu pozostaje otwarty.

## Odbiorcy i zgody

W OduCustomer → People dodaj profil z unikatowym identyfikatorem zewnętrznym i adresem e-mail. Włącz Email consent po uzyskaniu zgody odbiorcy. W razie potrzeby wybierz tematy. W standardowym imporcie Odoo użyj ponownie identyfikatora Odoo External ID rekordu. Osobny kreator importu CSV porównuje identyfikator biznesowy profilu. W Activity wybierz Consent, aby zobaczyć zmiany zgody i tematów.

W Segments wybierz członków ręcznie lub ustaw regułę dynamiczną. Segmenty dynamiczne łączą końcówkę adresu, zdarzenie i dodatkowe warunki profilu. Preview audience pokazuje aktualny zbiór subskrybentów. Przed wysyłką kampania tematyczna sprawdza również zgodę na dany temat.

## Przygotowanie i uruchomienie

W Email templates przygotuj temat i treść HTML. Wstaw `{{name}}`, aby je spersonalizować. Na karcie Preview wybierz profil testowy i kliknij Send to Mailpit. Test utworzy oddzielną kampanię z zapisem wysyłki.

W Campaigns wybierz odbiorców, czas rozpoczęcia i wyzwalacz. Current audience jednorazowo zapisuje uczestników. Enter segment dodaje pasujące profile podczas okresowych kontroli. Profile event dodaje profil po otrzymaniu wskazanego zdarzenia. Ułóż kroki wysyłki i oczekiwania. Równe granice oznaczają stałe opóźnienie, różne granice oznaczają losowe opóźnienie w minutach. Użyj Only after event, aby wykonać krok warunkowo. Ustaw Exit on event, aby zakończyć ścieżkę po osiągnięciu celu.

Schedule publikuje wersję. W Participants sprawdź bieżący krok i termin. Deliveries pokazuje wynik każdej wysyłki. SMTP accepted oznacza przyjęcie przez serwer testowy. Needs review wskazuje niepewny wynik. Powiel zaplanowaną kampanię, aby przygotować nową wersję. Odbiorca może zmienić zgodę i wybrane tematy przez odnośnik w przechwyconej wiadomości.

## Jak sprawdzić ścieżkę kontaktu bez wysyłania wiadomości

W sekcji **Kampanie** otwórz zapisany szkic lub opublikowaną kampanię z co najmniej jednym krokiem. Wybierz **Workflow designer → Symulator**. Potrzebujesz uprawnień **Customer Marketing**. Symulator nie rejestruje uczestnictwa, dostarczenia ani zdarzeń śledzenia. Niczego nie wysyła do serwera SMTP ani do Mailpit. Profile, segmenty i statystyki kampanii pozostają bez zmian.

1. W polu **Kontakt** wyszukaj osobę według nazwy, adresu e-mail lub identyfikatora zewnętrznego. Ustaw **Wirtualny czas rozpoczęcia** w wyświetlanej strefie czasowej. Zegar od razu przechodzi do końca każdego oczekiwania.
2. Podaj wartości wyzwalacza jako obiekt JSON. W kampanii uruchamianej przez zakup wpisz `{"order_number":"SO-A"}` w polu **Dane zdarzenia wyzwalającego**. Inne wyzwalacze mogą udostępniać początkowe dane ścieżki, atrybuty źródła zapisu lub pola rekordu źródłowego.
3. W sekcji **Atrybuty kontaktu** zmień wartości tylko na czas tej symulacji. Jeśli **Branch** sprawdza, czy kontakt ma co najmniej 100 punktów, wpisz `{"points":99}`. Wybierz **Uruchom symulację** i sprawdź wyjście **No**. Wybierz **Edytuj scenariusz**, podaj `{"points":100}` i sprawdź wyjście **Yes**.
4. W sekcji **Symulowane zdarzenia** dodaj do 20 zdarzeń. Podaj opóźnienie każdego z nich w pełnych minutach od rozpoczęcia symulacji. Aby sprawdzić oczekiwanie na zakup, dodaj na przykład `purchase` w 30. minucie.

### Porównanie kliknięcia z upływem czasu oczekiwania

Ustaw krok **Email** z natychmiastową wysyłką, a za nim **Wait Until** z oczekiwaniem na kliknięcie linku rejestracyjnego w tej wiadomości i limitem 60 minut. W sekcji **Wyniki wysyłki wiadomości** wybierz **Kliknięcia**, wskaż dokładny adres śledzonego linku i wpisz 10 w polu **Minuty od wysłania wiadomości**. Ścieżka kliknięcia powinna zostać wybrana dziesięć minut po symulowanej wysyłce. Powtórz próbę z samym wynikiem **Przyjęte przez SMTP**, aby zobaczyć upływ limitu czasu. Wyłączone śledzenie lub brak linku w wiadomości uniemożliwia zarejestrowanie kliknięcia.

### Jak odczytać wynik

Kliknij wyróżnioną kartę albo wiersz na osi czasu lub użyj przycisku **Odtwórz** i strzałek. Liczby na znacznikach wskazują kolejność odwiedzania kroków. Etykieta kroku zachowuje jego pierwotny numer na schemacie. Pozycja 2 / 4 oznacza drugi z czterech odwiedzonych kroków. Sprawdź czas wejścia i wyjścia, wyniki warunków, wybraną gałąź i **Podgląd tekstu wiadomości**. Przycisk **Odtwórz ponownie** pokazuje ten sam wynik. Przycisk **Zamknij symulator** usuwa scenariusz.

Otwórz **Uwagi do symulacji**, aby sprawdzić założenia. Symulator sprawdza zgodę, subskrypcję tematu kampanii i filtry zdarzenia przy wejściu. W przypadku kontaktu spoza grupy odbiorców może założyć wejście i wyświetlić ostrzeżenie. Konieczność zatwierdzenia lub sprawdzenia dostarczenia może wstrzymać ścieżkę. Powód znajdziesz nad osią czasu.

Symulator odczytuje istniejącą historię i dostępne rekordy. Zaawansowane reguły segmentów korzystają z zapisanego członkostwa. **Batch Update** uwzględnia tylko wybrany kontakt. Wyniki losowania służą jako przykłady. Symulacja nie przewiduje opóźnień w rzeczywistej kolejce ani nie potwierdza wysłania wiadomości.

## Otwarcia i kliknięcia

W edytorze schematu otwórz kartę Email i wybierz Tracking. Track opens dodaje piksel pomiarowy. Track clicks zastępuje odpowiednie odnośniki linkami śledzącymi. Początkowo oba przełączniki są włączone. Aby mierzyć tylko kliknięcia, wyłącz Track opens. Wyłączenie śledzenia w kampanii wyłącza oba pomiary we wszystkich wiadomościach. Link do preferencji działa w każdym trybie.

Przed zaplanowaniem włącz Track opens and clicks. Lista kampanii pokazuje liczbę odrębnych wiadomości z żądaniem obrazu lub odnośnika. W Delivery log otwórz wiadomość i wybierz Engagement, aby sprawdzić cel, liczbę żądań oraz czas pierwszego i ostatniego żądania. Pobranie obrazu i kliknięcie są liczone niezależnie. Blokowanie obrazów, serwery pośredniczące i automatyczne skanery odnośników wpływają na wyniki.

Aby opublikować kampanię dla integracji, wybierz wyzwalacz API request. Wysyłka rozpoczyna się po otrzymaniu żądania. Karta API requests pokazuje klucz żądania, opcjonalnego indywidualnego odbiorcę i liczbę zapisanych uczestników.

## Porównanie dwóch wiadomości

W wersji roboczej kampanii włącz Track opens and clicks. W kroku wysyłki wybierz podstawowy szablon i inny szablon w polu Variant B. Ustaw udział B od 1 do 99 procent. Aby sprawdzić sam temat, pozostaw taką samą treść obu wiadomości. Uruchomienie kampanii utrwala obie wersje. Profil zachowuje wariant dla tego kroku również przy kolejnych żądaniach API. W małej grupie podział może być nierówny.

Otwórz A/B results i porównaj dwa wiersze dla każdego kroku eksperymentu. Assigned oznacza przygotowane wiadomości, a Accepted wiadomości przyjęte przez SMTP. Open % oraz Click % oblicza się względem przyjętych wiadomości. Każda wiadomość jest liczona raz dla danego wskaźnika. Porównuj odsetki wraz z liczbą przyjętych wiadomości. Aby użyć wybranego szablonu w następnej kampanii, powiel kampanię i zmień krok w wersji roboczej.

## Wyniki kampanii

Otwórz Reports, wybierz pierwszą i ostatnią datę wysyłki i kliknij Apply dates. Początkowy okres obejmuje ostatnie 30 dni kalendarzowych w strefie czasowej użytkownika Odoo. Każdy wiersz odpowiada kampanii z co najmniej jedną wiadomością przyjętą przez SMTP, której wysyłka rozpoczęła się w wybranym okresie. Późniejsze otwarcia i kliknięcia aktualizują dane za okres wysyłki.

Kliknij liczbę w kolumnie Accepted, Opened lub Clicked, aby otworzyć odpowiednie wiadomości. Wiele kliknięć w jednej wiadomości liczy się raz. Odsetki w wierszu sumy są obliczane względem wszystkich przyjętych wiadomości w okresie. Export CSV pobiera widoczną tabelę z identyfikatorami kampanii i wierszem podsumowania.

Aby wrócić do danego okresu, zastosuj daty, kliknij Save period, wpisz nazwę i kliknij Save report. Wybierz nazwę w My saved reports, aby przeliczyć wyniki dla tych samych dat. Każdy marketer ma prywatną listę i może używać tej samej nazwy co inna osoba. Przycisk Delete saved report usuwa wybraną pozycję po potwierdzeniu.

W **Raporty → Konwersja według wiadomości** ustaw i zastosuj daty wysyłki, a następnie wybierz kampanię. Dla każdego opublikowanego kroku Email zobaczysz, dla ilu różnych kontaktów serwer SMTP przyjął wiadomość w tym okresie. Kontakt, który otrzymał wiadomość z tego samego kroku dwukrotnie, liczy się raz. Współczynnik konwersji to odsetek tych odbiorców, którym przypisano zdarzenie celu. Zakup po ostatnim dniu raportu również się liczy, jeśli wiadomość wysłano w wybranym okresie, a zakup nastąpił w jej oknie konwersji. Kreska oznacza krok bez celu lub brak odbiorców do wyliczenia odsetka.

## Bloki wielokrotnego użytku

Otwórz Design blocks i utwórz nazwany fragment wiadomości, na przykład powitanie lub podpis. W bloku możesz użyć {{name}}. W Email templates otwórz kartę Design blocks, dodaj wiersz i wybierz blok oraz jego położenie przed treścią wiadomości lub po niej. Przeciągaj wiersze, aby zmienić kolejność bloków w danym położeniu.

Na karcie Preview wybierz profil testowy, aby zobaczyć kompletną wiadomość. Send to Mailpit wysyła kopię do skrzynki testowej na adres profilu z aktywną subskrypcją. Zmiana wspólnego bloku aktualizuje podgląd i przyszłe publikacje wszystkich szablonów, które go używają. Zaplanowane kampanie zachowują opublikowaną treść. Archiwizacja ukrywa blok na liście wyboru i zachowuje go w szablonach, w których już go umieszczono.

## Scenariusze z rozgałęzieniami

W wersji roboczej kampanii otwórz Workflow designer. Dodaj wiadomość, oczekiwanie lub rozgałęzienie. Kliknij kartę, aby zmienić nazwę, treść, kolejność i przejścia. Warunkiem rozgałęzienia może być zdarzenie profilu, otwarcie lub kliknięcie. Otwarcia i kliknięcia dotyczą ostatniej wiadomości przyjętej przez serwer SMTP w bieżącym przebiegu danego uczestnika. Oczekiwanie przed rozgałęzieniem daje odbiorcy czas na reakcję. Jeśli serwer nie przyjął jeszcze wiadomości lub nie odnotowano odpowiedniej reakcji, uczestnik trafia na ścieżkę No.

Przyciskami plus i minus nad diagramem można przybliżyć lub oddalić widok. Kliknij wartość procentową, aby wrócić do 100%. Opcja „Dopasuj do szerokości” utrzymuje wszystkie gałęzie w widoku po zmianie szerokości okna. Funkcja działa w kampaniach roboczych i opublikowanych.

Kliknij Yes lub No na karcie, a następnie wybierz późniejszą kartę albo Finish. Przycisk Next na karcie wiadomości lub oczekiwania pozwala przejść do wspólnego kroku lub zakończyć ścieżkę. Domyślnie zwykły krok prowadzi do następnego według kolejności sortowania. Przy publikacji Schedule sprawdza, czy wszystkie kroki są osiągalne, przejścia prowadzą naprzód, a obie gałęzie mają różne cele. Aby zmienić opublikowany scenariusz, zduplikuj kampanię.

Otwórz Participants i wybierz View path. Widać tam odwiedzone kroki, czas decyzji i wyniki Yes lub No. Każdy warunek jest oceniany raz. Późniejsze żądanie śledzenia aktualizuje wskaźniki zaangażowania, a uczestnik pozostaje na wybranej ścieżce.

## Warunki, Wait Until i Time Window

W projektancie przepływu otwórz kartę i na zakładce Conditions wybierz Add a line. Wskaż atrybut profilu, atrybut zdarzenia początkowego, atrybut przebiegu, nazwane zdarzenie profilu, segment lub konkretną wcześniejszą wiadomość. Dla wiadomości wybierz przyjęcie przez SMTP, otwarcie lub kliknięcie. Otwarcia i kliknięcia wymagają włączenia śledzenia w kampanii. Łącz reguły w grupy według numeru. W polu Match wybierz, czy wystarczy spełnić wszystkie reguły jednej grupy, czy trzeba spełnić co najmniej jedną regułę w każdej grupie. Opcja Negate odwraca wynik reguły.

Jeśli warunek wiadomości lub opóźnienia nie jest spełniony, uczestnik pomija krok i przechodzi do Next. Rozgałęzienie sprawdza reguły w chwili dotarcia uczestnika. Aby dać mu czas na reakcję, dodaj Wait Until, wpisz limit w minutach i połącz wyjścia Condition met i Timeout z różnymi celami. Możesz poczekać na kliknięcie w zaproszeniu, po kliknięciu wysłać instrukcję, a po upływie czasu wysłać przypomnienie. W View path zobaczysz, którą drogę wybrał system dla danej osoby.

Jeśli krok czeka na zakup lub konwersję konkretnej wiadomości, może wybrać ścieżkę, gdy otwarcia i kliknięcia są jeszcze w kolejce. Jeśli którakolwiek ścieżka sprawdza otwarcie lub kliknięcie, krok poczeka na przetworzenie reakcji przyjętych do chwili upływu terminu włącznie i wybierze pierwszą pasującą ścieżkę.

Dodaj Time Window przed krokiem, który powinien rozpocząć się w określonych godzinach. Wybierz strefę czasową, godziny otwarcia i zamknięcia oraz dni rozpoczęcia okna. Piątkowe okno od 22:00 do 02:00 obejmuje także początek soboty. W minucie zamknięcia okno jest już zamknięte. Ustaw 00:00 i 24:00, aby objąć całą dobę. Uczestnik, który dotrze poza tymi godzinami, poczeka na otwarcie.

## Multi-Split i Random Cohort

Dodaj Multi-Split do szkicu, aby kierować uczestników według atrybutu profilu, zdarzenia początkowego, przebiegu lub przynależności do segmentu. Dla atrybutu wpisz klucz najwyższego poziomu. W zakładce Paths nazwij każdy wiersz i wybierz porównanie tekstowe, liczbowe lub sprawdzenie istnienia wartości. Przy podziale według przynależności wybierz segment. Ustaw kolejność priorytetów, przeciągając wiersze. Wygrywa pierwszy pasujący wiersz. Wybierz cel All others dla osób, które nie pasują do żadnego wiersza. Na przykład umieść ścieżkę Professional nad ogólniejszą regułą obejmującą każdą osobę z określonym planem.

Dodaj Random Cohort, aby rozdzielić uczestników procentowo między nazwane ścieżki. Wpisz dodatnie liczby całkowite o sumie 100 albo wybierz Distribute evenly. Opcja Keep the same path on re-entry jest domyślnie włączona. Wyłącz ją, aby losować ponownie przy każdym nowym zapisie. W małej grupie liczebności mogą się różnić nawet przy równych udziałach.

Na obu kartach ustaw cel w wierszu lub wybierz jego strzałkę na diagramie i kliknij późniejszą kartę. Puste pole celu kończy ścieżkę. W zakładce Participants otwórz View path, aby zobaczyć nazwę wybranej ścieżki oraz kolejne kroki.

## Ustawienia wysyłki wiadomości

Otwórz kartę wiadomości w szkicu przepływu i wybierz Sending. Send automatically przekazuje wiadomość do usługi wysyłkowej. Queue for review zatrzymuje uczestnika na tym kroku. W Delivery log ustaw filtr Awaiting approval, otwórz wiadomość i sprawdź jej zaplanowaną treść. Approve email przekazuje ją do wysyłki. Skip email pomija ją i wznawia przepływ. Suppress email automatycznie pomija krok i zapisuje przyczynę.

Additional required topic ogranicza tylko tę wiadomość do osób subskrybujących wybrany temat. Pozostaw puste pole, aby stosować zgody kampanii. Jeśli odbiorca nie subskrybuje tematu, pomija wiadomość i przechodzi dalej. Wycofanie ogólnej zgody lub rezygnacja z tematu kampanii kończy udział. Po zatwierdzeniu usługa ponownie sprawdza zgody przed wysyłką.

Aby ograniczyć częstotliwość, wpisz maksymalną liczbę wiadomości na profil i długość ruchomego okresu w godzinach. Na przykład limit 2 w ciągu 24 godzin pomija wiadomość, gdy profil ma już dwie uwzględniane wysyłki we wszystkich kampaniach w ostatnich 24 godzinach. Autoryzowana wysyłka liczy się, gdy trwa, została przyjęta przez SMTP lub jej wynik jest niepotwierdzony. Zero wyłącza sprawdzanie na tym kroku. W Delivery log znajdziesz powód pominięcia, a w Participants następny krok.

## Porównywanie ścieżek z grupą kontrolną

W projektancie przepływu wybierz Add experiment. Nazwij kartę i wpisz zdarzenie profilu oznaczające sukces, na przykład aktywację okresu próbnego. Ustaw okres pomiaru w dniach. Na zakładce Paths nazwij warianty i przypisz im dodatnie całkowite udziały procentowe o sumie 100. Zaznacz dokładnie jeden wiersz jako Holdout. Prowadzi on bezpośrednio do Finish. Każdy pozostały wiersz połącz z pierwszym krokiem jego ścieżki. Możesz porównać jedną wiadomość z instrukcją, cykl dwóch wiadomości warsztatowych i grupę, która nie otrzyma żadnej z nich.

Po zaplanowaniu kampanii otwórz zakładkę Path experiments. Kolumna Profiles liczy każdą osobę raz na eksperyment, od pierwszego dotarcia do karty. Przy ponownym wejściu osoba trafi na tę samą ścieżkę. Converted zlicza osoby z co najmniej jednym pasującym zdarzeniem zarejestrowanym w okresie pomiaru. Osoba z grupy kontrolnej może osiągnąć cel po dotarciu do Finish. Pending pokazuje liczbę osób, które wciąż mogą osiągnąć cel. Odśwież kampanię, aby zobaczyć nowe zdarzenia.

Conversion % to odsetek przydzielonych profili, które osiągnęły cel. Kolumna porównania podaje różnicę względem grupy kontrolnej w punktach procentowych. Na przykład 37,5% wobec 25% daje +12,5 punktu. Kreska oznacza brak podstaw do porównania lub wiersz grupy kontrolnej. Wyniki mogą się zmienić, dopóki trwa obserwacja. Aby sprawdzić inne ustawienia, zduplikuj kampanię i edytuj nowy eksperyment.

## Wybór zwycięskiej ścieżki

Otwórz zaplanowaną kampanię i przejdź do zakładki Path experiments. Porównaj współczynniki konwersji oraz liczbę osób, które wciąż mają czas na osiągnięcie celu. Kliknij Choose winner w wierszu wybranej ścieżki. Możesz też wybrać grupę kontrolną, aby kierować nowych uczestników od razu do Finish. Potwierdź wybór. W edytorze scenariusza przy zwycięskiej ścieżce pojawi się oznaczenie Winner.

Każdy, kto po potwierdzeniu po raz pierwszy dotrze do tego eksperymentu, trafi na zwycięską ścieżkę. Dotyczy to również osób, które wcześniej weszły do kampanii i czekają na poprzednim etapie. Przy ponownym udziale w eksperymencie uczestnik zachowuje pierwotną ścieżkę. Kolumna Rollout zlicza osobno nowe profile. Konwersje w pierwotnych grupach są nadal rejestrowane do końca indywidualnego okresu pomiaru.

Decyzja jest ostateczna dla danego eksperymentu. Aby sprawdzić inny podział, utwórz i opublikuj kopię kampanii.

## Ustawianie atrybutów przebiegu

W edytorze scenariusza wybierz Set Journey Attributes. W zakładce Attributes dodaj wiersz dla każdego klucza. Aby wpisać tekst, wybierz Fixed text i podaj wartość. Aby skopiować istniejącą wartość, wybierz Profile attribute, Trigger event attribute lub Journey attribute i podaj klucz źródłowy. W zakładce Conditions możesz określić warunki wykonania kroku.

Na przykład połącz wyjście Wait Until odpowiadające kliknięciu w zaproszenie z kartą przypisującą atrybutowi `interest` wartość `workshop`. W następnym rozgałęzieniu Multi-Split wybierz Journey attribute i porównaj `interest` z wartością `workshop`. Osoba, która kliknie zaproszenie, może otrzymać szczegóły warsztatu, a ścieżka po upływie czasu oczekiwania może prowadzić do wysyłki poradnika.

Każdy przebieg przechowuje własne wartości. Wszystkie wiersze odczytują stan z chwili wejścia do karty. Jeśli klucz źródłowy nie istnieje lub ma wartość null, dotychczasowa wartość docelowa zostaje zachowana. W zakładce Participants wybierz View path, aby sprawdzić wynik kroku i bieżące atrybuty przebiegu.

## Rejestrowanie zdarzenia profilu

W edytorze scenariusza dodaj kartę Send Event i wpisz nazwę zdarzenia. Pozostaw pole Record on puste, aby zapisać zdarzenie dla bieżącego uczestnika, lub wybierz istniejący profil. W zakładce Event properties dodaj wiersze z tekstem lub wartościami z profilu uczestnika, zdarzenia początkowego albo przebiegu. Brak klucza źródłowego lub wartość null powoduje pominięcie właściwości. Wybierz JSON object, aby podać stałe dane strukturalne. Zdarzenie może mieć pusty zestaw właściwości.

Kliknij Preview event, aby sprawdzić profil docelowy i właściwości. Wybierz przykładowy przebieg, aby podstawić jego dane. Podgląd jedynie wyświetla zdarzenie. W zakładce Conditions możesz określić warunki rejestracji.

Na przykład zarejestruj zdarzenie `workshop_requested` z właściwością interest i użyj jego nazwy jako wyzwalacza kolejnej kampanii. Przed wysłaniem wiadomości kampania może sprawdzić zainteresowanie zapisane w zdarzeniu początkowym. Zdarzenie może też zakończyć oczekiwanie w kroku Wait Until lub zostać zaliczone jako osiągnięcie celu eksperymentu. W Participants → View path widać wynik kroku — Event recorded lub Skipped. Zdarzenie i jego właściwości są dostępne w zakładce Events profilu docelowego.

## Automatyczny wybór zwycięzcy

Na karcie Path experiment w wersji roboczej kampanii ustaw Winner selection na Automatic. Wybierz czas zamknięcia naboru i podaj minimalną liczbę profili na każdej ścieżce. Domyślnie obowiązuje wybór ręczny. Czas zamknięcia dotyczy pierwszego dotarcia do tej karty. Osoba, która dołączyła do kampanii wcześniej, ale po raz pierwszy dotarła do eksperymentu w chwili zamknięcia lub później, pozostaje poza próbą.

Odoo czeka na zakończenie okresu pomiaru ostatniej osoby w próbie. W tym czasie nowe osoby trafiają na ścieżki według początkowych udziałów. Włącz kolumnę After close, aby zobaczyć liczbę takich osób. Gdy porównanie wskaże zwycięzcę, nowi uczestnicy trafiają na zwycięską ścieżkę. Dotychczasowi uczestnicy zachowują przydział, również ci, którzy dotarli po zamknięciu naboru. Wygrana grupy kontrolnej kieruje nowe osoby do Finish.

W zakładce Path experiments wybierz Decision details, aby sprawdzić cel, minimum, czas zamknięcia i zapisane wyniki. Przewaga lidera musi przekroczyć wskazany próg względem każdej pozostałej ścieżki. Jeśli któraś grupa jest za mała lub porównanie nie jest rozstrzygające, pojawia się status No winner determined. Początkowe udziały nadal obowiązują. Marketer może wówczas sam wybrać ścieżkę przyciskiem Choose winner. Zapis automatycznej decyzji pozostaje dostępny.

## Oczekiwanie na kilka wyników

W roboczym schemacie dodaj Wait Until, wybierz Ordered paths i ustaw czas oczekiwania w minutach. Na karcie Wait paths dodaj nazwaną ścieżkę, wybierz cel i dodaj co najmniej jeden warunek. Grupy reguł działają tak samo jak w rozgałęzieniach. Pusty cel kończy ścieżkę uczestnika. Osobno wybierz cel po upływie czasu.

Przeciągnij ścieżki, aby ustalić ich priorytet. Przy każdym sprawdzeniu wygrywa pierwsza pasująca ścieżka. Dla zaproszenia na webinar umieść rejestrację nad prośbą o program. Rejestracja zakończy wtedy ścieżkę uczestnika także po spełnieniu obu warunków. Po upływie czasu skieruj uczestnika do przypomnienia. W Participants → View path zobaczysz nazwę wybranej ścieżki lub wpis Timed out.

## Oczekiwanie na czas ze zdarzenia wyzwalającego

W kampanii wyzwalanej zdarzeniem otwórz Wait Until → Ordered paths. Dodaj ścieżkę, wybierz Trigger event time i wpisz nazwę pola czasu na najwyższym poziomie, na przykład `starts_at`. Wybierz At event time, Before lub After. Dla Before i After podaj dodatnią liczbę minut. Wybierz cel i ustaw priorytet ścieżki względem anulowania oraz pozostałych warunków.

Aby wysłać przypomnienie godzinę przed webinarem, wybierz Before i wpisz 60 minut. Podaj czas ze strefą czasową, na przykład `2026-12-07T18:00:00+02:00`. Jeżeli wyliczony termin już minął w chwili wejścia, ścieżka jest dostępna od razu. Gdy pole jest puste lub nieprawidłowe, pozostałe ścieżki są nadal dostępne. Jeżeli żadna nie pasuje przed końcem oczekiwania ani w chwili jego zakończenia, uczestnik przechodzi do celu wybranego dla limitu czasu.

Linki śledzące i piksele otwarć prowadzą do usługi pocztowej. Dane pojawiają się w Odoo po wysłaniu kolejnej partii. Gdy w kolejce nagromadzą się zdarzenia, raporty mogą mieć opóźnienie. Czas pierwszego i ostatniego żądania odpowiada chwili jego odebrania.

Odnośnik Email preferences otwiera publiczną usługę pocztową. Zaznacz lub odznacz Receive email, wybierz tematy i zapisz. Potwierdzenie oznacza, że ustawienia zostały zapisane. Jeśli formularz zgłosi konflikt, sprawdź aktualne ustawienia i zapisz ponownie. W dużej kampanii lista uczestników zapełnia się partiami na podstawie grupy ustalonej przy publikacji.

## Oczekiwanie od wejścia do kroku

W kroku Wait Until wybierz Ordered paths, dodaj ścieżkę i zaznacz Elapsed time. Podaj liczbę minut od wejścia do kroku, maksymalnie równą limitowi czasu. Aby wysłać przypomnienie po dobie, wpisz 1440. Umieść warunek kliknięcia w zaproszeniu nad przypomnieniem, jeśli zarejestrowane kliknięcie ma mieć pierwszeństwo, gdy obie ścieżki spełniają warunki podczas tego samego sprawdzenia. Po ponownym uruchomieniu obowiązuje pierwotny termin.

## Zmiana składu segmentu ręcznego

W edytorze wybierz Manual Segment Update. Wskaż segment ręczny i wybierz Add participant lub Remove participant. W zakładce Conditions możesz ograniczyć wykonanie kroku. Kolejny krok od razu uwzględnia zmianę. W Participants → View path sprawdzisz, czy uczestnika włączono do segmentu, wyłączono z niego lub pominięto krok. Zmiana członkostwa zachowuje zgodę na e-mail i wybór tematów.

## Filtrowanie zdarzenia rozpoczynającego kampanię

W sekcji Schedule wybierz Profile event i podaj nazwę zdarzenia. W zakładce Entry filter dodaj reguły dotyczące właściwości najwyższego poziomu tego zdarzenia. Na przykład wpisz plan, wybierz Equals i podaj pro. Pusty filtr akceptuje każde zdarzenie o podanej nazwie.

Contains wyszukuje fragment tekstu z uwzględnieniem wielkości liter, Exists sprawdza obecność wartości innej niż null, a Negate odwraca wynik reguły. Nadaj powiązanym regułom ten sam numer grupy i wybierz sposób łączenia grup w polu Match. Pierwsze pasujące zdarzenie włącza do kampanii profil spełniający warunki. Wcześniejsze zdarzenia niespełniające filtra pozostają w historii profilu. Aby zmienić reguły zaplanowanej kampanii, utwórz jej kopię.

## Tworzenie i aktualizacja profilu w scenariuszu

W edytorze dodaj Create or Update Person. Wybierz bieżącego uczestnika, stały identyfikator zewnętrzny lub pole najwyższego poziomu zdarzenia początkowego zawierające ten identyfikator. Przy identyfikatorze zewnętrznym określ, co zrobić, gdy profil nie istnieje. Aby go utworzyć, podaj pojedynczy adres e-mail lub pole zdarzenia z tym adresem. Nowy profil otrzyma identyfikator zewnętrzny jako początkową nazwę i będzie miał wyłączoną zgodę na e-mail. Adres do utworzenia profilu dotyczy tylko nowych profili.

Na karcie Profile attributes dodaj wiersz dla każdego klucza. Wpisz stały tekst lub skopiuj wartość ze zdarzenia początkowego, z dotychczasowych atrybutów uczestnika albo ze scenariusza. Brak wartości źródłowej lub wartość null zachowuje dotychczasową wartość klucza. Zaznacz Remove, aby usunąć klucz. Zakładka Conditions określa warunki wykonania kroku. W View path sprawdzisz, czy profil utworzono, zaktualizowano, pozostawiono bez zmian lub pominięto z powodu braku danych.

Aby uruchomić drugą kampanię po zmianie planu, utwórz segment dynamiczny. Wpisz plan w polu Profile attribute i pro w Equals text, a w drugiej kampanii wybierz Enter segment. Atrybuty profilu sprawdzisz na karcie Attributes. Członkostwo nadal wymaga zgody na e-mail.

## Śledzenie kampanii lub kontaktu

Otwórz sekcję Schedule kampanii lub Identity kontaktu. Wybierz 30 min, aby rozpocząć śledzenie na pół godziny. Formularz pokaże godzinę zakończenia w Twojej strefie czasowej, a po upływie tego czasu stan Off. Ponowne kliknięcie 30 min rozpoczyna nowe pół godziny. Continuous włącza śledzenie na stałe, a Stop kończy je dla tego rekordu. Śledzenie kampanii obejmuje jej uczestników także po publikacji. Śledzenie kontaktu działa we wszystkich jego kampaniach. Domyślnie obie opcje są wyłączone. Jeśli obie mają zastosowanie, zapis trwa, dopóki przynajmniej jedna z nich jest aktywna.

W Participants → View path znajdziesz historię uczestnika. Aby zbadać szczegóły, podaj administratorowi identyfikator rekordu z adresu Odoo i przybliżony czas. W dziennikach widać sprawdzone warunki, wybraną ścieżkę, następny krok, oczekiwanie i wynik wysyłki.

## Karta kontaktu w People

Overview zbiera dane identyfikacyjne, preferencje e-mail, ustawienia śledzenia, atrybuty, segmenty, ostatnią aktywność i wysyłki. W Attributes wybierz Edit attribute, aby ustawić tekst, zapisać wartość JSON lub usunąć własny klucz. Recent attribute changes pokazuje poprzednią i nową wartość każdego zmienionego klucza, również po aktualizacji z procesu. Not set oznacza brak klucza. Tekst w cudzysłowie, pusty ciąg, zero, false i JSON null są rozróżniane. W Segments można edytować członkostwo ręczne i sprawdzać pasujące segmenty dynamiczne. Kolumna Changed by pokazuje konto Odoo przy bezpośredniej edycji. Dla Create or Update Person i Batch Update widać w niej kampanię oraz numer i nazwę kroku, który zmienił ten kontakt. Kliknij nazwę kampanii, aby ją otworzyć.

Sent pokazuje wysyłki przyjęte, nieudane i niepotwierdzone. Filtruj według statusu i daty utworzenia lub kliknij temat, aby zobaczyć szczegóły. Activity łączy zdarzenia, zmiany atrybutów i zgody, kroki procesu, wyniki wysyłek i reakcje na wiadomości. Użyj filtrów typu i daty. Kliknij powiązany wpis, aby otworzyć szczegóły. Journeys pokazuje udziały w kampaniach i ich stan. View path otwiera decyzje na ścieżce uczestnika.

## Uruchamianie Batch Update

Dodaj Batch Update w edytorze procesu i wybierz segment docelowy. Każdy uczestnik, który dotrze do karty, uruchomi jedną operację dla tego segmentu. Aby zaktualizować segment jeden raz, przeprowadź przez kartę jednego uczestnika. Wybierz Update profile attributes, aby ustawić lub usunąć klucze, albo Record an event, aby zapisać dla każdego kontaktu nazwane zdarzenie z opcjonalnymi właściwościami. Źródło typu Profile attribute odczytuje dane kontaktu docelowego. Dane wyzwalacza i procesu pochodzą od uczestnika inicjującego operację.

Na początku przetwarzania usługa utrwala listę kontaktów. Pomija usunięte profile i osoby, które w międzyczasie wycofały zgodę na e-mail. Po ostatniej partii uczestnik przechodzi dalej. View path pokazuje liczbę zmienionych i wybranych profili. Profil bez zmian zwiększa tylko liczbę wybranych.

## Sprawdzanie, kto czeka na danym kroku

Otwórz zaplanowaną kampanię i wybierz Workflow designer. Na każdym kroku widać liczbę oczekujących kontaktów. Kliknij liczbę, aby otworzyć listę, a następnie wiersz, aby przejść do karty kontaktu. Przycisk Refresh counts odświeża schemat. Kontakt, którego dwa przebiegi czekają na tym samym kroku, pojawia się na liście raz. Kolumna Waiting journeys podaje liczbę takich przebiegów.

Next check pokazuje najbliższy termin sprawdzenia czasu lub warunku dla danego kontaktu. Dla Wait Until kolumna Condition deadline pokazuje najbliższy termin zakończenia oczekiwania. Kontakt może przejść dalej wcześniej po spełnieniu warunku. Uczestnik pozostaje na kroku także podczas oczekiwania na zatwierdzenie lub wysłanie wiadomości, weryfikację wyniku dostarczenia albo zakończenie aktualizacji zbiorczej.

Gdy wielu kontaktom jednocześnie upływa czas oczekiwania w kroku Wait Until, usługa może przetworzyć w jednej transakcji do 256 kolejnych oczekiwań, których termin już upłynął. Wybrana gałąź pojawia się w historii uczestnika po zatwierdzeniu partii. Zdarzenie odebrane przez usługę dokładnie w chwili upływu terminu może spełnić warunek, nawet jeśli Odoo zapisze je później.

## Sprawdzanie, kto przeszedł daną ścieżką

Na opublikowanym schemacie każde wyjście z kroku Branch i Multi-Split pokazuje liczbę różnych kontaktów, które przeszły daną ścieżką. Kliknij Yes, No, nazwę ścieżki lub All others, aby otworzyć listę. Możesz także otworzyć pustą listę. Wiersz kontaktu pokazuje liczbę przejść oraz czas pierwszego i ostatniego przejścia. Kliknij wiersz, aby otworzyć kartę kontaktu. Przycisk Refresh counts odświeża schemat.

Kontakt, który podczas dwóch przebiegów wybrał to samo wyjście, jest liczony na schemacie raz, a na liście ma dwa przejścia. Jeśli przeszedł różnymi ścieżkami, pojawia się na liście każdej z nich. Licznik uwzględnia zakończone przebiegi.

Na karcie Wait Until kliknij Condition met, nazwę ścieżki lub Timeout, aby zobaczyć, kto opuścił krok tym wyjściem. Licznik waiting pokazuje kontakty, które nadal czekają. Przejście jest liczone, gdy proces zapisze wybrane wyjście. Jeśli jednocześnie pasuje kilka uporządkowanych ścieżek, przejście przypada pierwszej pasującej ścieżce.

Na kartach Random Cohort i Path experiment kliknij licznik passed przy ścieżce, aby zobaczyć kontakty, które nią przeszły. Możesz również otworzyć grupę kontrolną. Kolumna Passages pokazuje powtórne przejścia tą samą ścieżką. Jeśli przy ponownym wejściu kontakt trafi na inną ścieżkę kohorty, pojawi się na obu listach. Zwycięska ścieżka uwzględnia również nowe kontakty, które trafiły na nią po wyborze zwycięzcy. W zakładce Path experiments sprawdzisz pierwotną próbę, wyniki konwersji i liczbę nowych kontaktów po wyborze zwycięzcy.

Procent obok licznika passed odnosi się do wszystkich różnych kontaktów, które przeszły przez dowolne wyjście danego kroku. Najedź na wyjście, aby zobaczyć obie liczby. Na przykład 3 z 5 kontaktów to 60%. Suma procentów może przekroczyć 100%, jeśli przy ponownym wejściu kontakt wybrał inną ścieżkę. Dopóki nikt nie opuści kroku, schemat pokazuje kreskę. Po pierwszym przejściu niewykorzystane wyjście pokazuje 0%. Procent przy nazwie ścieżki kohorty oznacza skonfigurowany udział.

## Statystyki schematu

Opublikowany schemat pokazuje ostatnie zapisane statystyki i czas ich obliczenia. Podczas oglądania schematu usługa odświeża dane kampanii mniej więcej raz na minutę. Przycisk Refresh counts wczytuje ostatnie podsumowanie. Do pierwszego obliczenia widać kreski. Kliknięcie licznika otwiera aktualną listę kontaktów, która może już uwzględniać późniejsze zdarzenia.

Karta Email pokazuje liczbę różnych kontaktów, dla których serwer SMTP przyjął wiadomość na tym kroku. Opened i Clicked podają liczbę kontaktów oraz ich udział wśród odbiorców, dla których SMTP przyjął wiadomość. Wielokrotne wysyłki, otwarcia lub kliknięcia jednego kontaktu liczą się raz w każdym wskaźniku. Gdy SMTP nie przyjął jeszcze żadnej wiadomości, zamiast procentu widać kreskę. Tracking off oznacza, że w opublikowanym kroku wyłączono śledzenie danego wskaźnika.

Wskaźniki Skipped, Failed i Unconfirmed pojawiają się na karcie Email, gdy co najmniej jeden kontakt ma dany wynik wysyłki. Kliknij liczbę, aby zobaczyć poszczególne wysyłki na tym kroku, kontakty, czas wyniku i zapisane przyczyny. Kontakt z dwiema pominiętymi wysyłkami liczy się raz, a na liście ma dwa wiersze. Wiadomość bez potwierdzenia mogła dotrzeć do odbiorcy. Pominięcie kroku ze względu na warunek nie tworzy zapisu wysyłki.

## Rozpoczęcie kampanii według daty kontaktu

W sekcji Schedule wybierz Contact attribute date. Podaj nazwę atrybutu najwyższego poziomu profilu zawierającego datę, na przykład 2026-12-11. Wybierz strefę czasową oraz On the date, Before the date lub After the date. Aby wysłać przypomnienie 8 grudnia, wybierz Before the date i wpisz 3 dni kalendarzowe. Zaplanuj kampanię i pozostaw usługę wysyłki uruchomioną.

Domyślną częstotliwością jest Once per contact. Aby wysyłać przypomnienia o kolejnych odnowieniach, przed zaplanowaniem wybierz Once per attribute date. Kontakt z datami odnowienia 11 grudnia i 11 stycznia może wejść po razie dla każdej z nich. Przywrócenie daty 11 grudnia nie powtarza przypomnienia. Na karcie Participants sprawdzisz datę, która spowodowała dane wejście.

## Osobny przebieg dla każdego zdarzenia

Dla wyzwalacza Profile event przed zaplanowaniem wybierz Entry frequency → For each matching event. Dwa opłacone zamówienia z różnymi identyfikatorami zdarzeń mogą rozpocząć dwa równoczesne przebiegi dla tego samego kontaktu. Domyślne ustawienie to Once per contact. Na karcie Participants widać identyfikator zdarzenia rozpoczynającego przebieg. Filtry wejścia dotyczą każdego zdarzenia.

Nadaj osobny identyfikator każdemu zdarzeniu biznesowemu i użyj go ponownie tylko przy ponowieniu tych samych danych. Na przykład w temacie lub widocznym tekście wiadomości wpisz {{event.order_number}}. Przy wysyłce usługa pobiera prostą wartość pola order_number ze zdarzenia rozpoczynającego dany przebieg. Brakujące lub złożone wartości są wyświetlane jako pusty tekst. Podgląd dla profilu nie zawiera zdarzenia wejściowego.

## Rozpoczynanie przebiegu po powrocie kontaktu do segmentu

W kampanii z wyzwalaczem Enter segment przed publikacją wybierz On every segment entry w polu Entry frequency. Osoby należące już do segmentu kwalifikują się w chwili publikacji. Kontakt, który opuści segment i wróci, może rozpocząć kolejny przebieg, nawet jeśli poprzedni jeszcze trwa. Wielokrotne aktualizacje bez opuszczenia segmentu dają jeden przebieg. Domyślne ustawienie to Once per contact.

Na karcie Participants sprawdzisz numer i czas wejścia dla każdego przebiegu. Ta sama osoba może pojawić się dwukrotnie, jeśli w dwóch różnych momentach weszła do segmentu ręcznego lub dynamicznego. Domyślnie po opuszczeniu segmentu rozpoczęty przebieg trwa nadal. Wejście bez wymaganej zgody może pozostawić lukę w numeracji.

Aby zatrzymać przypomnienia po opuszczeniu segmentu, przed publikacją włącz Exit on leaving segment. Jeśli na przykład klient opłaci fakturę podczas oczekiwania i opuści segment zalegających z płatnością, przebieg zakończy się i następna wiadomość zostanie pominięta. Na karcie Participants otwórz View path. Pola Ended at i Exit reason pokazują czas i przyczynę zakończenia. Po powrocie kontakt rozpocznie nowy przebieg tylko w trybie On every segment entry.

Na karcie Participants otwórz View path, aby sprawdzić numer i nazwę kroku, na którym zakończył się przebieg. Na opublikowanym schemacie krok z zarejestrowanymi wyjściami pokazuje licznik Exited here. Kliknij go, aby zobaczyć kontakty, liczbę zakończonych tam przebiegów każdego kontaktu oraz czas ostatniego wyjścia. Kontakt, który dwukrotnie wyszedł na tym samym kroku, jest liczony na karcie raz.

Kliknij Exited here, aby nad listą kontaktów zobaczyć podział Contacts by exit reason. W pozycji All contacts każda osoba jest liczona raz na danym kroku. W obrębie jednej przyczyny osoba również liczy się raz, nawet po kilku wyjściach z tej samej przyczyny. Powracający kontakt może mieć kilka przyczyn, więc suma liczebności grup może przekraczać liczbę osób ogółem. Kolumna Exit reasons pokazuje wszystkie przyczyny wyjścia danej osoby na tym kroku.

Kliknij przyczynę nad listą kontaktów, aby otworzyć przebiegi zakończone z tej przyczyny na wybranym kroku. Lista pokazuje czas przyjęcia do kampanii i czas wyjścia, od najnowszego wyjścia. Kolejne wyjścia jednej osoby pojawiają się w osobnych wierszach. Na przykład dwóm kontaktom mogą odpowiadać trzy przebiegi, jeśli jedna osoba dwukrotnie opuściła segment. Kliknij View path w wierszu, aby zobaczyć historię tego przebiegu.

W kampanii Enter segment z opcją On every segment entry przed publikacją ustaw Minimum re-entry interval. Wartość 7 wymaga siedmiu pełnych dób między kwalifikującymi się wejściami danej osoby do tej kampanii. Domyślna wartość 0 pozwala rozpocząć przebieg przy każdym kwalifikującym się powrocie. Jeśli pierwszy przebieg zaczął się od wejścia w poniedziałek o 10:00 UTC, kolejny powrót kwalifikuje się od następnego poniedziałku o 10:00 UTC. Wcześniejszy powrót jest pomijany i nie przesuwa terminu. Pozostawanie w segmencie po upływie tego czasu nie uruchamia przebiegu. Kontakt musi ponownie opuścić segment i wrócić.

Otwórz People, wybierz kontakt i przejdź do zakładki Activity. Każdy wiersz Repeat entry skipped pokazuje czas powrotu kontaktu, kampanię, jej minimalny odstęp w dniach i najwcześniejszy moment, w którym kolejny powrót może rozpocząć ścieżkę. Obie daty są wyświetlane w Twojej strefie czasowej w Odoo. Kliknij nazwę kampanii, aby ją otworzyć.

W edytorze przepływu otwórz Time Window i wybierz Contact time zone. Ustaw zapasową strefę (Fallback time zone), godziny otwarcia i zamknięcia oraz dni rozpoczęcia. Okno korzysta z atrybutu timezone kontaktu, na przykład America/New_York. Jeśli wartość jest pusta lub niepoprawna, obowiązuje strefa zapasowa. Aby użyć jednego harmonogramu dla wszystkich, wybierz Fixed time zone.

Otwórz kartę Time Window i wybierz Preview for a contact. Wybierz kontakt i ustaw zakładany czas dotarcia do kroku w swojej strefie czasowej Odoo. Domyślnie jest to bieżąca chwila. Wynik pokazuje strefę kontaktu, strefę zastosowaną przez okno oraz to, czy kontakt przejdzie od razu, czy będzie czekać. Czas przejścia jest widoczny w strefie okna z przesunięciem UTC oraz w Twojej strefie Odoo. Przed zaplanowaniem kampanii możesz porównać kontakty lub daty.

W Signup forms utwórz formularz, nadaj mu publiczny tytuł i wprowadzenie oraz dodaj pola tekstowe. Dla każdego pola wybierz etykietę, klucz atrybutu kontaktu (np. company) i wymagalność. Opublikuj formularz i skopiuj link. W kampanii wybierz Confirmed signup form, wskaż formularz i zaplanuj kampanię. Odbiorcami są osoby, które potwierdzą formularz po zaplanowaniu kampanii. Jeśli ustawiono temat, kontakt musi być już na niego zapisany.

Odwiedzający podaje adres email, wypełnia pola i wyraża zgodę na wiadomości. Otwiera link z poczty, sprawdza dane i wybiera Confirm signup. Potwierdzenie tworzy kontakt lub aktualizuje jedyny kontakt z tym adresem, zapisuje zgodę, uzupełnia podane atrybuty i uruchamia odpowiednie kampanie. Puste pole opcjonalne zachowuje poprzednią wartość. Kontakt uczestniczy w danej kampanii formularza jeden raz.

Otwórz Signup forms → Design. Wybierz kolor tła, tekstu i obramowania pól oraz kolor tła i tekstu przycisków. Kliknij próbkę lub wpisz sześciocyfrowy kod szesnastkowy. Podgląd pokazuje aktualny tytuł, pola i przycisk przed zapisaniem zmian. Wpisz nagłówek lub stopkę dla tego formularza. Puste pole dziedziczy tekst usługi. Ten sam wygląd towarzyszy odwiedzającym podczas potwierdzania adresu.

W zakładce Contact fields wpisz etykietę, klucz atrybutu (np. campaign_source) oraz utm_campaign w kolumnie Hidden URL parameter. Pozostaw Required wyłączone. Skopiuj Example tagged link i zastąp example nazwą kampanii. Na przykład ?utm_campaign=spring zapisuje spring w campaign_source po potwierdzeniu adresu email. Odwiedzający z każdej kampanii widzą ten sam formularz. Zwykły link zachowuje poprzednią wartość. Atrybutu możesz użyć w segmencie lub warunku procesu. Każdy może zmienić parametr w adresie, więc używaj go tylko do oznaczenia źródła.

W kampanii uruchamianej potwierdzeniem zapisu wybierz Signup source at entry w warunku Branch lub w polu Split by kroku Multi-Split. Wpisz przypisany klucz atrybutu kontaktu (np. campaign_source dla parametru utm_campaign). Reguła używa wartości podanej przy tym zapisie, nawet po zmianie danych kontaktu. Zwykły link nie przekazuje znaczników. W People → Journeys zobaczysz nazwę formularza i znaczniki wejścia dla każdej kampanii. Wybierz View path, aby zobaczyć link odtworzony z zapisanych znaczników. Starsze przebiegi nie mają zapisanego źródła.

Otwórz formularz w Signup forms i wybierz Source statistics, aby porównać źródła rejestracji. Submitted zlicza przyjęte zgłoszenia. Email confirmed zlicza zgłoszenia z potwierdzonym adresem. Entered a campaign zlicza potwierdzenia, które rozpoczęły co najmniej jeden nowy przebieg kampanii. Jedno potwierdzenie uruchamiające dwie kampanie liczy się raz. Linki z tymi samymi przypisanymi znacznikami trafiają do jednego wiersza, a linki bez znaczników do wiersza Untagged. Ponowienie tego samego zgłoszenia w ramach aktywnego żądania, ponowne otwarcie potwierdzenia i późniejsze zmiany atrybutów kontaktu zachowują wyniki.

Na karcie Source statistics procent obok Email confirmed to liczba potwierdzeń podzielona przez liczbę zgłoszeń z danego źródła. Procent obok Entered a campaign to liczba rejestracji, które uruchomiły co najmniej jedną kampanię, podzielona przez liczbę potwierdzeń. Trzy zgłoszenia, dwa potwierdzenia i jedno wejście dają 66,7% i 50%. Kreska oznacza, że na poprzednim etapie nie ma jeszcze żadnej rejestracji. Zmierzone zero jest wyświetlane jako 0%.

## Kopiowanie części schematu

Otwórz Workflow designer kampanii źródłowej, wybierz Copy steps i kliknij tytuły kart, które chcesz skopiować. Ponowne kliknięcie usuwa zaznaczenie. Wybierz Copy to draft, wskaż inny szkic i sprawdź połączenia przed zatwierdzeniem. Otworzy się schemat docelowy z krokami dodanymi na końcu w pierwotnej kolejności. Przejścia wewnętrzne, nazwane ścieżki i odwołania do zaznaczonych wiadomości prowadzą do kopii. Przejście do pominiętego kroku kończy się w Finish. Jeśli reguła odwoływała się do pominiętej wiadomości, wskaż inną przed publikacją. Sprawdź drogę do pierwszego dodanego kroku, szczególnie gdy szkic ma już jawne przejście do Finish.

## Rozgałęzienie lub oczekiwanie na wynik wysyłki

W warunku Branch lub na ścieżce Wait Until wybierz Specific email i wskaż wcześniejszą wiadomość z tego przebiegu kampanii. Skipped oznacza zapisane pominięcie wysyłki, na przykład z powodu braku subskrypcji tematu kroku. Failed oznacza jednoznaczną odmowę SMTP. Unconfirmed oznacza, że usługa nie wie, czy serwer przyjął wiadomość. Brak rekordu dostawy nie spełnia tych warunków. Wszystkie trzy działają przy wyłączonym śledzeniu otwarć i kliknięć. SMTP accepted oznacza przyjęcie przez serwer, a Opened i Clicked dotyczą zarejestrowanej aktywności.

Po pominięciu zaproszenia można na przykład wysłać inną wiadomość, a pozostałe osoby skierować do zwykłego przypomnienia. Wait Until sprawdza ten sam wynik i wybiera ścieżkę przekroczenia czasu, jeśli do terminu żaden warunek nie zostanie spełniony. Nadal obowiązują zgoda na wysyłkę i reguły wyjścia z kampanii.

## Wyszukiwanie powiązanych rekordów Odoo

W Workflow designer wybierz Query Objects. Źródło Profile events wyszukuje zdarzenia uczestnika, opcjonalnie według dokładnej nazwy. Linked Odoo contact odczytuje partnera powiązanego z profilem. Gdy aplikacja Sales jest zainstalowana, Sales orders wyszukuje zamówienia tego partnera. Można wybrać potwierdzone zamówienia, oferty lub wszystkie statusy. Profil bez powiązanego partnera nie zwróci kontaktu ani zamówień.

Na karcie Query result wybierz jedno pole z pierwszego rekordu lub listę do 50 rekordów z wybranymi polami. Ustaw kolejność od najnowszych, od najstarszych lub powtarzalną próbę ze 100 najnowszych dopasowań. Podaj nazwę docelowego atrybutu przebiegu. Preview for a contact pokazuje znalezione wiersze i JSON, który krok zapisałby dla tego kontaktu przy Twoich uprawnieniach. Na karcie Conditions ustawiasz warunki wykonania kroku.

Na przykład wybierz Sales orders, Confirmed orders, Newest first i Total amount. Zapisz pojedynczą wartość jako last_order_total. Następny Branch może sprawdzić istnienie tego atrybutu przebiegu. Brak widocznych dopasowań zastępuje wcześniejszą pojedynczą wartość przez null, a wcześniejszą listę przez pustą listę. Do rozgałęzienia według istnienia użyj trybu pojedynczej wartości. Pominięcie kroku ze względu na Conditions zachowuje poprzednią wartość. View path pokazuje, czy zapytanie znalazło rekordy.

## Rozgałęzianie według kwoty zamówienia

W Query Objects zapisz kwotę pierwszego pasującego potwierdzonego zamówienia jako last_order_total. W Branch wybierz Journey attribute, wpisz last_order_total, wybierz Greater than or equal to i podaj 100. Kwota 100 prowadzi do Yes. Kwota 99,99 lub brak zamówienia prowadzi do No.

Aby utworzyć kilka przedziałów, wybierz ten sam atrybut przebiegu w Multi-Split. W regule Between (inclusive) ustaw Value na 100, a Upper bound na 150. Obie granice należą do przedziału. Dodaj Greater than 200 jako drugą ścieżkę. Kwota 150,01 nie spełnia żadnego warunku i trafia do All others. Jeśli przedziały się pokrywają, wygrywa pierwszy pasujący wiersz.

Dostępne są również porównania mniejsze niż, mniejsze lub równe, większe niż oraz równość liczbowa. Numerically equal to traktuje 100 i 100,00 jako równe. Część dziesiętną oddziel kropką lub przecinkiem. Pomiń symbol waluty i separatory tysięcy. Porównuj kwoty w tej samej walucie. Brak wartości, wartość logiczna lub nieliczbowa nie spełnia warunku liczbowego. Negate odwraca wynik.

## Atrybuty przebiegu w wiadomości

W Query Objects zapisz kwotę wybranego zamówienia jako last_order_total i umieść krok Email za zapytaniem. W Email templates wpisz temat, na przykład „Kwota zamówienia: `{{journey.last_order_total}}`”. Użyj tego samego znacznika w widocznej treści wiadomości lub we współdzielonym bloku szablonu. Dla zamówienia na 125.75 obydwa miejsca pokażą 125.75.

Zamiast last_order_total podaj klucz najwyższego poziomu złożony z liter A–Z lub a–z, cyfr, podkreśleń lub łączników. Wiadomość korzysta z atrybutów bieżącego przebiegu wraz ze zmianami z poprzednich kroków. Zero i false są wyświetlane. Brak wartości, null, lista lub obiekt dają pusty tekst.

Otwórz Preview, wybierz kontakt w polu Preview profile, a następnie jego przebieg w polu Sample journey. Lista pokazuje kampanię, identyfikator wejścia (jeśli jest dostępny) i numer przebiegu. Po zmianie przebiegu temat, treść wiadomości i wspólne bloki od razu pokazują aktualne atrybuty przebiegu i dane zdarzenia początkowego. Puste pole Sample journey pozostawia widoczne znaczniki przebiegu i zdarzenia. Aby odebrać kopię w Mailpit, wybierz subskrybujący kontakt testowy z adresem w domenie example.test i kliknij Send to Mailpit. Wiadomość wykorzysta wartości wybranego przebiegu z chwili wysyłania.

## Formatowanie kwoty zamówienia z walutą

W Query Objects wybierz Sales orders, jedno pole z pierwszego rekordu oraz Total amount. Jako atrybut przebiegu wpisz last_order_total i zaznacz Save order currency with the total. Krok zapisze kwotę liczbową oraz trzyliterowy kod waluty tego samego zamówienia. Kwoty nadal można porównywać w Branch i Multi-Split.

W temacie, treści wiadomości lub wspólnym bloku wpisz `{{journey.last_order_total|money}}`. Dla kontaktu z atrybutem locale równym ru_RU kwota 1234.5 EUR wyświetli się jako 1 234,50 €, a zero jenów jako 0 ¥. Domyślne ustawienie to en_US. Wybierz przebieg w Preview, aby zobaczyć wynik.

Jeśli znasz walutę wcześniejszego przebiegu, podaj jej kod, na przykład `{{journey.last_order_total|money:EUR}}`. Kwota wyświetli się w EUR bez przeliczania kursu. Dla zdarzeń i wejść przez API przesyłaj kwotę razem z walutą, na przykład last_order_total i last_order_total_currency. Jeśli brakuje kwoty lub waluty albo kod waluty jest nieznany, w wiadomości pojawi się pusty tekst.

## Wysyłanie potwierdzenia zamówienia z pozycjami

W Query Objects wybierz Sales orders, jedno pole z pierwszego rekordu oraz Total amount. Nazwij atrybut przebiegu last_order_total i zaznacz Save order items for email. Krok zapisze pozycje, walutę i liczbową kwotę całkowitą z tego samego zamówienia wybranego przez zapytanie.

Na karcie Message wstaw `{{journey.last_order_total_lines|order_lines}}` w osobnym akapicie. Poniżej umieść `{{journey.last_order_total|money}}`, aby pokazać kwotę zamówienia. Jeśli atrybut przebiegu ma inną nazwę, zastąp last_order_total w obu znacznikach. W Preview wybierz kontakt i jego przebieg, aby zobaczyć potwierdzenie.

Tabela pokazuje opis pozycji zamówienia, zamówioną ilość, cenę jednostkową i wartość pozycji po rabatach i z podatkami, w walucie zamówienia. Pozycje bezpłatne mają wartość zero. Sekcje, uwagi i zaliczki są pomijane. Tabela uwzględnia ustawienia sekcji raportu Sales dotyczące ukrywania pozycji i cen. Jeśli przebieg nie zawiera zapisanych pozycji, tabela się nie pojawi. Późniejsze zmiany zamówienia nie zmienią zapisanych pozycji.

## Dopasowanie zamówienia do zdarzenia zakupu

W kampanii uruchamianej zdarzeniem otwórz Query Objects → Sales orders i w polu Order number from event wpisz nazwę właściwości zdarzenia. Na przykład wpisz `order_number`, jeśli zdarzenie zakupu zawiera `{"order_number":"SO-A"}`. Dla potwierdzeń pozostaw filtr Confirmed orders. Wybierz Total amount i zaznacz Save order items for email, aby wstawić do wiadomości kwotę, walutę i pozycje tego zamówienia. Aby kontakt otrzymywał potwierdzenie każdego zakupu, włącz ponowne wejście dla każdego odrębnego pasującego zdarzenia.

Zapytanie pobiera numer ze zdarzenia rozpoczynającego dany przebieg. W firmie publikującej musi istnieć dokładnie jedno zamówienie powiązanego kontrahenta o tym numerze i wybranym statusie. Wielkość liter ma znaczenie. Jeśli brakuje numeru, numer jest nieznany lub niejednoznaczny, wynik jest pusty. Aby wysłać potwierdzenie tylko po znalezieniu zamówienia, dodaj w kroku Email warunek Exists dla liczbowego atrybutu kwoty zamówienia. Puste pole Order number from event zachowuje dotychczasową kolejność rekordów.

W Preview for a contact wybierz profil i przykładowe zdarzenie zakupu. Szukaj według nazwy zdarzenia lub identyfikatora zewnętrznego. Zdarzenia o tej samej nazwie rozróżnisz po identyfikatorach zewnętrznych. Wybierz inny zakup, aby sprawdzić pasujące zamówienie i wartości, które zapisze krok.

## Wysyłanie potwierdzenia zależnie od wyniku wyszukiwania zamówienia

W szkicu otwórz Query Objects i w sekcji Transitions włącz Rozgałęzienie według wyniku zapytania. Dla zamówień Sales połącz wyjście Znaleziono zamówienie z Email, a Nie znaleziono zamówienia z Finish lub z innym krokiem. Cele można też wybrać w formularzu kroku. Puste pole oznacza Finish. Dla zapytań dotyczących zdarzeń i kontaktów wyjścia noszą nazwy Znaleziono rekordy i Nie znaleziono rekordów.

Zamówienie o zerowej wartości trafia do ścieżki Znaleziono zamówienie. Brak dopasowania, w tym nieznany lub niejednoznaczny numer ze zdarzenia, prowadzi do ścieżki Nie znaleziono zamówienia. Jeśli warunki kroku pomijają zapytanie z rozgałęzieniem, przebieg kończy się na tym kroku. Błąd uprawnień kończy przebieg z podaniem przyczyny. Żaden z tych przypadków nie zwiększa liczników wyników. Istniejące zapytania liniowe zachowują kolejny krok do chwili włączenia rozgałęzienia w szkicu.

Po publikacji każde wyjście pokazuje liczbę różnych kontaktów i ich udział wśród kontaktów, które przeszły przez dowolną ścieżkę wynikową tego kroku. Podczas korzystania ze schematu usługa odświeża zestawienie co minutę. Kliknij licznik, aby zobaczyć kontakty i liczbę przejść każdego z nich. Przy kolejnych zakupach jeden klient może trafić na obie ścieżki, więc suma udziałów może przekroczyć 100%.

### Wybór godziny wysyłki na podstawie kliknięć kontaktu

Otwórz automatyczny krok Email, na karcie **Wysyłka** włącz **Użyj zalecanej godziny wysyłki** i ustaw zapasową godzinę lokalną od 0 do 23 (domyślnie 9). Wybierz **Podgląd czasu wysyłki**, kontakt i czas dotarcia do kroku. Podgląd pokazuje lokalny czas wysyłki, strefę czasową, liczbę wiadomości z kliknięciem oraz podstawę wyboru godziny.

Po kliknięciu przez kontakt linków w trzech różnych wiadomościach preferowaną godziną staje się lokalna godzina, o której kontakt klikał najczęściej. Każda wiadomość wnosi jedno pierwsze kliknięcie. Obliczenie obejmuje maksymalnie 32 ostatnio kliknięte wiadomości. W razie remisu decyduje najnowsze pierwsze kliknięcie. Strefa czasowa pochodzi z atrybutu timezone kontaktu, a zapasową strefą jest UTC.

Kontakt, który dotrze do kroku w wybranej godzinie, może otrzymać wiadomość od razu. W pozostałych przypadkach wysyłka czeka na tę godzinę. Jeśli kontakt przeszedł bezpośrednio przez Time Window, a okno jest zamknięte w chwili planowanej wysyłki, wiadomość czeka na kolejne otwarcie. W podglądzie wybierz poprzedzające okno dla sprawdzanej ścieżki lub wyczyść je dla ścieżki omijającej okno. Dziennik dostaw pokazuje termin i dane użyte do jego ustalenia w chwili dotarcia kontaktu do kroku.

## Kierowanie kontaktu według klikniętego odnośnika

W Branch → Conditions lub na ścieżce warunkowej Wait Until wybierz **Specific email**, wcześniejszy krok Email i **Clicked**. W polu **Kliknięty odnośnik** wybierz adres z wiadomości lub pozostaw **Dowolny śledzony odnośnik**. Lista obejmuje śledzone odnośniki ze wspólnych bloków i obu szablonów A/B. Liczy się cały adres wraz z parametrami zapytania. Po usunięciu odnośnika z szablonów wybierz nowy przed publikacją.

Branch sprawdza zarejestrowane kliknięcia, kiedy kontakt dociera do kroku. Wybierz Wait Until, aby dać kontaktowi czas na reakcję. Możesz przypisać osobne ścieżki do instrukcji i akcesoriów, a po upływie limitu wysłać przypomnienie. Kliknięcie musi dotyczyć wybranej wiadomości w bieżącym przebiegu. Jeśli przy sprawdzaniu pasują obie ścieżki, decyduje ich kolejność.

## Wyszukiwanie rekomendacji w kolekcji

W menu **Kolekcje** utwórz katalog i dodaj pozycje z nazwą, kategorią, opisem i adresem URL. Przeciągnij je w kolejności rekomendacji. Dodaj do workflow **Zapytanie do kolekcji** i wybierz katalog. Możesz pobrać wszystkie pozycje albo filtrować według dokładnej kategorii podanej jako tekst, atrybut kontaktu lub właściwość zdarzenia wyzwalającego dany przebieg.

Na karcie **Wynik zapytania** wybierz jedno pole pierwszej pasującej pozycji lub listę do 50 pozycji. Nadaj wynikowi klucz atrybutu. **Podgląd kolekcji** pokazuje dopasowane wiersze i wartości dla kontaktu testowego. Gdy kategoria pochodzi ze zdarzenia, wybierz przykładowe zdarzenie tego kontaktu. Krok zapisuje wynik w kontakcie i w bieżącym przebiegu. Późniejsze zmiany katalogu wpływają na przyszłe zapytania.

Przykładowo zapisz listę pod kluczem **accessories** i wpisz `{{journey.accessories_names}}` w temacie lub treści wiadomości. Dwie pasujące pozycje wyświetlą się jako „Travel tripod, Spare battery”. Pełna lista pozostaje pod pierwotnym kluczem. Brak dopasowania czyści wcześniejszą rekomendację, a w treści wiadomości pojawi się pusta wartość.

### Wybór ścieżki na podstawie wyniku zapytania do kolekcji

W szkicu otwórz Zapytanie do kolekcji → Przejścia i włącz **Rozgałęzienie według wyniku zapytania**. Połącz **Znaleziono pozycje** z wiadomością z rekomendacjami, a **Kolekcja jest pusta** z krokiem zastępczym lub zakończeniem. Niepodłączone wyjście kończy przebieg. Znaleziony wiersz kwalifikuje się nawet wtedy, gdy wybrane pole jest puste. Ścieżka pusta oznacza brak pozycji spełniających kryteria dla tego kontaktu.

Na opublikowanym schemacie każde wyjście pokazuje liczbę różnych kontaktów i ich udział wśród kontaktów, które przeszły dowolną ścieżką wyniku tego kroku. Podczas korzystania ze schematu usługa odświeża podsumowanie raz na minutę. Kliknij licznik, aby zobaczyć kontakty i liczbę ich przejść. Powracający kontakt liczy się raz na każdej ścieżce, którą przeszedł.

### Konwersja po konkretnej wiadomości

W szkicu otwórz **Email → Śledzenie → Cel konwersji**. Wpisz dokładną nazwę zdarzenia, na przykład `purchase`, i wybierz długość okna konwersji. Domyślnie wynosi ono trzy dni od przyjęcia wiadomości przez serwer SMTP. Gdy kilka wiadomości w kampanii ma ten sam cel, zdarzenie przypada ostatniej przyjętej wiadomości, której okno obejmuje czas zdarzenia. Otwarcia i kliknięcia są opcjonalne.

Na opublikowanym schemacie **Konwersja** pokazuje liczbę różnych kontaktów, które osiągnęły cel, oraz ich odsetek wśród kontaktów, dla których serwer SMTP przyjął wiadomość na tym kroku. Kliknij licznik, aby otworzyć listę kontaktów. Podczas korzystania ze schematu usługa odświeża podsumowanie mniej więcej raz na minutę.

W **Branch** lub **Wait Until** wybierz **Konkretną wiadomość**, wskaż wcześniejszy krok Email z celem i wybierz **Konwersja**. Branch sprawdza warunek, gdy kontakt dociera do kroku. Wait Until może czekać do własnego terminu. Ustaw go tak, aby obejmował interesującą Cię część okna konwersji wiadomości. Oba warunki dotyczą wybranej wiadomości w bieżącym przebiegu.

## Wysyłanie jednorazowej wiadomości e-mail

Otwórz Wysyłki i wybierz Nowe. Nazwij wysyłkę i wybierz lub utwórz szablon wiadomości. Wybierz kontakt, aby zobaczyć temat i treść. Wysyłka testowa do Mailpit wymaga zapisanego kontaktu testowego z adresem w domenie example.test.

W zakładce Odbiorcy wybierz segment oraz opcjonalnie temat subskrypcji i limit wiadomości w okresie kroczącym. W zakładce Harmonogram wybierz wysyłkę natychmiastową lub termin w swojej strefie czasowej Odoo. W zakładce Cel możesz podać zdarzenie i liczbę dni od przyjęcia przez SMTP, w których zdarzenie liczy się jako konwersja.

Wybierz Sprawdź wysyłkę, aby zobaczyć szacowaną liczbę odbiorców i ustawienia. Potwierdzenie zapisuje wersję wiadomości. W wyznaczonym terminie usługa wybiera subskrybentów z segmentu z uwzględnieniem tematu. Przed wysyłką ponownie sprawdza zgodę. Wyniki pokazują wybranych odbiorców, oczekujące wiadomości, wyniki wysyłki, otwarcia, kliknięcia i konwersje. Usługa odświeża statystyki mniej więcej co minutę. Otwórz Odbiorców, aby zobaczyć wynik dla każdego kontaktu, lub Dziennik wysyłki, aby przejrzeć poszczególne wiadomości. Powiel wysyłkę, aby przygotować kolejną.

Wybierz Wstrzymaj wysyłkę w zaplanowanej lub trwającej wysyłce. Przed doborem odbiorców wznowienie zachowuje pierwotny termin i wybiera aktualnych subskrybentów, gdy termin nadejdzie lub już minął. Po dobraniu odbiorców przycisk Wznów wysyłkę kontynuuje wysyłkę do pozostałych osób z zapisanej listy. Wiadomości już zatwierdzone do wysłania przez SMTP mogą zostać wysłane podczas przerwy.

W wersji roboczej otwórz **Odbiorcy → Wybierz z CSV**. Prześlij plik UTF-8 z jedną kolumną identyfikatora o nazwie `email` lub `external_id` (alias `id` również oznacza identyfikator zewnętrzny). Wielkość liter ma znaczenie dla identyfikatorów zewnętrznych. Przy dopasowaniu adresów e-mail jest pomijana. **Sprawdź dopasowania** pokazuje nazwy kontaktów i wyniki dla pierwszych 100 wierszy oraz podsumowanie całego pliku. Adres przypisany do kilku profili jest niejednoznaczny. Brak dopasowania, niejednoznaczność i powtórzenia nie dodają odbiorców.

**Użyj dopasowanych kontaktów** tworzy segment ręczny i wybiera go dla tej wysyłki. Anulowanie zachowuje poprzednią grupę odbiorców. Liczba subskrybentów uwzględnia wybrany temat w chwili podglądu. Usługa ponownie sprawdza zgodę przy wysyłce.

Aby wysłać wiadomość o tej samej godzinie lokalnej w wybranym dniu, otwórz **Harmonogram** i wybierz **Zaplanuj według strefy czasowej odbiorcy**. Podaj datę i godzinę lokalną w formacie 24-godzinnym oraz wybierz strefę zastępczą. Przykładowo wiadomość ustawiona na 09:00 dotrze do odbiorcy w Tokio wcześniej niż do odbiorcy w Nowym Jorku. Usługa używa atrybutu `timezone` kontaktu. Jeśli go brakuje lub ma nieprawidłową wartość, stosuje strefę zastępczą (domyślnie UTC).

Dobór odbiorców rozpoczyna się, gdy w strefie UTC+14 nadejdzie podana godzina. Usługa zapisuje listę odbiorców i ich terminy wysyłki. Przy późniejszym zatwierdzeniu odbiorcy, których godzina już minęła, kwalifikują się do natychmiastowej wysyłki. Przy zmianie czasu na letni nieistniejąca godzina przesuwa się o długość przerwy. Jesienią obowiązuje drugie wystąpienie powtarzającej się godziny. Wstrzymanie i wznowienie zachowuje zapisane terminy.

W sekcji **Harmonogram → Limit wysyłki** wpisz w polu **Wiadomości na minutę**, ile wiadomości tej wysyłki można zacząć wysyłać w ciągu dowolnych 60 sekund. Domyślna wartość 0 pozwala wysyłać bez limitu. Wszystkie procesy wysyłające współdzielą limit. Po jego osiągnięciu pozostali odbiorcy czekają, a ich uprawnienia do otrzymania wiadomości są ponownie sprawdzane przed wysyłką. Wstrzymanie i wznowienie zachowuje wykorzystane miejsca. Inne wysyłki mają własne ustawienia.

Otwórz **Wyniki → Najczęściej klikane linki**, aby zobaczyć do 20 adresów z tej wysyłki. Kolumna **Unikalni odbiorcy** liczy odbiorcę raz dla danego adresu. Kolumna **Łączna liczba kliknięć** uwzględnia kolejne kliknięcia. O kolejności decyduje liczba odbiorców, a przy remisie liczba kliknięć. Ten sam URL użyty kilka razy ma jeden wspólny wiersz. Różne parametry zapytania oznaczają osobne wiersze. Tabela korzysta z aktualizacji statystyk widocznej w wynikach.

W sekcji **Treść → Podgląd wiadomości** po pierwszej aktualizacji statystyk przy każdym śledzonym linku widać liczbę unikalnych odbiorców i wszystkich kliknięć. Przy linku bez kliknięć obie wartości wynoszą zero. Jeśli przycisk i link tekstowy prowadzą do tego samego adresu URL, obok obu widać te same liczby. Podgląd obejmuje również linki spoza pierwszej dwudziestki i korzysta z tych samych statystyk co zakładka Wyniki. Liczniki są widoczne wyłącznie w podglądzie Odoo.

W **Dzienniku wysyłki** sprawdź **Kod SMTP** i **Powód odmowy SMTP** dla wiadomości. Kod 4xx oznacza tymczasową odmowę, a 5xx trwałą odmowę wykonania danej operacji SMTP. Tekst odpowiedzi może wskazywać problem z nadawcą, odbiorcą lub treścią. Otwórz wiersz, aby przeczytać cały zapisany powód. Pola pozostają puste przy wysyłkach przyjętych, przy braku odpowiedzi serwera i w starszych wpisach bez danych SMTP.

Gdy trzy różne wiadomości do tej samej domeny odbiorcy otrzymają tymczasową odmowę SMTP (4xx) w ciągu minuty, kolejne wysyłki do tej domeny są zatwierdzane w odstępach co najmniej dziesięciu sekund. Reguła obejmuje kampanie i wysyłki jednorazowe. Zwykłe tempo wraca po pięciu minutach od ostatniej tymczasowej odmowy. Oczekujące wiadomości pozostają w kolejce.

Po jednoznacznej tymczasowej odmowie SMTP wiadomość wraca do kolejki. Otwórz ją w **Dzienniku wysyłki**, aby sprawdzić **Zaplanowane ponowienia**, ostatnią odmowę i najwcześniejszą kolejną wysyłkę w polu **Termin**. Pierwsze ponowienie następuje po minucie, drugie po pięciu minutach, a trzecie po piętnastu minutach od poprzedniej odmowy. Po czwartej odmowie wiadomość otrzymuje status błędu. Trwała odmowa natychmiast kończy wysyłkę. Niepotwierdzony wynik wymaga sprawdzenia. Przebieg kampanii czeka na wynik ponowienia.

W sekcji **Usługa e-mail → Kolejki usługi → Ponowienia SMTP** wskaźnik **Oczekujące na ponowienie** pokazuje liczbę wiadomości oczekujących na kolejną próbę po tymczasowej odmowie. Obejmuje wiadomości wstrzymane przez pauzę wysyłki lub limit tempa. **Wyczerpane próby (od początku)** to liczba wiadomości, dla których ostatnia próba również zakończyła się tymczasową odmową. Po udanej wysyłce wiadomość opuszcza kolejkę. Każda wiadomość jest liczona raz.

Kliknij liczbę w sekcji **Ponowienia SMTP**, aby otworzyć odpowiednie wiadomości w dzienniku wysyłki. Wybierz wiersz, aby sprawdzić odbiorcę, termin wysyłki i odpowiedź SMTP. Lista pokazuje bieżący stan wiadomości i może się zmienić przed kolejnym minutowym pomiarem. Liczba zero również otwiera listę.

Otwórz wiadomość w **Dzienniku wysyłki → Próby wysyłki**. Każdy wiersz odpowiada jednej zatwierdzonej próbie w kolejności chronologicznej. Początek oznacza przekazanie wysyłki usłudze, a koniec oznacza otrzymanie wyniku przez Odoo lub oznaczenie wysyłki jako niepotwierdzonej. Po udanym ponowieniu poprzednie kody i przyczyny odmowy pozostają widoczne. Przyjęcie przez SMTP zgłoszone przez aktualną usługę ma kod 250. Gdy nie ma odpowiedzi serwera, pole kodu pozostaje puste.

W wersji roboczej wysyłki otwórz **Harmonogram → Dzienny wolumen (UTC)** i włącz **Stopniowo zwiększaj dzienny wolumen**. Wprowadź limit początkowy i docelowy, liczbę dni wzrostu oraz próg odmów 4xx. Na przykład wzrost z 500 do 2 000 w cztery dni daje 500 → 1 000 → 1 500 → 2 000. Podgląd zakłada dni bez wstrzymania wzrostu. Po rozpoczęciu wysyłki w harmonogramie widać dzień UTC, bieżący limit, liczbę nowych wiadomości dopuszczonych do wysyłki i powód ostatniej decyzji. Przy wstrzymaniu wzrostu wysyłka trwa z dotychczasowym limitem. Po dniu z dobrym wynikiem wzrost zostaje wznowiony.

W rozsyłce ze stopniowym wzrostem wolumenu otwórz **Harmonogram → Historia limitów dziennych**. Najnowszy dzień wysyłki jest na górze. Dla każdego zakończonego dnia widać datę UTC, limit, liczbę różnych wiadomości z próbą wysyłki, liczbę wiadomości z tymczasową odmową SMTP, ich odsetek i decyzję o wzroście. Kolejna kolumna pokazuje limit następnego dnia wysyłki. Po zakończeniu rozsyłki pojawiają się wyniki ostatniego dnia. Dla bieżącego dnia widać limit, a wyniki pojawią się po jego zamknięciu.

### Ponowna wysyłka na podstawie poprzedniej

Na karcie **Odbiorcy** wybierz poprzednią wysyłkę z ustaloną grupą odbiorców. Wybierz przyjęcie przez serwer SMTP, otwarcie, kliknięcie lub brak kliknięcia. Dla dwóch ostatnich warunków możesz wskazać konkretny link z opublikowanej wiadomości lub dowolny śledzony link. Aby przypomnieć o rejestracji, wybierz **Bez kliknięcia** i adres rejestracji. Osoby, które kliknęły tylko inny link, również spełnią warunek. Liczą się wyłącznie wiadomości przyjęte przez SMTP ze śledzeniem wybranego linku.

Zawęź grupę za pomocą segmentu, pliku CSV lub tematu subskrypcji. Sprawdź szacowaną liczbę odbiorców na karcie Odbiorcy lub przed potwierdzeniem. W chwili rozpoczęcia wysyłki grupa jest ustalana ponownie, więc nowe kliknięcia i rezygnacje mogą zmienić jej wielkość.

### Zakup po kliknięciu

Na karcie **Cel** wpisz nazwę zdarzenia, wybierz przyjęcie przez SMTP, pierwsze otwarcie lub pierwsze kliknięcie dowolnego śledzonego linku i określ okres w dniach. Dla konkretnego produktu dodaj właściwość **sku** z wartością **ABC**. Wszystkie podane właściwości muszą się zgadzać. Pusta lista pozwala uwzględnić dowolne zdarzenie o tej nazwie w danym okresie. Kolejne kliknięcia i otwarcia nie rozpoczynają okresu od nowa. Na karcie **Wyniki** każda wiadomość może dać najwyżej jedną konwersję.

### Dzienny wolumen wysyłki

Na karcie **Harmonogram** porównaj liczbę różnych wiadomości dopuszczonych do wysyłki, przyjętych przez SMTP i z odmową 4xx w poszczególnych dniach UTC. Udane ponowienie po tymczasowej odmowie liczy się w obu wynikach. Przy stopniowym wzroście kolumna **Nowe / limit** pokazuje wykorzystanie limitu przez nowe wiadomości. Ponowienie w kolejnym dniu liczy się do dopuszczonego wolumenu tego dnia bez zajmowania kolejnego miejsca.

### Automatyczny wybór zwycięzcy wysyłki

Na karcie **Treść** wybierz pierwszy szablon (A), włącz **Test A/B** i wybierz inny szablon B. Sprawdź podgląd obu wiadomości dla kontaktu i wyślij kopie próbne do Mailpit. Pozostaw śledzenie włączone. Aby porównać kliknięcia, dodaj śledzony link do każdego wariantu. Aby porównać konwersje, najpierw skonfiguruj **Cel**.

Otwórz kartę **Test A/B**. Wybierz procent grupy testowej, kryterium wyboru i czas obserwacji w minutach. Domyślne wartości to 20%, wskaźnik kliknięć i 60 minut. Sprawdź przewidywane wielkości grup przed potwierdzeniem. Przy 100 odbiorcach i grupie testowej 20% dziesięć osób otrzyma A, dziesięć B, a 80 poczeka. Usługa losuje dwie równe grupy podczas ustalania odbiorców. Wielkość każdej grupy jest zaokrąglana w dół do pełnej osoby, co najmniej jednej. Jeśli odbiorców jest mniej niż trzech, wszyscy od razu otrzymują A.

Czas obserwacji rozpoczyna się, gdy podsumowanie usługi potwierdzi wyniki wszystkich wysyłek testowych wraz z ponowieniami. Liczą się działania od wysłania do końca obserwacji. Wygrywa wariant o wyższym odsetku wiadomości przyjętych przez SMTP z co najmniej jednym otwarciem, kliknięciem lub dopasowaną konwersją. Przy remisie wygrywa A. Jeśli SMTP przyjął tylko jeden wariant, wygrywa ten wariant. Jeśli żaden, wybierany jest A. Karta **Test A/B** pokazuje termin, wskaźniki, zwycięzcę i powód wyboru. Wyniki testu są utrwalane przy wyborze. Karta **Wyniki** obejmuje całą wysyłkę.

### Wymaganie istotnej różnicy

Aby przy niewystarczających danych skorzystać z wariantu rezerwowego, na karcie **Test A/B** włącz **Wymagaj istotności statystycznej**. Wybierz A lub B jako wariant rezerwowy. Domyślnie opcja jest wyłączona i obowiązują zwykłe zasady porównywania wskaźników oraz rozstrzygania remisów.

Aby przeprowadzić jedną ocenę, ustaw zero w polu **Jednorazowe przedłużenie (minuty)**. Przy p ≤ 0,05 wygrywa wariant z wyższym wskaźnikiem. W przeciwnym razie pozostali odbiorcy otrzymają wariant rezerwowy. Podaj dodatnią liczbę minut, aby umożliwić dodatkową obserwację tej samej grupy. Wtedy każda z dwóch zaplanowanych ocen stosuje próg p ≤ 0,025. Jeśli wynik pierwszej oceny jest nierozstrzygający, pozostali odbiorcy czekają do końca przedłużenia. Jeśli druga ocena także nie rozstrzygnie testu, usługa wyśle wariant rezerwowy.

Na karcie widoczne są wartość p każdej zakończonej oceny, bieżący termin, wybrany wariant i powód wyboru. Gdy odbiorców jest mniej niż trzech lub w co najmniej jednej grupie SMTP nie przyjął żadnej wiadomości, usługa od razu wybiera wariant rezerwowy.

## Indeks danych i inteligentne segmenty

Otwórz **Indeks danych**, aby znaleźć atrybuty profili, zdarzenia i ich właściwości. Wybierz typ lub wyszukaj klucz albo nazwę zdarzenia. W każdym wierszu widać zaobserwowane typy JSON, zamaskowany przykład, liczbę wystąpień, liczbę unikalnych kontaktów i czas ostatniej obserwacji. Wiersze zdarzeń pokazują też liczbę z ostatnich 24 godzin. Każdy bieżący profil z atrybutem liczy się raz. Czas ostatniej obserwacji odpowiada ostatniej aktualizacji profilu z tym kluczem. Otwórz wiersz, aby zobaczyć segmenty oraz wyzwalacze i cele kampanii, które go używają. Przycisk **Utwórz segment** otwiera wersję roboczą z wybranym kluczem.

1. W sekcji **Segmenty** wybierz **Dynamiczny**. Filtry nad sekcją **Inteligentne reguły** nadal obowiązują.
2. Wybierz **Wszystkie reguły (I)** lub **Dowolna reguła (LUB)**. Kliknij **Dodaj regułę**, aby dodać warunek, lub **Dodaj grupę**, aby zagnieździć zestaw warunków. Opcja **Negacja** odwraca wynik warunku lub grupy.
3. Wybierz klucz profilu, zdarzenie, aktywność e-mail lub inny segment. Podpowiedzi kluczy pochodzą z indeksu. Możesz też wpisać klucz. Dla zdarzeń podaj liczbę lub wybierz **Nigdy** i opcjonalnie ustaw filtr właściwości tego samego zdarzenia. W regułach kliknięć wpisz dokładny śledzony URL, aby ograniczyć wynik do jednego linku. Podaj liczbę ostatnich dni lub zero dla całego okresu.
4. Zapisz zmiany i wybierz **Podgląd odbiorców**, aby zobaczyć aktualnych subskrybentów. Opcja **Wyjaśnij członkostwo** sprawdza każdą regułę dla kontaktu i osobno pokazuje zgodę. Kontakt może należeć do segmentu bez uprawnień do otrzymywania e-maili.
5. Na karcie **Historia liczebności** widać zmiany liczby osób, a na karcie **Historia członkostwa** każdy zaobserwowany okres członkostwa. Usługa zapisuje czas obserwacji. Może pominąć krótkie zmiany między kontrolami.

Przykładowo wybierz plan `pro` i co najmniej dwa zdarzenia `purchase` w ciągu 30 dni z wartością `amount` co najmniej 50. Dodaj regułę **Nigdy** dla `refund` w tym samym okresie. Liczą się wyłącznie zakupy spełniające próg kwotowy.

## Studio projektowe i języki wiadomości

1. Otwórz **Szablony e-mail**, wpisz temat i przygotuj główną treść na karcie **Wiadomość**. W **Studiu projektowym** wybierz styl marki i dodaj tekst, obrazy, przyciski, dwie kolumny, separatory, produkty, tabele zamówień, logo, podpisy lub rekomendacje. Zapisany komponent trafia też do **Bloków projektu**, gdzie można go ponownie wykorzystać.
2. Wybierz **Użyj istniejącego bloku projektu**, aby wstawić zapisany komponent. Przeciągnij wiersze, aby zmienić ich kolejność w danym położeniu. Otwórz wiersz i umieść blok przed wiadomością lub po niej. Zmiana wspólnego bloku aktualizuje korzystające z niego szkice. Zaplanowane kampanie zachowują opublikowaną treść.
3. Aby dodać treść warunkową, otwórz wiersz i w polu **Pokaż odbiorcom** zamiast **Wszyscy** wybierz atrybut kontaktu, właściwość zdarzenia wyzwalającego lub atrybut ścieżki. Wybierz klucz i porównanie. **Odwróć wynik** odwraca wynik porównania. Brak wartości oznacza niespełnienie warunku dodatniego. W polu **W przeciwnym razie pokaż** możesz wskazać inny blok. Pozostaw je puste, aby ukryć oryginał, gdy warunek nie jest spełniony.
4. Na karcie **Języki** ustaw kod domyślny i atrybut kontaktu określający język, początkowo `locale`. Dodaj wiersz dla każdego kolejnego języka. Dla `pl_PL` system sprawdza kolejno `pl-pl`, `pl` i język domyślny. Pusty temat lub treść niezależnie korzystają z wersji domyślnej. W sekcji **Zamienniki językowe** wspólnego bloku wybierz komponent dla tłumaczenia. Gdy brak zamiennika, pozostaje oryginalny blok.
5. Wybierz profil podglądu i przełączaj widok między **Komputerem** a **Telefonem**. Na karcie **Podgląd** możesz wybrać ścieżkę tej osoby. **Język podglądu** zastępuje język kontaktu tylko w podglądzie i teście Mailpit. Wyczyść pole, aby sprawdzić wybór automatyczny. Po wysyłce karta **Języki** pokazuje liczbę przyjętych wiadomości oraz unikalnych wiadomości z otwarciami i kliknięciami w każdym języku. Otwórz **Dostarczenia według języka**, aby zobaczyć poszczególne rekordy.

Użyj `{{profile.city}}` dla atrybutu kontaktu i `{{data.reference}}` dla danych żądania, równoważnego z `{{journey.reference}}`. W tabeli zamówienia wpisz klucz listy ścieżki, np. `last_order_total_lines`. Dla rekomendacji wybierz listę kontaktu, zdarzenia lub ścieżki. Pierwsze 12 pozycji może wyświetlać nazwę `product` oraz opcjonalną cenę `price`. Sprawdź podgląd zarówno z danymi, jak i bez nich.

## Wiadomości transakcyjne

Otwórz OduCustomer → Email → Wiadomości transakcyjne i utwórz wiadomość. Wybierz szablon i nadaj mu unikalny klucz, np. `order.confirmed`. Wielkość liter ma znaczenie. W razie potrzeby wybierz temat, który odbiorca musi subskrybować. Aby pokazać numer zamówienia przekazany przez aplikację, wstaw `{{data.order}}` w temacie lub treści wiadomości. Na karcie Żądania API znajdziesz przykład z własnym kluczem.

Kliknij Opublikuj, aby utrwalić treść razem z wersjami językowymi i blokami projektu. Każde żądanie dotyczy jednego subskrybenta. Wiadomości transakcyjne mają pierwszeństwo przed marketingowymi i nie wliczają się do ogólnych limitów marketingowych. Na karcie Żądania API sprawdź, czy odbiorcę zakwalifikowano do wysyłki. Wynik wysyłki znajdziesz w dzienniku wysyłki. Zero oznacza, że profil nie spełniał warunków.

Kliknij Wstrzymaj, aby zatrzymać przyjmowanie nowych żądań. Wiadomości dla już zakwalifikowanych odbiorców mogą nadal zostać wysłane. Opcja Wznów zachowuje opublikowaną treść. Aby zmienić wiadomość, opublikuj ją z nowym kluczem i zaktualizuj klucz w aplikacji.

## Priorytet i oczekiwanie wiadomości marketingowych

Wybierz **Priorytet wysyłki** przed zaplanowaniem kampanii lub na karcie **Odbiorcy** wysyłki jednorazowej. Najpierw obsługiwane są żądania transakcyjne, potem wiadomości marketingowe o wysokim, zwykłym i niskim priorytecie. Priorytet obowiązuje przy wyborze gotowych zadań. Nie przerywa wysyłki wiadomości już przekazanych do usługi.

W **Dzienniku wysyłki** wybierz filtr **Oczekujące z powodu globalnego limitu**. Otwórz wiadomość i porównaj termin wysyłki z polem **Termin zakończenia oczekiwania**. Jeśli limit uniemożliwia wysłanie na czas, wiadomość jest pomijana, a kontakt przechodzi dalej. Oczekiwanie lub pominięcie nie rejestruje próby SMTP. Wykres **Historia wielkości** w segmentach porównuje subskrybentów z pozostałymi członkami na bieżącej stronie, od najstarszej obserwacji.

## Przygotowanie i kontrola wiadomości

Otwórz **Biblioteka → Szablony wiadomości**. Biblioteka zawiera też fragmenty, bloki projektu, style marki i kolekcje. W menu **Email** znajdziesz cykliczne newslettery, wiadomości transakcyjne i dziennik wysyłki. **Formularze i dane** obejmują formularze zapisu, tematy i indeks danych.

1. W **Biblioteka → Fragmenty** zapisz krótki tekst z unikatowym kluczem. Skopiuj znacznik, np. `{{snippet.support_hours}}`, do tematu, tekstu podglądu lub treści. Używaj zwykłego tekstu. Zmiany dotyczą wersji roboczych i przyszłych publikacji. Opublikowane wiadomości zachowują oryginalną treść.
2. Wpisz tekst podglądu pod tematem. Każde tłumaczenie może mieć własny podgląd. W zakładce **Wysyłka** ustaw nazwę i adres nadawcy, adres do odpowiedzi oraz opcjonalną wersję tekstową. Adresy muszą należeć do domeny `example.test` lub jej subdomen.
3. W zakładce **Linki** możesz włączyć parametry UTM i podać nazwę kampanii. Sprawdź **Adresy docelowe**. Parametry w oryginalnym linku mają pierwszeństwo. UTM działa także przy wyłączonym śledzeniu kliknięć. Dodaj podpisane lub prywatne adresy do **Linków bezpośrednich**, po jednym dokładnym adresie w wierszu. Usługa zachowa je bez modyfikacji i śledzenia. Używaj oryginalnych adresów w warunkach i raportach.
4. Otwórz **Kontrolę**, podaj oczekiwane języki, np. `en, pl, ru`, i wybierz profil lub ścieżkę w podglądzie. Kontrola obejmuje wszystkie języki i obie wersje treści warunkowej. Popraw błędy przed publikacją. Ostrzeżenia wskazują brak tłumaczeń lub przykładowych danych, długie wiadomości i brak opisu obrazu. Kontrola sprawdza składnię adresów bez otwierania linków. Wyślij próbę do zapisanego profilu testowego i sprawdź wynik w Mailpit.

## Zarządzanie opublikowaną kampanią

Wybierz **Wstrzymaj**, aby wstrzymać nowe zapisy i zadania w kolejce. Czas oczekiwania nadal biegnie. Zatwierdzona wysyłka SMTP może się zakończyć. **Wznów** przywraca zaległe zadania do realizacji. Zdarzenia z okresu przerwy nie są odtwarzane jako nowe zapisy. Opuszczenie segmentu nadal może zakończyć ścieżkę.

Ustaw termin zatrzymania w wersji roboczej lub wybierz **Zatrzymaj kampanię** po publikacji. **Pozwól dokończyć ścieżki** zamyka zapisy i pozwala obecnym uczestnikom kontynuować, także po przerwie. Sprawdź wiadomości oczekujące na zatwierdzenie. **Zakończ natychmiast** dodatkowo anuluje oczekujące zadania partiami. Przed terminem można anulować zatrzymanie. Można też przerwać kampanię kończącą ścieżki.

**Historia statusów** pokazuje, kto zmienił harmonogram lub stan. Zarchiwizuj zatrzymaną kampanię, aby usunąć ją z domyślnej listy. Po przywróceniu pozostanie zatrzymana. **Nowa wersja** otwiera osobny szkic z połączeniami kroków i odwołaniami do bieżących szablonów. Sprawdź i zaplanuj go osobno. Oryginalna kampania i jej uczestnicy zostają na miejscu.

## Import i eksport kontaktów

1. W sekcji **Kontakty** wybierz **Importuj CSV**. Prześlij plik w kodowaniu UTF-8 z wierszem nagłówków. Wybierz tworzenie profili, aktualizowanie istniejących lub obie czynności. Opcjonalnie dodaj pasujące profile do segmentu ręcznego. Zmiany w profilach subskrybentów mogą uruchomić aktywne kampanie.
2. Wybierz **Dopasuj kolumny**. Identyfikator profilu w Twoim systemie przypisz do pola **Identyfikator zewnętrzny**. Kreator dopasowuje profile według klucza `external_id`. Nowe profile wymagają również pól `name` i `email`. Użyj `attribute.city` dla tekstu lub `json.points` dla liczby. Możesz także dopasować własne nagłówki albo pominąć kolumny. Puste komórki zachowują poprzednie wartości.
3. Wybierz **Podgląd importu**. Sprawdź podsumowanie i w razie potrzeby pobierz plik **Błędy wierszy**. Kreator odrzuca powtarzające się identyfikatory i adresy, konflikty z innymi profilami oraz próby zmiany dotychczasowego adresu. Opcja **Edytuj mapowanie** pozwala wprowadzić poprawki i ponownie otworzyć podgląd. Wybierz **Importuj profile** lub potwierdź **Importuj poprawne wiersze**, aby pominąć odrzucone wiersze.
4. Aby wyeksportować dane, zaznacz kontakty i wybierz **Eksportuj CSV** lub wskaż w kreatorze segment albo wszystkie profile. Możesz wykluczyć segment, ograniczyć plik do subskrybentów i podać klucze atrybutów oddzielone przecinkami. Kliknij **Przygotuj CSV** i pobierz plik.

Nowe profile powstają bez subskrypcji. Import pozostawia zgody, tematy i adresy e-mail istniejących profili bez zmian. Kolumna subskrypcji w wyeksportowanym pliku służy wyłącznie do odczytu.

## Sprawdzanie profili zaktualizowanych przez integrację

W sekcji **People** znajdź osobę po identyfikatorze zewnętrznym i otwórz **Attributes**. W sekcji **Recent attribute changes** zobaczysz, które wartości zmieniła integracja. Aktualizacja `plan` zachowuje pozostałe atrybuty. Nowy profil nie ma zgody na wysyłkę wiadomości. Dotychczasowe adresy, zgody i wybrane tematy pozostają bez zmian. Jeśli zmiana się nie pojawiła, przekaż administratorowi identyfikator żądania, aby mógł sprawdzić jego status.

## Rozpoczynanie ścieżki na podstawie rekordu Odoo

1. W kampanii wybierz **Rekord lub powiązanie Odoo**. Określ model, segment i powiązany kontakt. Wejść mogą tylko profile z aktywną subskrypcją w tym segmencie powiązane z danym kontaktem Odoo. Jeśli wybrano wymagany temat, obowiązuje też subskrypcja tego tematu.
2. Wybierz utworzenie lub aktualizację rekordu, dodanie lub usunięcie powiązania albo datę rekordu. Przy aktualizacji pozostaw obserwowane pole puste, aby reagować na każdą właściwość z listy, albo wybierz pole i opcjonalnie podaj poprzednią i nową wartość. Na przykład obserwuj zmianę pola `state` zamówienia sprzedaży na `sale` przy potwierdzeniu lub na `cancel` przy anulowaniu. W przypadku opłaconej faktury klienta obserwuj zmianę pola `payment_state` na `paid`. Dla kontaktu śledzone jest powiązanie z firmą nadrzędną. Usunięcie powiązania wskazuje poprzedni kontakt.
3. Dla daty wybierz pole, strefę czasową i liczbę dni kalendarzowych przed datą lub po niej. Zdecyduj, czy kontakt wchodzi raz, raz na rekord czy przy każdej pasującej zmianie lub dacie. Włącz **Zakończ, gdy rekord przestanie spełniać warunki**, aby zakończyć oczekującą ścieżkę, jeśli obserwowana wartość ponownie się zmieni lub reguły wejścia przestaną być spełnione.
4. W **Filtrze wejścia** użyj właściwości z listy, np. `amount_total`, lub sprawdź wcześniejszą wartość za pomocą `previous_state`. **Podgląd wyzwalacza rekordu** w kampanii lub projektancie pokazuje próbkę bieżących wartości bez rozpoczynania ścieżki. Podgląd nie odtwarza poprzednich wartości. Sprawdź ID rekordu źródłowego i zapisane dane na ścieżce uczestnika.
5. W **Dodatkowych udostępnianych polach** wpisz nazwy pól, które może widzieć marketing, np. `amount_total`. Identyfikator, nazwa oraz śledzone pole lub relacja są dodawane automatycznie. Przy zmianie właściciela użyj wyzwalacza relacji. Nowy kontakt nie otrzyma poprzednich wartości dawnego kontaktu. Użyj `{{journey.object_name}}` dla numeru zamówienia i `{{journey.object_amount_total|money}}` dla zapisanej kwoty. Dodaj rozgałęzienie na podstawie atrybutu ścieżki, np. `object_previous_state`. Aby pobrać aktualne pozycje tego samego zamówienia, dodaj krok **Zapytanie o obiekty**, wybierz zamówienia sprzedaży i włącz **Użyj zamówienia, które rozpoczęło tę ścieżkę**. Wybierz kwotę łączną i dołącz pozycje. W podglądzie podaj kontakt i ID zamówienia.

## Pomiar konwersji i przychodów

1. Otwórz **Cele** w kampanii lub **Cel** w wysyłce. Wybierz zdarzenie konwersji, np. `order.paid`, długość okna w dniach i moment rozpoczęcia. Liczenie od otwarcia lub kliknięcia wymaga śledzenia. Opcjonalne właściwości zdarzenia ograniczają cel do pasujących zakupów. Cel kampanii obejmuje wszystkie kroki z wiadomościami i nie zmienia celów kroków ani reguł wyjścia.
2. Podaj docelową liczbę kontaktów, właściwość kwoty, np. `amount`, lub oba parametry. Dla przychodów wybierz właściwość waluty, zwykle `currency`, walutę celu i opcjonalną kwotę docelową. Jeśli wybrano `USD`, zdarzenie z danymi `{"amount": 125.50, "currency": "USD"}` doda 125,50. Gdy kwota jest niepoprawna, brakuje jej lub waluta jest inna, konwersja zostanie policzona bez przychodu.
3. Po wysłaniu otwórz **Cele** lub **Wyniki** wysyłki. Raport liczy unikalne kontakty z konwersją wśród osób, dla których serwer przyjął wiadomość. Każde pasujące zdarzenie jest liczone raz na kampanię i przypisywane do ostatniej kwalifikującej się wiadomości i jej wariantu. Powracający klient może pojawić się w kilku wierszach. Liczbę unikalnych kontaktów sprawdź w podsumowaniu kampanii.
4. Wybierz **Pokaż przypisane zdarzenia**, aby sprawdzić krok, wariant i kwotę. Przefiltruj wyniki według statusu przychodu, aby zbadać wykluczenia. Otwórz zarejestrowane zdarzenie, by sprawdzić dane, lub wybierz **Otwórz kontakt**, aby przejść do profilu.

## Newslettery cykliczne

Otwórz **Newslettery cykliczne** i wybierz szablon, segment oraz opcjonalny temat subskrypcji. Ustaw odstęp w dniach, tygodniach lub miesiącach, datę rozpoczęcia oraz opcjonalną datę zakończenia włącznie. Aby wysyłać newsletter co dwa tygodnie, wybierz powtarzanie co tydzień, wpisz `2` i zaznacz dni tygodnia. Tydzień zaczyna się w poniedziałek. W krótszych miesiącach w razie potrzeby używany jest ostatni dzień miesiąca.

Wprowadź lokalną godzinę wysyłki i strefę czasową. Sprawdź najbliższe terminy i limity wysyłki, a następnie wybierz **Uruchom newsletter**. Każde wydanie korzysta z aktualnego szablonu. Uprawnieni odbiorcy są wybierani w momencie rozpoczęcia wysyłki. W sekcji **Historia wydań** możesz otworzyć każdą wysyłkę, sprawdzić pominięte daty i problemy z publikacją.

Przed edycją wstrzymaj harmonogram. Wznowienie rozpoczyna się od najbliższego przyszłego terminu. Zakończenie harmonogramu jest nieodwracalne. Istniejące wysyłki są kontynuowane niezależnie. Aby zatrzymać bieżące wydanie, wstrzymaj je oddzielnie.

## Dołączanie raportu Odoo do wiadomości transakcyjnej

1. Powiąż profil odbiorcy z kontaktem Odoo wskazanym w dokumencie. Adresy e-mail muszą być zgodne.
2. W wersji roboczej **wiadomości transakcyjnej** otwórz kartę **Załącznik PDF**. Wybierz **Dane kontaktowe**, ofertę, zamówienie sprzedaży, zaksięgowaną fakturę sprzedaży lub zaksięgowaną fakturę korygującą. Aby wysłać wiadomość bez PDF, pozostaw pole raportu puste.
3. Zachowaj domyślny klucz `report_id` lub wpisz klucz najwyższego poziomu, który aplikacja przekazuje w `data`. Sprawdź przykład na karcie **Żądania API** i opublikuj wiadomość. Dla każdej wiadomości podaj liczbowy identyfikator rekordu Odoo. W przypadku danych kontaktowych użyj identyfikatora powiązanego kontaktu.
4. Otwórz **Dziennik wysyłki**, aby sprawdzić stan załącznika, nazwę i rozmiar pliku oraz ewentualne błędy generowania. Jeśli PDF jest wymagany, wiadomość można wysłać dopiero po utworzeniu pliku. Stan **Załączono PDF** oznacza, że serwer pocztowy przyjął wiadomość z plikiem.

## Formularze zapisu i ustawienia subskrypcji w wielu językach

W sekcji **Formularze zapisu** zapisz formularz. Za pomocą przycisku języka przy każdym polu przetłumacz tytuł, wprowadzenie, etykiety widocznych pól, nagłówek i stopkę. Nazwy tematów przetłumacz w sekcji **Tematy subskrypcji**. Otwórz kartę **Wygląd**, wybierz **Język podglądu** i sprawdź zapisany tekst. W opublikowanym formularzu przycisk **Kopiuj link z językiem** daje link z parametrem takim jak `?lang=pl`. Jeśli ten parametr źródła został powiązany z atrybutem, dodaj znacznik `&utm_source=summer`.

Język można wskazać w linku. W pozostałych przypadkach strona ustawień subskrypcji sprawdza atrybut `locale` kontaktu, następnie języki przeglądarki i na końcu angielski. Przy anonimowym zapisie pierwszeństwo ma język przeglądarki. Zmiana języka zachowuje wpisane odpowiedzi i zaznaczone pola. Nie powoduje wysłania wiadomości ani zapisania zgody.

Wiadomość z potwierdzeniem, strona weryfikacji i wynik są wyświetlane w języku wybranym przy zapisie. Ten język jest też podany w nagłówku `Content-Language` wiadomości. Po potwierdzeniu system uzupełnia brakujący język kontaktu. Istniejąca wartość pozostaje bez zmian, chyba że powiązane pole formularza przekaże nową wartość. Strona ustawień zapisuje zmiany dopiero po wybraniu przycisku **Zapisz ustawienia**. W sekcji **Kontakty** przy zmianach zgody przez formularz publiczny widać język, w którym podjęto decyzję.

## Rezygnacja z wiadomości marketingowych

Aplikacja pocztowa może wyświetlić opcję rezygnacji nad treścią wiadomości marketingowej. Po jej użyciu kontakt przestaje otrzymywać wiadomości, a wybrane tematy pozostają zapisane. Aby sprawdzić tematy lub ponownie wyrazić zgodę, otwórz **Ustawienia subskrypcji** w wiadomości. Powtórzenie żądania ze starszej wiadomości nie cofnie nowszych decyzji dotyczących zgody. Wiadomości transakcyjne i potwierdzenia zapisu nie zawierają opcji rezygnacji jednym kliknięciem.
