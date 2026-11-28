-- OpenF1 ingestion cache and resumable job queue.
-- Apply once in the Supabase SQL editor (or via the Supabase CLI) before running the notebook.
-- The notebook uses the service role key, which bypasses RLS. No anon/authenticated policies are created.

CREATE TABLE public.openf1_api_responses (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  endpoint text NOT NULL,
  request_url text NOT NULL,
  params jsonb NOT NULL,
  params_fingerprint text NOT NULL UNIQUE,
  http_status integer NOT NULL,
  row_count integer NOT NULL,
  body jsonb NOT NULL,
  fetched_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX openf1_api_responses_endpoint_fetched_idx
  ON public.openf1_api_responses (endpoint, fetched_at DESC);

CREATE TABLE public.openf1_ingest_jobs (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  endpoint text NOT NULL,
  params jsonb NOT NULL,
  params_fingerprint text NOT NULL UNIQUE,
  status text NOT NULL DEFAULT 'pending'
    CHECK (status IN ('pending', 'running', 'completed', 'failed', 'skipped')),
  priority integer NOT NULL,
  attempts integer NOT NULL DEFAULT 0,
  last_error text,
  scheduled_at timestamptz NOT NULL DEFAULT now(),
  started_at timestamptz,
  completed_at timestamptz
);

CREATE INDEX openf1_ingest_jobs_pending_idx
  ON public.openf1_ingest_jobs (priority, scheduled_at, id)
  WHERE status = 'pending';

ALTER TABLE public.openf1_api_responses ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.openf1_ingest_jobs ENABLE ROW LEVEL SECURITY;

REVOKE ALL ON TABLE public.openf1_api_responses FROM PUBLIC, anon, authenticated;
REVOKE ALL ON TABLE public.openf1_ingest_jobs FROM PUBLIC, anon, authenticated;
GRANT ALL ON TABLE public.openf1_api_responses TO service_role;
GRANT ALL ON TABLE public.openf1_ingest_jobs TO service_role;

-- Claims the next pending job. SECURITY INVOKER so privileges stay with the caller (service role).
CREATE OR REPLACE FUNCTION public.claim_next_openf1_job()
RETURNS SETOF public.openf1_ingest_jobs
LANGUAGE plpgsql
SET search_path = public
AS $$
DECLARE
  claimed public.openf1_ingest_jobs;
BEGIN
  SELECT *
  INTO claimed
  FROM public.openf1_ingest_jobs
  WHERE status = 'pending'
  ORDER BY priority ASC, scheduled_at ASC, id ASC
  FOR UPDATE SKIP LOCKED
  LIMIT 1;

  IF NOT FOUND THEN
    RETURN;
  END IF;

  UPDATE public.openf1_ingest_jobs
  SET
    status = 'running',
    started_at = now(),
    attempts = attempts + 1
  WHERE id = claimed.id
  RETURNING * INTO claimed;

  RETURN NEXT claimed;
END;
$$;

CREATE OR REPLACE FUNCTION public.openf1_job_status_counts()
RETURNS TABLE (status text, job_count bigint)
LANGUAGE sql
STABLE
SET search_path = public
AS $$
  SELECT status, count(*)::bigint AS job_count
  FROM public.openf1_ingest_jobs
  GROUP BY status
  ORDER BY status;
$$;

REVOKE ALL ON FUNCTION public.claim_next_openf1_job() FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.openf1_job_status_counts() FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.claim_next_openf1_job() TO service_role;
GRANT EXECUTE ON FUNCTION public.openf1_job_status_counts() TO service_role;
