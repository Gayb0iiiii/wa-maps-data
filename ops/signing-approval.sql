CREATE TABLE approvals (
  sequence INTEGER PRIMARY KEY CHECK (sequence > 0),
  digest TEXT NOT NULL UNIQUE,
  run TEXT NOT NULL UNIQUE,
  envelope TEXT NOT NULL
);
