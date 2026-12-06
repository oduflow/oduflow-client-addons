<!-- i18n source=admin_guide.md sha=8e5b862fb130 lang=pl -->
# Administracja pocztą e-mail

Zainstaluj moduł w Odoo 20. Przydziel operatorom Customer Marketing. Osobnemu kontu usługi nadaj Customer Delivery Service i wystaw klucz RPC o odpowiednim zakresie i terminie ważności. Ustaw i zablokuj publiczny bazowy URL, aby odnośniki do preferencji były poprawne. Proces odczytuje klucz z zamontowanego pliku podczas uruchamiania. Aby go zmienić, zastąp plik, uruchom usługę ponownie i unieważnij poprzedni klucz.

Skieruj serwer poczty wychodzącej środowiska do Mailpit na porcie 1025. Zbuduj i uruchom proces asynchroniczny zgodnie z [opisem wdrożenia](../deploy/README.md). Sprawdź jego gotowość i porównaj przechwycone wiadomości z dziennikiem Odoo. Wyjaśnij niepewne wyniki przed ręczną interwencją. Ogranicz dostęp do skrzynki do sieci zespołu.

## API wysyłki wiadomości

Przydziel osobnemu kontu integracji grupę Customer Email API Sender. Użyj jego czasowego klucza RPC z punktem JSON-2 `/json/2/oducustomer.send.request/send`. Podaj `campaign_id`, unikatowy `request_key` i opcjonalnie `profile_external_id`. Pominięcie profilu zapisuje kwalifikujących się odbiorców opublikowanej kampanii. Przy ponawianiu użyj tego samego klucza i parametrów. Odpowiedź zawiera pierwotną liczbę uczestników i identyfikator żądania.

Publiczny bazowy URL musi być dostępny dla klientów poczty. Śledzenie korzysta z nieprzezroczystych tokenów i przekierowuje do adresów zapisanych podczas przygotowania wiadomości. Zastępowane są tylko statyczne, bezwzględne odnośniki HTTP i HTTPS. Odnośniki do preferencji działają niezależnie od śledzenia.
