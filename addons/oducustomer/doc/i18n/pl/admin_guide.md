<!-- i18n source=admin_guide.md sha=85392a765670 lang=pl -->
# Administracja pocztą e-mail

Zainstaluj moduł w Odoo 20. Przydziel operatorom Customer Marketing. Osobnemu kontu usługi nadaj Customer Delivery Service i wystaw klucz RPC o odpowiednim zakresie i terminie ważności. Ustaw i zablokuj publiczny bazowy URL, aby odnośniki do preferencji były poprawne. Proces odczytuje klucz z zamontowanego pliku podczas uruchamiania. Aby go zmienić, zastąp plik, uruchom usługę ponownie i unieważnij poprzedni klucz.

Skieruj serwer poczty wychodzącej środowiska do Mailpit na porcie 1025. Zbuduj i uruchom proces asynchroniczny zgodnie z [opisem wdrożenia](../deploy/README.md). Sprawdź jego gotowość i porównaj przechwycone wiadomości z dziennikiem Odoo. Wyjaśnij niepewne wyniki przed ręczną interwencją. Ogranicz dostęp do skrzynki do sieci zespołu.
