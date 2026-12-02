alter table public.opportunities
    add column start_time time without time zone,
    add column end_time time without time zone,
    add column event_timezone text;

create or replace function public.ingest_nlp_delivery(p_payload jsonb, p_attachments jsonb)
returns jsonb
language plpgsql
security invoker
set search_path = public, pg_temp
set timezone = 'UTC'
as $$
declare
    message_id text := p_payload #>> '{source,gmail_message_id}';
    existing_ids bigint[];
    result jsonb;
    email_id bigint;
    item jsonb;
    file_id bigint;
    primary_id bigint;
    department_codes jsonb;
begin
    if message_id is null or message_id !~ '^[A-Za-z0-9_-]+$'
       or p_payload ->> 'schema_version' is distinct from '1.0'
       or p_payload #>> '{processing,status}' is distinct from 'ready' then
        raise exception 'Invalid NLP delivery' using errcode = '22023';
    end if;
    perform pg_advisory_xact_lock(hashtextextended('nlp:' || message_id, 0));

    select array_agg(o.opportunity_id), min(o.source_email_id)
    into existing_ids, email_id
    from opportunities o join source_emails s on s.source_email_id = o.source_email_id
    where s.message_identifier = message_id;

    if cardinality(existing_ids) > 1 then
        raise exception 'Multiple opportunities already exist for this email' using errcode = '23505';
    elsif cardinality(existing_ids) = 1 then
        result := jsonb_build_object('opportunity_id', existing_ids[1],
            'source_email_id', email_id, 'duplicate', true);
    else
        if jsonb_typeof(p_payload #> '{eligibility,eligible_departments}') = 'array' then
            select coalesce(jsonb_agg(distinct case code when 'AIML' then 'CI' when 'DS' then 'CD' else code end), '[]'::jsonb)
            into department_codes
            from jsonb_array_elements_text(p_payload #> '{eligibility,eligible_departments}') as d(code);
            p_payload := jsonb_set(p_payload, '{eligibility,eligible_departments}', department_codes);
        end if;
        result := public.ingest_opportunity(p_payload);
        email_id := (result ->> 'source_email_id')::bigint;

        -- New accepted records are visible immediately.
        update opportunities
        set status = 'published',
            start_time = (p_payload #>> '{opportunity,start_time}')::time,
            end_time = (p_payload #>> '{opportunity,end_time}')::time,
            event_timezone = p_payload #>> '{opportunity,event_timezone}'
        where opportunity_id = (result ->> 'opportunity_id')::bigint;
    end if;

    for item in select value from jsonb_array_elements(p_attachments) loop
        select a.attachment_id into file_id
        from attachments a
        where a.source_email_id = email_id and a.storage_path = item ->> 'storage_path'
        order by a.attachment_id limit 1;

        if file_id is null then
            insert into attachments (source_email_id, file_name, file_type, storage_path, extraction_status)
            values (email_id, item ->> 'filename', item ->> 'file_type',
                item ->> 'storage_path', item ->> 'extraction_status')
            returning attachment_id into file_id;
        end if;
        if (item ->> 'primary')::boolean then
            primary_id := file_id;
        end if;
    end loop;

    if primary_id is not null then
        update opportunities set attachment_id = primary_id
        where opportunity_id = (result ->> 'opportunity_id')::bigint
          and attachment_id is null;
    end if;
    return result;
end;
$$;

revoke all on function public.ingest_nlp_delivery(jsonb, jsonb) from public, anon, authenticated;
grant execute on function public.ingest_nlp_delivery(jsonb, jsonb) to service_role;
