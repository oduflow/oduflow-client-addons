<!-- i18n source=user_guide.md sha=220ff71bbbd4 lang=pl -->
# Kampanie e-mail

## Odbiorcy i zgody

W OduCustomer → People dodaj profil z unikatowym identyfikatorem zewnętrznym i adresem e-mail. Włącz Email consent po uzyskaniu zgody odbiorcy. W razie potrzeby wybierz tematy. Przy ponownym imporcie CSV przypisz ten sam Odoo External ID, aby zaktualizować rekord. Identyfikator biznesowy profilu również musi być unikatowy. Karta Consent history pokazuje zmiany zgody i wybranych tematów.

W Segments wybierz członków ręcznie lub ustaw regułę dynamiczną. Segmenty dynamiczne łączą końcówkę adresu, zdarzenie i dodatkowe warunki profilu. Preview audience pokazuje aktualny zbiór subskrybentów. Przed wysyłką kampania tematyczna sprawdza również zgodę na dany temat.

## Przygotowanie i uruchomienie

W Email templates przygotuj temat i treść HTML. Wstaw `{{name}}`, aby je spersonalizować. Na karcie Preview wybierz profil testowy i kliknij Send to Mailpit. Test utworzy oddzielną kampanię z zapisem wysyłki.

W Campaigns wybierz odbiorców, czas rozpoczęcia i wyzwalacz. Current audience jednorazowo zapisuje uczestników. Enter segment dodaje pasujące profile podczas okresowych kontroli. Profile event dodaje profil po otrzymaniu wskazanego zdarzenia. Ułóż kroki wysyłki i oczekiwania. Równe granice oznaczają stałe opóźnienie, różne granice oznaczają losowe opóźnienie w minutach. Użyj Only after event, aby wykonać krok warunkowo. Ustaw Exit on event, aby zakończyć ścieżkę po osiągnięciu celu.

Schedule publikuje wersję. W Participants sprawdź bieżący krok i termin. Deliveries pokazuje wynik każdej wysyłki. SMTP accepted oznacza przyjęcie przez serwer testowy. Needs review wskazuje niepewny wynik. Powiel zaplanowaną kampanię, aby przygotować nową wersję. Odbiorca może zmienić zgodę i wybrane tematy przez odnośnik w przechwyconej wiadomości.
