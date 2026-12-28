-- No automatic expiry. A lock expiring is not evidence that an object was removed.
CREATE TABLE IF NOT EXISTS capacity (
  sequence INTEGER PRIMARY KEY CHECK(sequence>0),
  candidate TEXT NOT NULL CHECK(length(candidate)=64),
  reserved INTEGER NOT NULL CHECK(reserved>0 AND reserved<=2415927296)
);
