CREATE TABLE IF NOT EXISTS channels (
 id BIGSERIAL PRIMARY KEY,
 owner_id BIGINT NOT NULL,
 tg_channel_id BIGINT NOT NULL UNIQUE,
 title TEXT NOT NULL, username TEXT,
 subs_count INTEGER NOT NULL CHECK(subs_count >= 0),
 tags TEXT[] NOT NULL DEFAULT '{}', dni_words TEXT[] NOT NULL DEFAULT '{}',
 min_subs INTEGER NOT NULL DEFAULT 0 CHECK(min_subs >= 0),
 vp_duration_hours INTEGER NOT NULL CHECK(vp_duration_hours IN (12,24)),
 post_interval_minutes INTEGER NOT NULL DEFAULT 15 CHECK(post_interval_minutes BETWEEN 1 AND 1440),
 promo_post_chat_id BIGINT NOT NULL, promo_post_message_id BIGINT NOT NULL,
 is_active BOOLEAN NOT NULL DEFAULT true
);
ALTER TABLE channels ADD COLUMN IF NOT EXISTS promo_text TEXT;
ALTER TABLE channels ADD COLUMN IF NOT EXISTS promo_media TEXT;
ALTER TABLE channels ADD COLUMN IF NOT EXISTS promo_photo_id TEXT;
ALTER TABLE channels ADD COLUMN IF NOT EXISTS promo_entities JSONB;
ALTER TABLE channels ADD COLUMN IF NOT EXISTS promo_link TEXT;
CREATE TABLE IF NOT EXISTS user_prefs (
 user_id BIGINT PRIMARY KEY,
 admin_mode BOOLEAN NOT NULL DEFAULT false
);
CREATE INDEX IF NOT EXISTS channels_owner ON channels(owner_id);
CREATE TABLE IF NOT EXISTS swipes (
 from_channel_id BIGINT REFERENCES channels(id),
 to_channel_id BIGINT REFERENCES channels(id),
 action TEXT NOT NULL CHECK(action IN ('like','dislike','ban')),
 created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 PRIMARY KEY(from_channel_id,to_channel_id),
 CHECK(from_channel_id <> to_channel_id)
);
CREATE TABLE IF NOT EXISTS vp_deals (
 id BIGSERIAL PRIMARY KEY,
 channel_a_id BIGINT NOT NULL REFERENCES channels(id),
 channel_b_id BIGINT NOT NULL REFERENCES channels(id),
 status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','approved','completed','cancelled')),
 created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 completed_at TIMESTAMPTZ,
 CHECK(channel_a_id <> channel_b_id)
);
CREATE UNIQUE INDEX IF NOT EXISTS one_open_deal ON vp_deals
 (LEAST(channel_a_id,channel_b_id),GREATEST(channel_a_id,channel_b_id))
 WHERE status IN ('pending','approved');
CREATE INDEX IF NOT EXISTS deals_pair ON vp_deals(channel_a_id,channel_b_id);
CREATE TABLE IF NOT EXISTS post_queue (
 id BIGSERIAL PRIMARY KEY,
 deal_id BIGINT NOT NULL REFERENCES vp_deals(id),
 target_channel_id BIGINT NOT NULL REFERENCES channels(id),
 source_chat_id BIGINT NOT NULL, source_message_id BIGINT NOT NULL,
 duration_hours INTEGER NOT NULL CHECK(duration_hours IN (12,24)),
 status TEXT NOT NULL DEFAULT 'waiting_publish'
 CHECK(status IN ('waiting_publish','publishing','published','deleted','failed')),
 scheduled_publish_at TIMESTAMPTZ NOT NULL,
 published_at TIMESTAMPTZ, published_message_id BIGINT,
 scheduled_delete_at TIMESTAMPTZ, claimed_at TIMESTAMPTZ,
 error TEXT,
 UNIQUE(deal_id,target_channel_id)
);
CREATE INDEX IF NOT EXISTS queue_publish ON post_queue(scheduled_publish_at) WHERE status='waiting_publish';
CREATE INDEX IF NOT EXISTS queue_delete ON post_queue(scheduled_delete_at) WHERE status='published';
ALTER TABLE vp_deals ADD COLUMN IF NOT EXISTS auto BOOLEAN NOT NULL DEFAULT false;
ALTER TABLE vp_deals ADD COLUMN IF NOT EXISTS decided_at TIMESTAMPTZ;
ALTER TABLE vp_deals ADD COLUMN IF NOT EXISTS queued_at TIMESTAMPTZ;
ALTER TABLE post_queue ADD COLUMN IF NOT EXISTS spacing_minutes INTEGER;
CREATE TABLE IF NOT EXISTS autopilot (
 channel_id BIGINT PRIMARY KEY REFERENCES channels(id),
 enabled BOOLEAN NOT NULL DEFAULT false,
 weekdays SMALLINT[] NOT NULL DEFAULT '{3}',
 at_time TIME NOT NULL DEFAULT '17:00',
 tz TEXT NOT NULL DEFAULT 'Europe/Moscow',
 quota INTEGER NOT NULL DEFAULT 5 CHECK(quota BETWEEN 1 AND 50),
 gap_minutes INTEGER NOT NULL DEFAULT 30 CHECK(gap_minutes BETWEEN 1 AND 1440),
 next_run TIMESTAMPTZ
);
-- 'slots' = accepted partners wait for the weekly slot, 'now' = published right after they agree
ALTER TABLE autopilot ADD COLUMN IF NOT EXISTS mode TEXT NOT NULL DEFAULT 'slots' CHECK(mode IN ('slots','now'));
ALTER TABLE autopilot ADD COLUMN IF NOT EXISTS no_limit BOOLEAN NOT NULL DEFAULT false;
ALTER TABLE autopilot ADD COLUMN IF NOT EXISTS started_at TIMESTAMPTZ NOT NULL DEFAULT now();
CREATE INDEX IF NOT EXISTS deals_auto ON vp_deals(channel_a_id) WHERE auto;
ALTER TABLE channels ADD COLUMN IF NOT EXISTS accept_mode TEXT NOT NULL DEFAULT 'asap' CHECK(accept_mode IN ('asap','window'));
ALTER TABLE channels ADD COLUMN IF NOT EXISTS window_days SMALLINT[] NOT NULL DEFAULT '{0,1,2,3,4,5,6}';
ALTER TABLE channels ADD COLUMN IF NOT EXISTS window_from TIME NOT NULL DEFAULT '10:00';
ALTER TABLE channels ADD COLUMN IF NOT EXISTS window_to TIME NOT NULL DEFAULT '22:00';
ALTER TABLE channels ADD COLUMN IF NOT EXISTS tz TEXT NOT NULL DEFAULT 'Europe/Moscow';
ALTER TABLE channels ADD COLUMN IF NOT EXISTS policy_set BOOLEAN NOT NULL DEFAULT false;
ALTER TABLE vp_deals ADD COLUMN IF NOT EXISTS postpone_until TIMESTAMPTZ;
ALTER TABLE channels ADD COLUMN IF NOT EXISTS deleted_at TIMESTAMPTZ;
ALTER TABLE channels ADD COLUMN IF NOT EXISTS show_owner BOOLEAN NOT NULL DEFAULT false;
CREATE TABLE IF NOT EXISTS users (
 user_id BIGINT PRIMARY KEY, username TEXT, first_name TEXT, last_name TEXT,
 first_seen TIMESTAMPTZ NOT NULL DEFAULT now(), last_seen TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS banned_users (
 user_id BIGINT PRIMARY KEY, banned_at TIMESTAMPTZ NOT NULL DEFAULT now(), banned_by BIGINT
);
ALTER TABLE user_prefs ADD COLUMN IF NOT EXISTS notify_edits BOOLEAN NOT NULL DEFAULT true;
CREATE TABLE IF NOT EXISTS reports (
 id BIGSERIAL PRIMARY KEY,
 channel_id BIGINT NOT NULL REFERENCES channels(id),
 reporter_id BIGINT NOT NULL,
 created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 UNIQUE(channel_id,reporter_id)
);
CREATE TABLE IF NOT EXISTS ai_verdicts (
 key TEXT PRIMARY KEY, allowed BOOLEAN NOT NULL, reason TEXT, model TEXT,
 post_channel_id BIGINT, dni_channel_id BIGINT, created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS ai_notes (
 id BIGSERIAL PRIMARY KEY, text TEXT NOT NULL, created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
ALTER TABLE channels ADD COLUMN IF NOT EXISTS promo_changed_at TIMESTAMPTZ;
ALTER TABLE channels ADD COLUMN IF NOT EXISTS promo_photo_uid TEXT;
ALTER TABLE channels ADD COLUMN IF NOT EXISTS banner_hash TEXT;
ALTER TABLE vp_deals ADD COLUMN IF NOT EXISTS forgotten BOOLEAN NOT NULL DEFAULT false;
CREATE TABLE IF NOT EXISTS channel_banners (
 channel_id BIGINT PRIMARY KEY REFERENCES channels(id), data BYTEA NOT NULL, mime TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS ai_log (
 id BIGSERIAL PRIMARY KEY, created_at TIMESTAMPTZ NOT NULL DEFAULT now(), model TEXT, seconds REAL,
 ok BOOLEAN NOT NULL, note TEXT, reasoning TEXT, answer TEXT
);
-- kinds of notifications a person switched off (edits keep their own column)
ALTER TABLE user_prefs ADD COLUMN IF NOT EXISTS muted TEXT[] NOT NULL DEFAULT '{}';
-- watching published posts: last look, last time seen alive, first miss, confirmed early removal
ALTER TABLE post_queue ADD COLUMN IF NOT EXISTS checked_at TIMESTAMPTZ;
ALTER TABLE post_queue ADD COLUMN IF NOT EXISTS seen_at TIMESTAMPTZ;
ALTER TABLE post_queue ADD COLUMN IF NOT EXISTS missing_since TIMESTAMPTZ;
ALTER TABLE post_queue ADD COLUMN IF NOT EXISTS removed_early_at TIMESTAMPTZ;
ALTER TABLE post_queue ADD COLUMN IF NOT EXISTS excused BOOLEAN NOT NULL DEFAULT false;
CREATE INDEX IF NOT EXISTS queue_target ON post_queue(target_channel_id);
CREATE TABLE IF NOT EXISTS ui_texts (
 key TEXT PRIMARY KEY, value TEXT NOT NULL, updated_by BIGINT, updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
ALTER TABLE ui_texts ADD COLUMN IF NOT EXISTS entities JSONB;   -- formatting and premium emoji of the bot's messages
-- publishing: retries before the send, "taken but surely not sent yet", lost access to the host channel
ALTER TABLE post_queue ADD COLUMN IF NOT EXISTS attempts INTEGER NOT NULL DEFAULT 0;
ALTER TABLE post_queue ADD COLUMN IF NOT EXISTS unsent BOOLEAN NOT NULL DEFAULT false;
ALTER TABLE post_queue ADD COLUMN IF NOT EXISTS access_lost_at TIMESTAMPTZ;
-- Supabase also opens tables to its public web API; the bot is their owner and is not limited by this
DO $$ DECLARE t text; BEGIN
 FOREACH t IN ARRAY ARRAY['channels','swipes','vp_deals','post_queue','autopilot','users','user_prefs','banned_users','reports',
   'ai_verdicts','ai_notes','ai_log','channel_banners','ui_texts'] LOOP
  IF NOT (SELECT relrowsecurity FROM pg_class WHERE oid=t::regclass) THEN
   EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY',t);
  END IF;
 END LOOP;
END $$;
