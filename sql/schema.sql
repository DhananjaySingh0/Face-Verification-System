-- =====================================================================
-- Face Verification & Attendance (Python app) - MySQL migration
-- Requires MySQL 5.7+ / MariaDB 10.3+, InnoDB, utf8mb4
--
-- BEFORE RUNNING (important):
--   1. Run:  SHOW CREATE TABLE players;
--   2. Your `players` table MUST be InnoDB:
--        ALTER TABLE players ENGINE=InnoDB;      -- only if it is MyISAM
--   3. This file ASSUMES players.id is `INT` (signed, phpMyAdmin default).
--      If yours is INT UNSIGNED / BIGINT / etc., change every
--      `player_id INT` below (and `matched_player_id INT`) to the SAME type,
--      otherwise MySQL fails with "errno: 150 / incompatible foreign key".
--   4. If your table is not called `players`, replace `players(id)` in the
--      FOREIGN KEY lines. The players table itself is NOT modified or duplicated.
--
-- Rollback (deletes ALL face data, attendance and audit - irreversible):
--   DROP TABLE IF EXISTS player_face_templates, face_consents, audit_log;
-- =====================================================================

SET NAMES utf8mb4;

-- ---------------------------------------------------------------------
-- 1. Consent records (one row per consent decision; kept as evidence)
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS face_consents (
  id               INT UNSIGNED NOT NULL AUTO_INCREMENT,
  player_id        INT NOT NULL,
  consent_version  VARCHAR(20)  NOT NULL,
  consenter_type   ENUM('self','guardian') NOT NULL DEFAULT 'self',
  guardian_name    VARCHAR(120) NULL,
  status           ENUM('granted','withdrawn') NOT NULL DEFAULT 'granted',
  granted_at       DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  granted_ip_hash  CHAR(64) NULL,            -- HMAC of IP, not the raw IP
  withdrawn_at     DATETIME NULL,
  withdrawn_by     VARCHAR(40) NULL,         -- 'player', 'admin:<id>', 'retention_job'
  PRIMARY KEY (id),
  KEY idx_consent_player (player_id, status),
  CONSTRAINT fk_consent_player FOREIGN KEY (player_id)
    REFERENCES players(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ---------------------------------------------------------------------
-- 2. Face templates (ENCRYPTED embeddings; never raw selfies)
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS player_face_templates (
  id               INT UNSIGNED NOT NULL AUTO_INCREMENT,
  player_id        INT NOT NULL,
  consent_id       INT UNSIGNED NOT NULL,
  embedding_enc    VARBINARY(8192) NOT NULL,  -- nonce(24) + ciphertext + tag(16)
  key_version      SMALLINT UNSIGNED NOT NULL DEFAULT 1,
  model_name       VARCHAR(40) NOT NULL,
  detector         VARCHAR(40) NOT NULL,
  embedding_dim    SMALLINT UNSIGNED NOT NULL,
  face_confidence  DECIMAL(5,4) NULL,
  duplicate_status ENUM('none','pending_review','cleared','confirmed_duplicate')
                   NOT NULL DEFAULT 'none',
  enrolled_by      INT NULL,                  -- admin id if enrolled by organizer
  created_at       DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at       DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  KEY idx_template_player (player_id),          -- several templates per player are allowed
  KEY idx_template_dup (duplicate_status),
  KEY idx_template_updated (updated_at),
  CONSTRAINT fk_template_player  FOREIGN KEY (player_id)  REFERENCES players(id) ON DELETE CASCADE,
  CONSTRAINT fk_template_consent FOREIGN KEY (consent_id) REFERENCES face_consents(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ---------------------------------------------------------------------
-- 3. Audit log (NO images, NO embeddings, NO secrets - ever)
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS audit_log (
  id          BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  actor_type  ENUM('admin','player','system') NOT NULL,
  actor_id    INT NULL,
  action      VARCHAR(60) NOT NULL,
  player_id   INT NULL,                  -- no FK: log survives player deletion
  event_id    INT UNSIGNED NULL,
  details     VARCHAR(500) NULL,
  ip          VARCHAR(45) NULL,
  created_at  DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  KEY idx_audit_player (player_id),
  KEY idx_audit_action_time (action, created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- =====================================================================
-- Python-app additions
-- =====================================================================

-- Staff accounts for THIS app (create the first one with:  python -m app.cli create-staff)
CREATE TABLE IF NOT EXISTS fv_staff (
  id             INT NOT NULL AUTO_INCREMENT,
  username       VARCHAR(60) NOT NULL,
  password_hash  VARCHAR(255) NOT NULL,       -- argon2id
  role           ENUM('admin','organizer') NOT NULL DEFAULT 'organizer',
  active         TINYINT(1) NOT NULL DEFAULT 1,
  created_at     DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY uq_staff_username (username)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Rollback of the additions:  DROP TABLE IF EXISTS fv_staff;
