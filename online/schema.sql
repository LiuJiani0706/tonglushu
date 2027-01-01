-- Dedicated review-demo data only. Do not import local trips.
CREATE TABLE public.tls_review_trips (
  id text PRIMARY KEY,
  body jsonb NOT NULL,
  storage_version bigint NOT NULL DEFAULT 1,
  updated_at timestamptz NOT NULL DEFAULT now()
);
ALTER TABLE public.tls_review_trips ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.tls_review_trips FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE ON public.tls_review_trips TO service_role;

CREATE FUNCTION public.tls_review_commit(changes jsonb)
RETURNS void LANGUAGE plpgsql SECURITY INVOKER
SET search_path = public, pg_temp AS $$
DECLARE item jsonb;
BEGIN
  FOR item IN SELECT value FROM jsonb_array_elements(changes) ORDER BY value->>'id' LOOP
    IF (item->>'expected')::bigint = -1 THEN
      BEGIN
        INSERT INTO public.tls_review_trips(id, body)
        VALUES(item->>'id', item->'body');
      EXCEPTION WHEN unique_violation THEN
        RAISE SQLSTATE 'PT409' USING MESSAGE = 'Concurrent trip update';
      END;
    ELSE
      UPDATE public.tls_review_trips
      SET body = item->'body', storage_version = storage_version + 1, updated_at = now()
      WHERE id = item->>'id' AND storage_version = (item->>'expected')::bigint;
      IF NOT FOUND THEN
        RAISE SQLSTATE 'PT409' USING MESSAGE = 'Concurrent trip update';
      END IF;
    END IF;
  END LOOP;
END;
$$;
REVOKE ALL ON FUNCTION public.tls_review_commit(jsonb) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.tls_review_commit(jsonb) TO service_role;

