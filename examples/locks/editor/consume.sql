UPDATE pigments SET quantity = quantity - :used WHERE id = :id AND quantity >= :used;
