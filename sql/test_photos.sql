-- Registered player photos (shown on Verify and All Players).
-- The raw photo is stored unencrypted: get consent and keep access limited.
CREATE TABLE IF NOT EXISTS test_photos (
  player_id  INT NOT NULL PRIMARY KEY,
  photo      MEDIUMBLOB NOT NULL,
  updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
