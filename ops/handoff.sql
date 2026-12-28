CREATE TABLE recovery (
  sequence INTEGER PRIMARY KEY CHECK(sequence>0), record TEXT NOT NULL UNIQUE
);
CREATE TABLE verified (
  sequence INTEGER PRIMARY KEY REFERENCES recovery(sequence), digest TEXT NOT NULL UNIQUE
);
CREATE TABLE dispatched (
  sequence INTEGER PRIMARY KEY REFERENCES verified(sequence), digest TEXT NOT NULL UNIQUE
);
