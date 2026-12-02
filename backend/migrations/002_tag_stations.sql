CREATE TABLE tag_stations (
    id uuid PRIMARY KEY,
    code text NOT NULL UNIQUE,
    name text NOT NULL,
    local_vocab jsonb NOT NULL CHECK (jsonb_typeof(local_vocab) = 'array'),
    central_vocab jsonb NOT NULL CHECK (jsonb_typeof(central_vocab) = 'array'),
    record_seq bigint NOT NULL DEFAULT 0,
    fit_version integer NOT NULL DEFAULT 0,
    created_at timestamptz NOT NULL DEFAULT now(),
    CHECK (jsonb_array_length(local_vocab) BETWEEN 1 AND 8),
    CHECK (jsonb_array_length(central_vocab) BETWEEN 1 AND 8),
    CHECK (jsonb_array_length(local_vocab) = jsonb_array_length(central_vocab))
);
CREATE TABLE tag_double_records (
    id uuid PRIMARY KEY,
    station_id uuid NOT NULL REFERENCES tag_stations(id),
    sequence bigint NOT NULL,
    garment_ref text NOT NULL,
    local_tags text NOT NULL,
    central_tags text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (station_id, sequence)
);
CREATE INDEX tag_double_records_station ON tag_double_records(station_id, sequence);
CREATE TABLE tag_mapping_fits (
    station_id uuid NOT NULL REFERENCES tag_stations(id),
    version integer NOT NULL,
    mappings jsonb NOT NULL CHECK (jsonb_typeof(mappings) = 'array'),
    matched_garments integer NOT NULL,
    record_count integer NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (station_id, version)
);
CREATE TABLE tag_garments (
    id text PRIMARY KEY,
    station_id uuid NOT NULL REFERENCES tag_stations(id),
    size_band text NOT NULL,
    local_tags text NOT NULL,
    state text NOT NULL DEFAULT 'available'
        CHECK (state IN ('available','picked','quarantined','returned')),
    quarantine_reason text,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX tag_garments_station_state ON tag_garments(station_id, state);
CREATE TABLE tag_requisitions (
    id text PRIMARY KEY,
    station_id uuid NOT NULL REFERENCES tag_stations(id),
    size_band text NOT NULL,
    required_tags text NOT NULL,
    location text,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX tag_requisitions_station ON tag_requisitions(station_id);
CREATE TABLE tag_allocations (
    id uuid PRIMARY KEY,
    requisition_id text NOT NULL REFERENCES tag_requisitions(id),
    garment_id text NOT NULL REFERENCES tag_garments(id),
    basis text NOT NULL CHECK (basis IN ('original','supplement')),
    sequence integer NOT NULL,
    fit_version integer NOT NULL,
    active boolean NOT NULL DEFAULT true,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (requisition_id, sequence)
);
-- A garment can only serve one requisition at a time; superseded picks stay as history.
CREATE UNIQUE INDEX tag_allocations_active_garment ON tag_allocations(garment_id) WHERE active;
CREATE INDEX tag_allocations_requisition ON tag_allocations(requisition_id, active);
