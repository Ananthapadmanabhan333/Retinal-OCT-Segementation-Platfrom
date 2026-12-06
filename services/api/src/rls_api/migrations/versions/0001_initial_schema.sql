-- Frozen schema of Alembic revision 0001 (ADR-0018), dumped with pg_dump --schema-only
-- from a database created by the original revision. Do not edit: later changes are new
-- revisions.

CREATE FUNCTION rls_append_only() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
        BEGIN
            RAISE EXCEPTION '% is append-only', TG_TABLE_NAME USING ERRCODE = 'insufficient_privilege';
        END;
        $$;

CREATE TABLE annotation_events (
    seq bigint NOT NULL,
    annotation_id character varying(32) NOT NULL,
    status character varying(16) NOT NULL,
    actor_id character varying(32) NOT NULL,
    statement text NOT NULL,
    created_at timestamp with time zone NOT NULL
);

CREATE SEQUENCE annotation_events_seq_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

ALTER SEQUENCE annotation_events_seq_seq OWNED BY annotation_events.seq;

CREATE TABLE annotations (
    id character varying(32) NOT NULL,
    image_id character varying(32) NOT NULL,
    parent_prediction_id character varying(32),
    parent_annotation_id character varying(32),
    labels_blob character varying(71) NOT NULL,
    author_id character varying(32) NOT NULL,
    note text NOT NULL,
    source character varying(16) NOT NULL,
    summary jsonb NOT NULL,
    created_at timestamp with time zone NOT NULL
);

CREATE TABLE api_tokens (
    id character varying(32) NOT NULL,
    user_id character varying(32) NOT NULL,
    name character varying(80) NOT NULL,
    prefix character varying(16) NOT NULL,
    token_hash character varying(64) NOT NULL,
    created_at timestamp with time zone NOT NULL,
    expires_at timestamp with time zone NOT NULL,
    last_used_at timestamp with time zone,
    revoked_at timestamp with time zone
);

CREATE TABLE audit_log (
    seq bigint NOT NULL,
    ts timestamp with time zone NOT NULL,
    actor_id character varying(32),
    actor_name character varying(64) NOT NULL,
    action character varying(64) NOT NULL,
    object_type character varying(32) NOT NULL,
    object_id character varying(80) NOT NULL,
    details jsonb NOT NULL,
    ip character varying(64),
    prev_hash character varying(71) NOT NULL,
    hash character varying(71) NOT NULL
);

CREATE SEQUENCE audit_log_seq_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

ALTER SEQUENCE audit_log_seq_seq OWNED BY audit_log.seq;

CREATE TABLE datasets (
    id character varying(32) NOT NULL,
    version character varying(128) NOT NULL,
    name character varying(128) NOT NULL,
    index_path text NOT NULL,
    index_sha256 character varying(71) NOT NULL,
    summary jsonb NOT NULL,
    research_only boolean NOT NULL,
    status character varying(16) NOT NULL,
    notes text NOT NULL,
    registered_at timestamp with time zone NOT NULL,
    registered_by character varying(32) NOT NULL
);

CREATE TABLE images (
    id character varying(32) NOT NULL,
    blob character varying(71) NOT NULL,
    format character varying(16) NOT NULL,
    geometry jsonb NOT NULL,
    dtype character varying(16) NOT NULL,
    n_bscans integer NOT NULL,
    rows integer NOT NULL,
    cols integer NOT NULL,
    case_label character varying(80) NOT NULL,
    dataset_id character varying(32),
    created_at timestamp with time zone NOT NULL,
    created_by character varying(32) NOT NULL
);

CREATE TABLE jobs (
    id character varying(32) NOT NULL,
    kind character varying(24) NOT NULL,
    params jsonb NOT NULL,
    status character varying(16) NOT NULL,
    progress double precision NOT NULL,
    message text NOT NULL,
    created_at timestamp with time zone NOT NULL,
    created_by character varying(32) NOT NULL,
    started_at timestamp with time zone,
    finished_at timestamp with time zone,
    exit_code integer,
    log_path text,
    result jsonb NOT NULL,
    cancel_requested boolean NOT NULL,
    worker character varying(80)
);

CREATE TABLE models (
    id character varying(32) NOT NULL,
    version character varying(80) NOT NULL,
    weights_sha256 character varying(71) NOT NULL,
    architecture character varying(40) NOT NULL,
    manifest_path text NOT NULL,
    run_name character varying(200) NOT NULL,
    dataset_version character varying(128) NOT NULL,
    split_id character varying(64),
    ontology_version character varying(32) NOT NULL,
    label_mapping jsonb NOT NULL,
    metrics jsonb NOT NULL,
    epoch integer NOT NULL,
    dropout double precision NOT NULL,
    research_only boolean NOT NULL,
    status character varying(16) NOT NULL,
    notes text NOT NULL,
    registered_at timestamp with time zone NOT NULL,
    registered_by character varying(32) NOT NULL,
    status_changed_at timestamp with time zone
);

CREATE TABLE predictions (
    id character varying(32) NOT NULL,
    image_id character varying(32) NOT NULL,
    model_id character varying(32) NOT NULL,
    model_version character varying(80) NOT NULL,
    weights_sha256 character varying(71) NOT NULL,
    n_samples integer NOT NULL,
    seed bigint NOT NULL,
    labels_blob character varying(71) NOT NULL,
    entropy_blob character varying(71) NOT NULL,
    mi_blob character varying(71) NOT NULL,
    metadata jsonb NOT NULL,
    created_at timestamp with time zone NOT NULL,
    created_by character varying(32) NOT NULL
);

CREATE TABLE sessions (
    id character varying(32) NOT NULL,
    user_id character varying(32) NOT NULL,
    token_hash character varying(64) NOT NULL,
    csrf_token character varying(64) NOT NULL,
    stage character varying(24) NOT NULL,
    created_at timestamp with time zone NOT NULL,
    last_seen_at timestamp with time zone NOT NULL,
    expires_at timestamp with time zone NOT NULL,
    revoked_at timestamp with time zone,
    ip character varying(64),
    user_agent character varying(200)
);

CREATE TABLE system_settings (
    key character varying(64) NOT NULL,
    value jsonb NOT NULL,
    updated_at timestamp with time zone NOT NULL,
    updated_by character varying(32)
);

CREATE TABLE uploads (
    id character varying(32) NOT NULL,
    kind character varying(16) NOT NULL,
    format character varying(16) NOT NULL,
    size bigint NOT NULL,
    sha256 character varying(71) NOT NULL,
    received bigint NOT NULL,
    status character varying(16) NOT NULL,
    owner_id character varying(32) NOT NULL,
    created_at timestamp with time zone NOT NULL,
    blob character varying(71)
);

CREATE TABLE user_preferences (
    user_id character varying(32) NOT NULL,
    prefs jsonb NOT NULL,
    updated_at timestamp with time zone NOT NULL
);

CREATE TABLE users (
    id character varying(32) NOT NULL,
    username character varying(64) NOT NULL,
    display_name character varying(128) NOT NULL,
    email character varying(254),
    password_hash character varying(255) NOT NULL,
    roles character varying(32)[] NOT NULL,
    is_active boolean NOT NULL,
    must_change_password boolean NOT NULL,
    mfa_secret_enc text,
    mfa_pending_secret_enc text,
    mfa_enabled boolean NOT NULL,
    mfa_last_counter bigint,
    failed_logins integer NOT NULL,
    locked_until timestamp with time zone,
    created_at timestamp with time zone NOT NULL,
    created_by character varying(32),
    password_changed_at timestamp with time zone,
    last_login_at timestamp with time zone
);

ALTER TABLE ONLY annotation_events ALTER COLUMN seq SET DEFAULT nextval('annotation_events_seq_seq'::regclass);

ALTER TABLE ONLY audit_log ALTER COLUMN seq SET DEFAULT nextval('audit_log_seq_seq'::regclass);

ALTER TABLE ONLY annotation_events
    ADD CONSTRAINT annotation_events_pkey PRIMARY KEY (seq);

ALTER TABLE ONLY annotations
    ADD CONSTRAINT annotations_pkey PRIMARY KEY (id);

ALTER TABLE ONLY api_tokens
    ADD CONSTRAINT api_tokens_pkey PRIMARY KEY (id);

ALTER TABLE ONLY api_tokens
    ADD CONSTRAINT api_tokens_token_hash_key UNIQUE (token_hash);

ALTER TABLE ONLY audit_log
    ADD CONSTRAINT audit_log_pkey PRIMARY KEY (seq);

ALTER TABLE ONLY datasets
    ADD CONSTRAINT datasets_pkey PRIMARY KEY (id);

ALTER TABLE ONLY datasets
    ADD CONSTRAINT datasets_version_key UNIQUE (version);

ALTER TABLE ONLY images
    ADD CONSTRAINT images_blob_key UNIQUE (blob);

ALTER TABLE ONLY images
    ADD CONSTRAINT images_pkey PRIMARY KEY (id);

ALTER TABLE ONLY jobs
    ADD CONSTRAINT jobs_pkey PRIMARY KEY (id);

ALTER TABLE ONLY models
    ADD CONSTRAINT models_pkey PRIMARY KEY (id);

ALTER TABLE ONLY models
    ADD CONSTRAINT models_weights_sha256_key UNIQUE (weights_sha256);

ALTER TABLE ONLY predictions
    ADD CONSTRAINT predictions_pkey PRIMARY KEY (id);

ALTER TABLE ONLY sessions
    ADD CONSTRAINT sessions_pkey PRIMARY KEY (id);

ALTER TABLE ONLY sessions
    ADD CONSTRAINT sessions_token_hash_key UNIQUE (token_hash);

ALTER TABLE ONLY system_settings
    ADD CONSTRAINT system_settings_pkey PRIMARY KEY (key);

ALTER TABLE ONLY uploads
    ADD CONSTRAINT uploads_pkey PRIMARY KEY (id);

ALTER TABLE ONLY user_preferences
    ADD CONSTRAINT user_preferences_pkey PRIMARY KEY (user_id);

ALTER TABLE ONLY users
    ADD CONSTRAINT users_pkey PRIMARY KEY (id);

CREATE INDEX ix_annotation_events_annotation_id ON annotation_events USING btree (annotation_id);

CREATE INDEX ix_annotations_image_id ON annotations USING btree (image_id);

CREATE INDEX ix_annotations_parent_pred ON annotations USING btree (parent_prediction_id);

CREATE INDEX ix_api_tokens_user_id ON api_tokens USING btree (user_id);

CREATE INDEX ix_audit_log_action ON audit_log USING btree (action);

CREATE INDEX ix_audit_log_actor_id ON audit_log USING btree (actor_id);

CREATE INDEX ix_audit_log_ts ON audit_log USING btree (ts);

CREATE INDEX ix_jobs_status_created ON jobs USING btree (status, created_at);

CREATE INDEX ix_predictions_image_id ON predictions USING btree (image_id);

CREATE INDEX ix_sessions_user_id ON sessions USING btree (user_id);

CREATE UNIQUE INDEX ix_users_username ON users USING btree (username);

CREATE UNIQUE INDEX uq_models_single_active ON models USING btree (status) WHERE ((status)::text = 'active'::text);

CREATE TRIGGER annotation_events_append_only BEFORE DELETE OR UPDATE ON annotation_events FOR EACH ROW EXECUTE FUNCTION rls_append_only();

CREATE TRIGGER annotation_events_no_truncate BEFORE TRUNCATE ON annotation_events FOR EACH STATEMENT EXECUTE FUNCTION rls_append_only();

CREATE TRIGGER annotations_append_only BEFORE DELETE OR UPDATE ON annotations FOR EACH ROW EXECUTE FUNCTION rls_append_only();

CREATE TRIGGER annotations_no_truncate BEFORE TRUNCATE ON annotations FOR EACH STATEMENT EXECUTE FUNCTION rls_append_only();

CREATE TRIGGER audit_log_append_only BEFORE DELETE OR UPDATE ON audit_log FOR EACH ROW EXECUTE FUNCTION rls_append_only();

CREATE TRIGGER audit_log_no_truncate BEFORE TRUNCATE ON audit_log FOR EACH STATEMENT EXECUTE FUNCTION rls_append_only();

CREATE TRIGGER images_append_only BEFORE DELETE OR UPDATE ON images FOR EACH ROW EXECUTE FUNCTION rls_append_only();

CREATE TRIGGER images_no_truncate BEFORE TRUNCATE ON images FOR EACH STATEMENT EXECUTE FUNCTION rls_append_only();

CREATE TRIGGER predictions_append_only BEFORE DELETE OR UPDATE ON predictions FOR EACH ROW EXECUTE FUNCTION rls_append_only();

CREATE TRIGGER predictions_no_truncate BEFORE TRUNCATE ON predictions FOR EACH STATEMENT EXECUTE FUNCTION rls_append_only();

ALTER TABLE ONLY annotation_events
    ADD CONSTRAINT annotation_events_actor_id_fkey FOREIGN KEY (actor_id) REFERENCES users(id);

ALTER TABLE ONLY annotation_events
    ADD CONSTRAINT annotation_events_annotation_id_fkey FOREIGN KEY (annotation_id) REFERENCES annotations(id);

ALTER TABLE ONLY annotations
    ADD CONSTRAINT annotations_author_id_fkey FOREIGN KEY (author_id) REFERENCES users(id);

ALTER TABLE ONLY annotations
    ADD CONSTRAINT annotations_image_id_fkey FOREIGN KEY (image_id) REFERENCES images(id);

ALTER TABLE ONLY annotations
    ADD CONSTRAINT annotations_parent_annotation_id_fkey FOREIGN KEY (parent_annotation_id) REFERENCES annotations(id);

ALTER TABLE ONLY annotations
    ADD CONSTRAINT annotations_parent_prediction_id_fkey FOREIGN KEY (parent_prediction_id) REFERENCES predictions(id);

ALTER TABLE ONLY api_tokens
    ADD CONSTRAINT api_tokens_user_id_fkey FOREIGN KEY (user_id) REFERENCES users(id);

ALTER TABLE ONLY datasets
    ADD CONSTRAINT datasets_registered_by_fkey FOREIGN KEY (registered_by) REFERENCES users(id);

ALTER TABLE ONLY images
    ADD CONSTRAINT images_created_by_fkey FOREIGN KEY (created_by) REFERENCES users(id);

ALTER TABLE ONLY images
    ADD CONSTRAINT images_dataset_id_fkey FOREIGN KEY (dataset_id) REFERENCES datasets(id);

ALTER TABLE ONLY jobs
    ADD CONSTRAINT jobs_created_by_fkey FOREIGN KEY (created_by) REFERENCES users(id);

ALTER TABLE ONLY models
    ADD CONSTRAINT models_registered_by_fkey FOREIGN KEY (registered_by) REFERENCES users(id);

ALTER TABLE ONLY predictions
    ADD CONSTRAINT predictions_created_by_fkey FOREIGN KEY (created_by) REFERENCES users(id);

ALTER TABLE ONLY predictions
    ADD CONSTRAINT predictions_image_id_fkey FOREIGN KEY (image_id) REFERENCES images(id);

ALTER TABLE ONLY predictions
    ADD CONSTRAINT predictions_model_id_fkey FOREIGN KEY (model_id) REFERENCES models(id);

ALTER TABLE ONLY sessions
    ADD CONSTRAINT sessions_user_id_fkey FOREIGN KEY (user_id) REFERENCES users(id);

ALTER TABLE ONLY uploads
    ADD CONSTRAINT uploads_owner_id_fkey FOREIGN KEY (owner_id) REFERENCES users(id);

ALTER TABLE ONLY user_preferences
    ADD CONSTRAINT user_preferences_user_id_fkey FOREIGN KEY (user_id) REFERENCES users(id);
