UPDATE exhibit_cards
SET amount = :amount, version = version + 1
WHERE id = :id AND version = :version;
