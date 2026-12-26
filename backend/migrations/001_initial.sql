-- BhashaBridge AI - Initial SQLite Schema (Migration 001)
-- Note: Microphone recordings are NOT stored in this database by default.

CREATE TABLE IF NOT EXISTS schema_migrations (
    version TEXT PRIMARY KEY,
    applied_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS requests (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL,
    group_id TEXT,
    segment_index INTEGER NOT NULL DEFAULT 0,
    input_type TEXT NOT NULL CHECK (input_type IN ('text', 'audio')),
    original_input TEXT NOT NULL,
    recognized_transcription TEXT,
    normalized_text TEXT,
    detected_intent TEXT NOT NULL CHECK (
        detected_intent IN (
            'BOOK_APPOINTMENT',
            'CHECK_ORDER_STATUS',
            'REGISTER_COMPLAINT',
            'UNKNOWN'
        )
    ),
    confidence REAL NOT NULL CHECK (confidence >= 0.0 AND confidence <= 1.0),
    confidence_breakdown_json TEXT,
    audio_quality_json TEXT,
    stt_metadata_json TEXT,
    status TEXT NOT NULL CHECK (
        status IN (
            'PROCESSING',
            'NEEDS_CLARIFICATION',
            'AWAITING_CONFIRMATION',
            'CONFIRMED',
            'EXECUTED',
            'FAILED',
            'CANCELLED',
            'UNKNOWN'
        )
    ),
    requires_clarification INTEGER NOT NULL DEFAULT 0 CHECK (requires_clarification IN (0, 1)),
    requires_confirmation INTEGER NOT NULL DEFAULT 0 CHECK (requires_confirmation IN (0, 1)),
    missing_entities_json TEXT NOT NULL DEFAULT '[]',
    clarification_prompt TEXT,
    execution_result_json TEXT,
    error_message TEXT,
    processing_time_ms REAL,
    idempotency_key TEXT UNIQUE,
    parent_request_id TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    executed_at TEXT,
    FOREIGN KEY (parent_request_id) REFERENCES requests(id) ON DELETE SET NULL
);

CREATE INDEX IF NOT EXISTS idx_requests_session_id ON requests(session_id);
CREATE INDEX IF NOT EXISTS idx_requests_status ON requests(status);
CREATE INDEX IF NOT EXISTS idx_requests_intent ON requests(detected_intent);
CREATE INDEX IF NOT EXISTS idx_requests_created_at ON requests(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_requests_group_id ON requests(group_id);

CREATE TABLE IF NOT EXISTS extracted_entities (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    request_id TEXT NOT NULL,
    entity_type TEXT NOT NULL,
    entity_value TEXT NOT NULL,
    normalized_value TEXT,
    source TEXT NOT NULL DEFAULT 'auto' CHECK (source IN ('auto', 'user_edit', 'context')),
    is_valid INTEGER NOT NULL DEFAULT 1 CHECK (is_valid IN (0, 1)),
    validation_note TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(request_id, entity_type),
    FOREIGN KEY (request_id) REFERENCES requests(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_entities_request_id ON extracted_entities(request_id);

CREATE TABLE IF NOT EXISTS appointments (
    id TEXT PRIMARY KEY,
    request_id TEXT NOT NULL UNIQUE,
    appointment_date TEXT NOT NULL,
    appointment_time TEXT NOT NULL,
    service_or_person TEXT,
    notes TEXT,
    status TEXT NOT NULL DEFAULT 'BOOKED' CHECK (status IN ('BOOKED', 'CANCELLED')),
    created_at TEXT NOT NULL,
    FOREIGN KEY (request_id) REFERENCES requests(id) ON DELETE RESTRICT
);

CREATE INDEX IF NOT EXISTS idx_appointments_date ON appointments(appointment_date);

CREATE TABLE IF NOT EXISTS sample_orders (
    order_id TEXT PRIMARY KEY,
    customer_label TEXT NOT NULL,
    item_name TEXT NOT NULL,
    status TEXT NOT NULL,
    estimated_delivery TEXT,
    last_update TEXT NOT NULL,
    location TEXT,
    is_demo_data INTEGER NOT NULL DEFAULT 1 CHECK (is_demo_data = 1),
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS complaints (
    id TEXT PRIMARY KEY,
    request_id TEXT NOT NULL UNIQUE,
    ticket_number TEXT NOT NULL UNIQUE,
    complaint_description TEXT NOT NULL,
    order_id TEXT,
    category TEXT NOT NULL DEFAULT 'general',
    status TEXT NOT NULL DEFAULT 'OPEN' CHECK (status IN ('OPEN', 'IN_REVIEW', 'RESOLVED')),
    created_at TEXT NOT NULL,
    FOREIGN KEY (request_id) REFERENCES requests(id) ON DELETE RESTRICT,
    FOREIGN KEY (order_id) REFERENCES sample_orders(order_id) ON DELETE SET NULL
);

CREATE INDEX IF NOT EXISTS idx_complaints_order_id ON complaints(order_id);

CREATE TABLE IF NOT EXISTS session_context (
    session_id TEXT PRIMARY KEY,
    active_request_id TEXT,
    pending_intent TEXT,
    pending_slots_json TEXT NOT NULL DEFAULT '{}',
    candidate_request_ids_json TEXT NOT NULL DEFAULT '[]',
    last_turn_summary TEXT,
    updated_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    FOREIGN KEY (active_request_id) REFERENCES requests(id) ON DELETE SET NULL
);
