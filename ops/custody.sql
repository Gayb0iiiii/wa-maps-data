-- Only independently reviewed, exact-byte requests are entered by the controller.
CREATE TABLE intents (
 sequence INTEGER NOT NULL CHECK(sequence > 0),
 kind TEXT NOT NULL CHECK(kind IN ('manifest','channel','initial')),
 approval TEXT NOT NULL CHECK(length(approval)=64),
 digest TEXT NOT NULL CHECK(length(digest)=64),
 bytes INTEGER NOT NULL CHECK(bytes>0 AND bytes<=8388608),
 PRIMARY KEY(sequence,kind)
);
CREATE TABLE sealed (
 sequence INTEGER NOT NULL, kind TEXT NOT NULL, approval TEXT NOT NULL,
 digest TEXT NOT NULL, signature TEXT NOT NULL,
 PRIMARY KEY(sequence,kind)
);
-- Temporary transport only. The signed digest and immutable approval live separately.
CREATE TABLE message_parts (
 sequence INTEGER NOT NULL, kind TEXT NOT NULL,
 part INTEGER NOT NULL CHECK(part BETWEEN 0 AND 15),
 body TEXT NOT NULL CHECK(length(body) BETWEEN 1 AND 699052),
 PRIMARY KEY(sequence,kind,part)
);
